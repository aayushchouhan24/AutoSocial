"""Accounts, scheduler and uploaders.

- YouTube: official Data API v3, OAuth per channel (connect as many channels as you want).
- Instagram: official Graph API Reels publishing with resumable upload (no public URL needed).
  Needs a Professional (Business/Creator) Instagram account and an access token.
- Export: copies mp4 + caption.txt into data/export for manual posting (TikTok etc).

Each account has daily posting slots ("10:00", "19:00" ...). Approved clips take the next free slot
on every enabled account.
"""
import asyncio
import json
import shutil
import time
from datetime import datetime, timedelta

import httpx

from . import db
from .config import EXPORT_DIR, YT_CLIENT_SECRET
from .config import per_source
from .events import log, publish

YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
             "https://www.googleapis.com/auth/youtube.readonly"]
IG_VER = "v23.0"


def accounts(enabled_only=False):
    rows = db.find("accounts", {"enabled": 1} if enabled_only else {}, sort=[("platform", 1), ("id", 1)])
    for r in rows:
        r["slots"] = db.jl(r["slots"], [])
    return rows


def public_account(a):
    a = dict(a)
    a.pop("credentials", None)
    return a


def caption_text(m, limit=2200):
    tags = " ".join("#" + t.lstrip("#") for t in (m.get("hashtags") or "").split()[:10])
    return (f"{m.get('title') or ''}\n\n{m.get('description') or ''}\n\n"
            f"Live on twitch.tv/{m['channel']}\n{tags}")[:limit]


# ---------------------------------------------------------------- YouTube
def youtube_has_client():
    return YT_CLIENT_SECRET.exists()


def youtube_save_client(text: str):
    j = json.loads(text)
    if not ("installed" in j or "web" in j):
        raise ValueError("this is not a Google OAuth client file (expected 'installed' or 'web')")
    YT_CLIENT_SECRET.write_text(json.dumps(j), encoding="utf8")


def youtube_connect():
    """Opens the Google consent screen in a browser on this PC, then saves the channel as an account."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    flow = InstalledAppFlow.from_client_secrets_file(str(YT_CLIENT_SECRET), YT_SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", open_browser=True,
                                  success_message="YouTube connected. You can close this tab and go back to AutoSocial.")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items:
        raise RuntimeError("this Google account has no YouTube channel")
    ch = items[0]
    existing = db.find_one("accounts", {"platform": "youtube", "external_id": ch["id"]})
    if existing:
        db.update("accounts", {"id": existing["id"]}, credentials=creds.to_json(), name=ch["snippet"]["title"])
        return existing["id"]
    return db.insert("accounts", dict(platform="youtube", name=ch["snippet"]["title"], external_id=ch["id"],
                                      credentials=creds.to_json(), enabled=1,
                                      slots=db.FIELDS["accounts"]["slots"], privacy="public", created_at=time.time()))


def _yt_client(acc):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_info(json.loads(acc["credentials"]), YT_SCOPES)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        db.update("accounts", {"id": acc["id"]}, credentials=creds.to_json())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload_youtube(acc, m):
    from googleapiclient.http import MediaFileUpload
    yt = _yt_client(acc)
    tags = [t.lstrip("#") for t in (m.get("hashtags") or "").split()]
    body = {
        "snippet": {"title": (m.get("title") or "Stream moment")[:100],
                    "description": (caption_text(m, 4800) + " #shorts"), "tags": tags[:15], "categoryId": "20"},
        "status": {"privacyStatus": acc.get("privacy") or "public", "selfDeclaredMadeForKids": False},
    }
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(m["render_path"], chunksize=8 * 1024 * 1024, resumable=True,
                                                        mimetype="video/mp4"))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return resp["id"], f"https://youtube.com/shorts/{resp['id']}"


# ---------------------------------------------------------------- Instagram
def instagram_connect(token: str, ig_user_id: str | None = None):
    """Accepts an Instagram-Login token (graph.instagram.com), a Facebook-Login page token (IG linked to a
    Page), or a Unified-login token plus the Instagram account ID shown in the Meta app dashboard."""
    token = token.strip()
    with httpx.Client(timeout=30) as c:
        r = c.get(f"https://graph.instagram.com/{IG_VER}/me", params={"fields": "user_id,username", "access_token": token})
        if ig_user_id:
            r2 = c.get(f"https://graph.facebook.com/{IG_VER}/{ig_user_id.strip()}",
                       params={"fields": "id,username", "access_token": token})
            if r2.status_code != 200 or not r2.json().get("username"):
                raise RuntimeError(f"Instagram rejected the token for account {ig_user_id}: {r2.text[:300]}")
            ig_id, name, host = r2.json()["id"], r2.json()["username"], "graph.facebook.com"
        elif r.status_code == 200 and r.json().get("username"):
            j = r.json()
            ig_id, name, host = str(j.get("user_id") or j.get("id")), j["username"], "graph.instagram.com"
        else:
            r = c.get(f"https://graph.facebook.com/{IG_VER}/me/accounts",
                      params={"fields": "name,instagram_business_account{id,username}", "access_token": token})
            if r.status_code != 200:
                raise RuntimeError(f"Instagram rejected the token: {r.text[:300]}")
            pages = [p for p in r.json().get("data", []) if p.get("instagram_business_account")]
            if not pages:
                raise RuntimeError("no Instagram professional account is linked to a Facebook Page on this token")
            iga = pages[0]["instagram_business_account"]
            ig_id, name, host = iga["id"], iga.get("username") or pages[0]["name"], "graph.facebook.com"
    creds = json.dumps({"token": token, "host": host, "refreshed": time.time()})
    existing = db.find_one("accounts", {"platform": "instagram", "external_id": ig_id})
    if existing:
        db.update("accounts", {"id": existing["id"]}, credentials=creds, name=name)
        return existing["id"]
    return db.insert("accounts", dict(platform="instagram", name=name, external_id=ig_id, credentials=creds,
                                      enabled=1, slots=db.FIELDS["accounts"]["slots"], privacy="public",
                                      created_at=time.time()))


def refresh_instagram_tokens():
    """Instagram-Login tokens last 60 days; refresh them weekly so posting never stops."""
    for a in db.find("accounts", {"platform": "instagram"}):
        cred = json.loads(a["credentials"])
        if cred.get("host") != "graph.instagram.com" or time.time() - cred.get("refreshed", 0) < 7 * 86400:
            continue
        try:
            r = httpx.get("https://graph.instagram.com/refresh_access_token",
                          params={"grant_type": "ig_refresh_token", "access_token": cred["token"]}, timeout=30)
            if r.status_code == 200 and r.json().get("access_token"):
                cred.update(token=r.json()["access_token"], refreshed=time.time())
                db.update("accounts", {"id": a["id"]}, credentials=json.dumps(cred))
                log(f"Instagram token refreshed for {a['name']}")
            else:
                log(f"Instagram token refresh failed for {a['name']}: {r.text[:200]}", "warn")
        except Exception as e:
            log(f"Instagram token refresh error: {e}", "warn")


def upload_instagram(acc, m):
    cred = json.loads(acc["credentials"])
    token, host, ig_id = cred["token"], cred.get("host", "graph.facebook.com"), acc["external_id"]
    base = f"https://{host}/{IG_VER}"
    data = open(m["render_path"], "rb").read()
    with httpx.Client(timeout=120) as c:
        r = c.post(f"{base}/{ig_id}/media", data={"media_type": "REELS", "upload_type": "resumable",
                                                  "caption": caption_text(m), "share_to_feed": "true",
                                                  "access_token": token})
        if r.status_code != 200:
            raise RuntimeError(f"create container failed: {r.text[:300]}")
        cid = r.json()["id"]
        up = r.json().get("uri") or f"https://rupload.facebook.com/ig-api-upload/{IG_VER}/{cid}"
        r = c.post(up, content=data, headers={"Authorization": f"OAuth {token}", "offset": "0",
                                              "file_size": str(len(data)),
                                              "Content-Type": "application/octet-stream"}, timeout=600)
        if r.status_code != 200:
            raise RuntimeError(f"video upload failed: {r.text[:300]}")
        for _ in range(120):                      # Instagram transcodes the video; wait for FINISHED
            s = c.get(f"{base}/{cid}", params={"fields": "status_code,status", "access_token": token}).json()
            if s.get("status_code") == "FINISHED":
                break
            if s.get("status_code") in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram processing failed: {s.get('status')}")
            time.sleep(5)
        else:
            raise RuntimeError("Instagram processing timed out")
        r = c.post(f"{base}/{ig_id}/media_publish", data={"creation_id": cid, "access_token": token})
        if r.status_code != 200:
            raise RuntimeError(f"publish failed: {r.text[:300]}")
        mid = r.json()["id"]
        link = c.get(f"{base}/{mid}", params={"fields": "permalink", "access_token": token}).json().get("permalink")
    return mid, link or f"instagram media {mid}"


# ---------------------------------------------------------------- export
def export_files(acc, m):
    d = EXPORT_DIR / time.strftime("%Y-%m-%d") / f"{m['id']}_{m['channel']}"
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(m["render_path"], d / "short.mp4")
    (d / "caption.txt").write_text(caption_text(m), encoding="utf8")
    return str(d), str(d)


UPLOADERS = {"youtube": upload_youtube, "instagram": upload_instagram, "export": export_files}


# ---------------------------------------------------------------- scheduling
def next_slot(acc, after=None):
    """Next free daily slot for this account (one post per slot)."""
    if acc["platform"] == "export":
        return time.time()
    now = after or time.time() + 90
    if not acc["slots"]:
        return now
    taken = [r["scheduled_at"] for r in db.find(
        "posts", {"account_id": acc["id"], "status": {"$ne": "failed"}, "scheduled_at": {"$gt": now - 3600}})]
    today = datetime.now().replace(second=0, microsecond=0)
    for day in range(60):
        for s in sorted(acc["slots"]):
            hh, mm = (int(x) for x in s.split(":"))
            t = (today + timedelta(days=day)).replace(hour=hh, minute=mm).timestamp()
            if t > now and all(abs(t - x) > 300 for x in taken):
                return t
    return now


def clip_score(m):
    """Ranking score 0-100: critic's virality prediction, else judge confidence."""
    v = m.get("virality")
    v = json.loads(v) if isinstance(v, str) and v else v
    if v and v.get("virality_score") is not None:
        return float(v["virality_score"])
    j = m.get("judge")
    j = json.loads(j) if isinstance(j, str) and j else (j or {})
    return float(j.get("confidence", 0)) * 100 * (0.6 if j.get("ai") is False else 1)


def pool(acc_id=None, cfg=None):
    """Approved clips waiting to be posted, best first. Only fresh clips (stream hype fades fast)."""
    cfg = cfg or db.settings()
    cutoff = time.time() - float(cfg["max_clip_age_hours"]) * 3600
    rows = db.find("moments", {"status": {"$in": ["approved", "scheduled", "posted"]}, "render_path": {"$ne": None},
                               "created_at": {"$gt": cutoff}},
                   fields=["channel", "title", "thumb_path", "virality", "judge", "created_at", "updated_at", "status"])
    if acc_id is not None:
        acc = db.find_one("accounts", {"id": acc_id}) or {}
        if acc.get("platform") == "export":
            done = {r["moment_id"] for r in db.find("posts", {"account_id": acc_id, "status": {"$ne": "failed"}})}
        else:
            # normal clips go to ONE social account only; the best clips (score >= all_channels_min_score)
            # go to every channel, but never twice to the same one
            ids = [r["id"] for r in rows]
            plat = {a["id"]: a["platform"] for a in db.find("accounts", fields=["platform"])}
            live = db.find("posts", {"moment_id": {"$in": ids}, "status": {"$ne": "failed"}},
                           fields=["moment_id", "account_id", "platform"])
            done_any = {p["moment_id"] for p in live if plat.get(p["account_id"], p["platform"]) != "export"}
            done_here = {p["moment_id"] for p in live if p["account_id"] == acc_id}
            best = float(cfg.get("all_channels_min_score", 75))
            rows = [r for r in rows if r["id"] not in done_here and
                    (r["id"] not in done_any or clip_score(r) >= best)]
            done = set()
        rows = [r for r in rows if r["id"] not in done]
    else:
        rows = [r for r in rows if r["status"] != "posted"]
    for r in rows:
        r["rank"] = round(clip_score(r), 1)
    return sorted(rows, key=lambda r: (-r["rank"], -r["created_at"]))


def due_slot(acc, now):
    """The slot time that is due right now for this account, or None. A slot is due for up to 1 hour
    after its time (so a short restart doesn't skip it) and fires once."""
    if not acc["slots"]:
        return now if not db.exists("posts", {"account_id": acc["id"], "created_at": {"$gt": now - 1800}}) else None
    today = datetime.now().replace(second=0, microsecond=0)
    for s in sorted(acc["slots"]):
        hh, mm = (int(x) for x in s.split(":"))
        t = today.replace(hour=hh, minute=mm).timestamp()
        if t <= now < t + 3600 and not db.exists(
                "posts", {"account_id": acc["id"], "created_at": {"$gte": t - 60, "$lte": t + 3600}}):
            return t
    return None


def next_slots(acc, n=3):
    out, now = [], time.time()
    today = datetime.now().replace(second=0, microsecond=0)
    for day in range(3):
        for s in sorted(acc["slots"]):
            hh, mm = (int(x) for x in s.split(":"))
            t = (today + timedelta(days=day)).replace(hour=hh, minute=mm).timestamp()
            if t > now:
                out.append(t)
    return out[:n]


def rescore_rejected(cfg=None):
    """Re-apply the CURRENT score settings (weights, boost, flop cutoff, autopilot bar; per Twitch/YouTube)
    to clips that were dropped only for their score. Uses the critic's saved factor scores, so no AI call.
    Clips that now pass are approved; the rest keep their new score. Returns (checked, approved)."""
    from pathlib import Path
    from .critic import weighted_score
    cfg = cfg or db.settings()
    cutoff = time.time() - float(cfg["max_clip_age_hours"]) * 3600
    checked = approved = lowered = 0
    rows = db.find("moments", {"status": {"$in": ["rejected", "approved"]}, "render_path": {"$ne": None},
                               "created_at": {"$gt": cutoff}},
                   fields=["virality", "channel", "error", "trigger", "render_path", "status"])
    # an approved clip that is already posted / queued for posting stays as it is
    busy = {p["moment_id"] for p in db.find("posts", {"moment_id": {"$in": [r["id"] for r in rows]},
                                                      "status": {"$ne": "failed"}}, fields=["moment_id"])}
    for m in rows:
        err = m.get("error") or ""
        if m["status"] == "rejected" and not (err.startswith("below autopilot bar") or err.startswith("critic: predicted flop")):
            continue                                   # dropped by the judge / language / staleness: not a score call
        if m["status"] == "approved" and (m["id"] in busy or m.get("trigger") == "manual"):
            continue
        v = db.jl(m["virality"])
        if not isinstance(v, dict) or not v.get("scores") or not Path(m["render_path"]).exists():
            continue
        v = weighted_score(dict(v, virality_score=v.get("ai_score", v["virality_score"])), cfg, m["channel"])
        sc, ch = v["virality_score"], m["channel"]
        flop = int(per_source(cfg, "critic_reject_below", ch))
        bar = int(per_source(cfg, "auto_approve_min_virality", ch))
        checked += 1
        if cfg["auto_approve"] and sc >= max(bar, flop):
            if m["status"] != "approved":
                approved += 1
                publish("moment", {"id": m["id"], "status": "approved"})
            db.update_moment(m["id"], status="approved", virality=v, error=None)
        else:
            why = f"critic: predicted flop ({sc})" if sc < flop else f"below autopilot bar ({sc} < {bar})"
            if m["status"] == "approved":
                lowered += 1
                publish("moment", {"id": m["id"], "status": "rejected"})
            db.update_moment(m["id"], status="rejected", virality=v, error=f"{why} - {v.get('summary', '')[:200]}")
    if checked:
        log(f"re-checked {checked} clips with current settings: {approved} moved to waiting, {lowered} moved below the bar")
    return checked, approved, lowered


def autopilot_promote(cfg):
    """Autopilot: clips waiting in Review that pass the quality bar are approved automatically."""
    if not cfg["auto_approve"]:
        return
    for m in db.find("moments", {"status": "review"}, fields=["virality", "judge", "channel"]):
        v = db.jl(m["virality"])
        j = db.jl(m["judge"], {})
        if j.get("ai") is False:
            continue                                   # AI never judged it: leave for a human
        ok = v["virality_score"] >= int(per_source(cfg, "auto_approve_min_virality", m["channel"])) if v else \
            float(j.get("confidence", 0)) >= float(cfg["auto_approve_min_confidence"])
        if ok:
            db.update_moment(m["id"], status="approved")
            publish("moment", {"id": m["id"], "status": "approved"})
            log(f"autopilot approved #{m['id']} (score {round(clip_score(m))})")
        else:                                          # below the bar: drop it, don't leave it waiting
            db.update_moment(m["id"], status="rejected", error="below autopilot bar")
            publish("moment", {"id": m["id"], "status": "rejected"})


def queue_post(mid, acc, when=None):
    pid = db.insert("posts", dict(moment_id=mid, account_id=acc["id"], platform=acc["platform"],
                                  scheduled_at=when or time.time(), status="scheduled", created_at=time.time()))
    db.update_moment(mid, status="scheduled") if db.moment(mid)["status"] == "approved" else None
    publish("posts", None)
    return pid


class Scheduler:
    async def run(self):
        while True:
            try:
                cfg = db.settings()
                now = time.time()
                if now - getattr(self, "_ig_check", 0) > 6 * 3600:
                    self._ig_check = now
                    await asyncio.to_thread(refresh_instagram_tokens)
                await asyncio.to_thread(self._plan, cfg, now)      # database work off the event loop
                due = await asyncio.to_thread(db.find, "posts", {"status": "scheduled", "scheduled_at": {"$lte": time.time()}},
                                              sort=[("scheduled_at", 1)], fields=["id"])
                for p in due:
                    await self.post(p["id"])
            except Exception as e:
                log(f"scheduler error: {e}", "error")
            await asyncio.sleep(20)

    def _plan(self, cfg, now):
        autopilot_promote(cfg)
        for a in accounts(enabled_only=True):
            if a["platform"] == "export":         # export folder gets every approved clip right away
                for m in pool(a["id"], cfg):
                    queue_post(m["id"], a)
                continue
            t = due_slot(a, now)
            if t is None:
                continue
            best = pool(a["id"], cfg)
            if best:
                log(f"slot {datetime.fromtimestamp(t):%H:%M} on {a['name']}: posting #{best[0]['id']} "
                    f"(score {best[0]['rank']}, {len(best)} in queue)")
                queue_post(best[0]["id"], a)

    async def post(self, post_id):
        await asyncio.to_thread(self._post_sync, post_id)

    def _post_sync(self, post_id):
        p = db.find_one("posts", {"id": post_id})
        m = db.moment(p["moment_id"])
        acc = db.find_one("accounts", {"id": p["account_id"]}) if p.get("account_id") else \
            db.find_one("accounts", {"platform": p["platform"]}, sort=[("id", 1)])
        if not acc:
            db.update("posts", {"id": post_id}, status="failed", error="account removed")
            return
        db.update("posts", {"id": post_id}, status="posting")
        publish("posts", None)
        try:
            ext_id, url = UPLOADERS[acc["platform"]](acc, m)
            db.update("posts", {"id": post_id}, status="posted", external_id=ext_id, url=url,
                      posted_at=time.time(), error=None)
            log(f"posted #{m['id']} to {acc['platform']} ({acc['name']}): {url}")
        except Exception as e:
            db.update("posts", {"id": post_id}, status="failed", error=str(e)[-800:])
            log(f"post #{m['id']} to {acc['platform']} ({acc['name']}) failed: {e}", "error")
        left = db.count("posts", {"moment_id": m["id"], "status": {"$in": ["scheduled", "posting"]}})
        if not left and db.count("posts", {"moment_id": m["id"], "status": "posted"}):
            db.update_moment(m["id"], status="posted")
            publish("moment", {"id": m["id"], "status": "posted"})
        publish("posts", None)
