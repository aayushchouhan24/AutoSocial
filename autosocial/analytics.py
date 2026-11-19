"""Post-publishing: how our videos actually do, fed back into planning.

refresh()   every few hours: YouTube stats for posted long videos and Shorts (views, likes, comments) and, for
            channels connected with the analytics permission, watch time, average % viewed, subscribers gained
            and the retention curve (audience still watching at each point of the video).
learn()     once a day before planning: Claude reads every long video's numbers, where viewers dropped off
            (mapped to the chapter on screen at that moment) and its concept, and writes learnings that the
            concept stage and the critic follow.
"""
import json
import time
from datetime import datetime, timezone
from typing import List

from pydantic import BaseModel

from . import db, publisher
from .events import log
from .judge import ask

AN = "https://www.googleapis.com/auth/yt-analytics.readonly"


def _clients(acc):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    yt = publisher._yt_client(acc)                      # refreshes + saves the token if needed
    acc = db.find_one("accounts", {"id": acc["id"]})
    ya = None
    if publisher.has_scope(acc, AN):
        creds = Credentials.from_authorized_user_info(json.loads(acc["credentials"]))
        if not creds.valid and creds.refresh_token:
            creds.refresh(Request())
        ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
    return yt, ya


def _stats(yt, ids):
    out = {}
    for i in range(0, len(ids), 50):
        r = yt.videos().list(part="statistics", id=",".join(ids[i:i + 50])).execute()
        for it in r.get("items", []):
            s = it.get("statistics", {})
            out[it["id"]] = {k: int(s.get(k, 0)) for k in ("viewCount", "likeCount", "commentCount")}
    return out


def _deep(ya, vid, since):
    """Watch time, % viewed, subs and the retention curve for one video (needs the analytics permission)."""
    start = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%d")
    end = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    res = {}
    try:
        r = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, filters=f"video=={vid}",
                               metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                                       "subscribersGained").execute()
        row = (r.get("rows") or [[0, 0, 0, 0, 0]])[0]
        res.update(views=row[0], minutes=row[1], avg_view_s=row[2], avg_view_pct=row[3], subs=row[4])
    except Exception as e:
        res["error"] = str(e)[-200:]
    try:
        r = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, filters=f"video=={vid}",
                               dimensions="elapsedVideoTimeRatio", metrics="audienceWatchRatio").execute()
        res["retention"] = [[round(a, 2), round(b, 3)] for a, b in (r.get("rows") or [])]
    except Exception as e:
        res.setdefault("error", str(e)[-200:])
    return res


def refresh():
    """Stats for everything we posted in the last 30 days."""
    since = time.time() - 30 * 86400
    accs = {a["id"]: a for a in publisher.accounts() if a["platform"] == "youtube"}
    n = 0
    for aid, acc in accs.items():
        try:
            yt, ya = _clients(acc)
        except Exception as e:
            log(f"analytics: {acc['name']}: {e}", "warn")
            continue
        vids = db.find("dvideos", {"account_id": aid, "status": "posted", "external_id": {"$ne": None},
                                   "posted_at": {"$gt": since}})
        shorts = db.find("posts", {"account_id": aid, "status": "posted", "external_id": {"$ne": None},
                                   "posted_at": {"$gt": since}}, fields=["external_id", "posted_at"])
        try:
            st = _stats(yt, [v["external_id"] for v in vids] + [p["external_id"] for p in shorts])
        except Exception as e:
            log(f"analytics: {acc['name']} stats failed: {str(e)[-160:]}", "warn")
            continue
        for v in vids:
            a = {"ts": time.time(), **st.get(v["external_id"], {})}
            if ya:
                a.update(_deep(ya, v["external_id"], v["posted_at"]))
            db.update("dvideos", {"id": v["id"]}, analytics=a)
            n += 1
        for p in shorts:
            if p["external_id"] in st:
                db.update("posts", {"id": p["id"]}, analytics={"ts": time.time(), **st[p["external_id"]]})
    if n:
        log(f"analytics: updated {n} long videos")
    return n


def _drop_points(v):
    """Biggest drops in the retention curve -> the chapter that was on screen."""
    ret = (v.get("analytics") or {}).get("retention") or []
    dur = v.get("duration") or 0
    if len(ret) < 5 or not dur:
        return []
    drops = sorted(((ret[i][1] - ret[i + 1][1], ret[i][0]) for i in range(len(ret) - 1)), reverse=True)[:3]
    chap = v.get("chapters") or []
    out = []
    for d, r in drops:
        t = r * dur
        name = next((c[1] for c in reversed(chap) if c[0] <= t), "?")
        out.append(f"-{d * 100:.0f}% at {int(t) // 60}:{int(t) % 60:02d} ({name})")
    return out


class Learnings(BaseModel):
    working: List[str]
    not_working: List[str]
    do_more: List[str]
    do_less: List[str]


SYSTEM = """You are the analyst of a network of GTA 6 YouTube channels. You get every long video we posted with
its concept, format, title, length, views per day since posting, average % viewed, subscribers gained and where
viewers dropped off (the chapter on screen at the biggest drops). Compare them and write concrete learnings for
the creative director: which formats, angles, title styles, lengths, openings and kinds of moments hold viewers
and get views, and which lose them. Only conclusions the numbers support (say when there is too little data).
Short, specific bullets."""


def learn(cfg):
    vids = db.find("dvideos", {"status": "posted", "analytics": {"$ne": None}}, sort=[("posted_at", -1)], limit=40)
    if len(vids) < 3:
        return None
    lines = []
    for v in vids:
        a, p = v["analytics"], v.get("plan") or {}
        days = max(0.5, (time.time() - (v.get("posted_at") or time.time())) / 86400)
        lines.append(f"- {v['account_name']} | {p.get('format')} | \"{p.get('title')}\" | {int(v.get('duration') or 0) // 60} min | "
                     f"{int(a.get('viewCount', 0) / days)} views/day ({a.get('viewCount', 0)} total) | likes {a.get('likeCount', 0)} | "
                     f"avg viewed {a.get('avg_view_pct', '?')}% | subs +{a.get('subs', '?')} | drops: {'; '.join(_drop_points(v)) or 'n/a'}"
                     f" | concept: {(p.get('concept') or {}).get('angle', '')}")
    r = ask(SYSTEM, [{"type": "text", "text": "\n".join(lines)}], Learnings, cfg).parsed_output.model_dump()
    db.col("dtrends").replace_one({"_id": "learnings"}, {"_id": "learnings", "ts": time.time(), "learnings": r,
                                                         "videos": len(vids)}, upsert=True)
    log(f"analytics: new learnings from {len(vids)} videos")
    return r


def text():
    d = db.col("dtrends").find_one({"_id": "learnings"}) or {}
    l = d.get("learnings")
    if not l:
        return "(no learnings yet: not enough posted videos with stats)"
    return "\n".join(f"{k.replace('_', ' ').upper()}:\n" + "\n".join(f"- {x}" for x in v) for k, v in l.items())
