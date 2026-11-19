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
import re
import os
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from . import db
from .config import EXPORT_DIR, YT_CLIENT_SECRET
from .config import per_source
from .events import log, publish

YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
             "https://www.googleapis.com/auth/youtube.readonly",
             "https://www.googleapis.com/auth/youtube.force-ssl",          # playlists + comments
             "https://www.googleapis.com/auth/yt-analytics.readonly"]      # retention, watch time
YT_FULL = set(YT_SCOPES)
_pending_flows = {}
IG_VER = "v23.0"


def accounts(enabled_only=False):
    rows = db.find("accounts", {"enabled": 1} if enabled_only else {}, sort=[("platform", 1), ("id", 1)])
    for r in rows:
        r["slots"] = db.jl(r["slots"], [])
    return rows


def public_account(a):
    a = dict(a)
    if a.get("platform") == "youtube":
        a["full_access"] = has_scope(a, "https://www.googleapis.com/auth/yt-analytics.readonly")
    a.pop("credentials", None)
    return a


def caption_text(m, limit=2200):
    tags = " ".join("#" + t.lstrip("#") for t in (m.get("hashtags") or "").split()[:10])
    return (f"{m.get('title') or ''}\n\n{m.get('description') or ''}\n\n"
            f"Live on twitch.tv/{m['channel']}\n{tags}")[:limit]


# ---------------------------------------------------------------- YouTube
def _login_client():
    """The panel's Google login client (a Web client, from .env); used for YouTube when set."""
    cid, sec = os.getenv("GOOGLE_CLIENT_ID", "").strip(), os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    return {"web": {"client_id": cid, "client_secret": sec, "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token"}} if cid and sec else None


def _client_config():
    return _login_client() or json.loads(YT_CLIENT_SECRET.read_text(encoding="utf8"))


def youtube_has_client():
    return bool(_login_client()) or YT_CLIENT_SECRET.exists()


def youtube_save_client(text: str):
    j = json.loads(text)
    if not ("installed" in j or "web" in j):
        raise ValueError("this is not a Google OAuth client file (expected 'installed' or 'web')")
    YT_CLIENT_SECRET.write_text(json.dumps(j), encoding="utf8")


def youtube_is_web_client():
    return "web" in _client_config()


def youtube_auth_url(base: str):
    """Step 1 of connecting from the panel: Google's consent page. A Web OAuth client redirects back to
    {base}/api/accounts/youtube/callback and finishes on its own; a Desktop client can only redirect to
    localhost, so the user pastes that address back."""
    from google_auth_oauthlib.flow import Flow
    redirect = base + "/api/accounts/youtube/callback" if youtube_is_web_client() else "http://localhost:8765/"
    flow = Flow.from_client_config(_client_config(), scopes=YT_SCOPES, redirect_uri=redirect)
    url, state = flow.authorization_url(access_type="offline", prompt="consent")  # no granted-scope merge: the login client would add openid/email scopes
    _pending_flows[state] = (flow, time.time())
    for k in [k for k, (_, t) in _pending_flows.items() if time.time() - t > 3600]:
        _pending_flows.pop(k, None)
    return url


def youtube_finish(pasted: str):
    """Step 2: the pasted localhost address (or just the code) -> tokens -> channel saved as an account."""
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(pasted.strip()).query)
    code, state = (q.get("code") or [pasted.strip()])[0], (q.get("state") or [None])[0]
    if state not in _pending_flows:
        if len(_pending_flows) != 1:
            raise ValueError("this sign-in link expired; click Connect again")
        state = next(iter(_pending_flows))
    flow, _ = _pending_flows.pop(state)
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")  # Google may still return extra scopes; a superset is fine
    flow.fetch_token(code=code)
    return _save_youtube(flow.credentials)


def _save_youtube(creds):
    from googleapiclient.discovery import build
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items:
        raise RuntimeError("this Google account has no YouTube channel")
    ch = items[0]
    scopes = sorted(creds.scopes or YT_SCOPES)
    existing = db.find_one("accounts", {"platform": "youtube", "external_id": ch["id"]})
    if existing:
        db.update("accounts", {"id": existing["id"]}, credentials=creds.to_json(), name=ch["snippet"]["title"], scopes=scopes)
        return existing["id"]
    return db.insert("accounts", dict(platform="youtube", name=ch["snippet"]["title"], external_id=ch["id"],
                                      credentials=creds.to_json(), enabled=1, scopes=scopes,
                                      slots=db.FIELDS["accounts"]["slots"], privacy="public", created_at=time.time()))


def has_scope(acc, scope):
    try:
        return scope in (json.loads(acc["credentials"]).get("scopes") or acc.get("scopes") or [])
    except Exception:
        return False


def _yt_client(acc):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    # the token's own scopes (older connections only have upload + readonly)
    creds = Credentials.from_authorized_user_info(json.loads(acc["credentials"]))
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


def ig_safe(path):
    """Instagram Reels spec: H.264 high, closed GOP of 2-5 s, <= 60 fps, AAC 48 kHz. Our masters have 8 s
    keyframe spacing (encoder default), which Instagram sometimes refuses ("ProcessingFailedError").
    Re-encode on the GPU with a 2 s GOP and no B-frames; CPU fallback."""
    from .config import FFMPEG
    from .media import run
    src = Path(path)
    out = src.with_name(src.stem + "_ig.mp4")
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    tail = ["-pix_fmt", "yuv420p", "-r", "30", "-g", "60", "-keyint_min", "60", "-bf", "0", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(out)]
    head = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    try:
        run(head + ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "20", "-b:v", "9M", "-maxrate", "14M",
                    "-bufsize", "18M", "-forced-idr", "1"] + tail)
    except Exception:
        run(head + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-maxrate", "14M", "-bufsize", "18M",
                    "-sc_threshold", "0"] + tail)
    return out


def upload_instagram(acc, m):
    cred = json.loads(acc["credentials"])
    token, host, ig_id = cred["token"], cred.get("host", "graph.facebook.com"), acc["external_id"]
    base = f"https://{host}/{IG_VER}"
    safe = ig_safe(m["render_path"])
    data = safe.read_bytes()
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
    if safe != Path(m["render_path"]):
        safe.unlink(missing_ok=True)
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
                   fields=["channel", "title", "thumb_path", "virality", "judge", "created_at", "updated_at", "status",
                           "render_path", "peak_ts"])
    # a clip whose video is gone (deleted, or lost with a server) can never post: skip it, or it eats every slot
    rows = [r for r in rows if Path(r["render_path"]).exists()]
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


def is_upload_limit(e):
    s = str(e)
    return "uploadLimitExceeded" in s or "exceeded the number of videos" in s


def has_room(acc, cfg, now):
    """YouTube caps uploads per channel per day (new channels: about 5-9). After a channel hits it, the cap
    is remembered for 1 day: shorts stop one short of it (one upload stays free for the Director's long
    video), and nothing posts for 3 h after a limit error. Then the cap is re-learned, so it rises as soon as
    YouTube raises the channel's limit (phone verification at youtube.com/verify raises it)."""
    if acc["platform"] != "youtube":
        return True
    if (acc.get("paused_until") or 0) > now:
        return False
    cap = acc.get("daily_cap")
    if not cap or now - (acc.get("daily_cap_at") or 0) > 86400:
        return True
    keep = 1 if cfg.get("dir_enabled", True) else 0
    done = db.count("posts", {"account_id": acc["id"], "status": {"$in": ["posted", "posting", "scheduled"]},
                              "created_at": {"$gt": now - 86400}})
    return done < max(1, cap - keep)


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


def _similar(a, b):
    """Same moment twice: same stream within 5 minutes, or mostly the same title words."""
    if a["channel"] == b["channel"] and a.get("peak_ts") and b.get("peak_ts") and abs(a["peak_ts"] - b["peak_ts"]) < 300:
        return True
    wa, wb = ({w for w in re.findall(r"[a-z0-9']+", (m.get("title") or "").lower()) if len(w) > 2} for m in (a, b))
    return len(wa) >= 3 and len(wb) >= 3 and len(wa & wb) / len(wa | wb) >= 0.6


def prune_queue(cfg):
    """Keep the waiting queue small and varied: delete near-duplicates (keep the better one), the lowest scorers
    beyond queue_max, and, once the queue is strong, everything under queue_low_score. Clips with an upload in
    progress are never touched. Removed clips' files are deleted by the cleanup loop."""
    rows = [r for r in pool(None, cfg) if r["status"] == "approved"]       # best first
    keep, drop = [], {}
    for r in rows:
        twin = next((k for k in keep if _similar(r, k)), None)
        if twin:
            drop[r["id"]] = f"similar to #{twin['id']}"
        else:
            keep.append(r)
    high = sum(1 for r in keep if r["rank"] >= float(cfg.get("all_channels_min_score", 75)))
    cap = int(cfg.get("queue_max", 30))
    if high >= cap / 2:
        for r in keep:
            if r["rank"] < float(cfg.get("queue_low_score", 70)):
                drop[r["id"]] = f"score {r['rank']:.0f}: {high} better clips waiting"
    for r in [k for k in keep if k["id"] not in drop][cap:]:
        drop[r["id"]] = f"queue full ({cap} better clips waiting)"
    for mid, why in drop.items():
        db.update_moment(mid, status="dismissed", error=why)
        publish("moment", {"id": mid, "status": "dismissed"})
    if drop:
        log(f"queue: removed {len(drop)} clip(s) (duplicates, over {cap}, or low score)")
    return drop


def queue_post(mid, acc, when=None):
    pid = db.insert("posts", dict(moment_id=mid, account_id=acc["id"], platform=acc["platform"],
                                  scheduled_at=when or time.time(), status="scheduled", created_at=time.time()))
    db.update_moment(mid, status="scheduled") if db.moment(mid)["status"] == "approved" else None
    publish("posts", None)
    return pid


class Scheduler:
    async def run(self):
        # an upload cut off by a restart may or may not have landed: mark it failed (Retry is one click),
        # never re-post it automatically
        await asyncio.to_thread(db.update, "posts", {"status": "posting"}, status="failed",
                                error="interrupted by a restart; check the channel before retrying")
        while True:
            if await asyncio.to_thread(db.editor_busy):    # posting waits while an Editor job runs
                await asyncio.sleep(20)
                continue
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
        prune_queue(cfg)
        for a in accounts(enabled_only=True):
            if a["platform"] == "export":         # export folder gets every approved clip right away
                for m in pool(a["id"], cfg):
                    queue_post(m["id"], a)
                continue
            t = due_slot(a, now)
            if t is None or not has_room(a, cfg, now):
                continue
            best = pool(a["id"], cfg)
            if best:
                log(f"slot {datetime.fromtimestamp(t):%H:%M} on {a['name']}: posting #{best[0]['id']} "
                    f"(score {best[0]['rank']}, {len(best)} in queue)")
                queue_post(best[0]["id"], a)

    async def post(self, post_id):
        await asyncio.to_thread(self._post_sync, post_id)

    def _post_sync(self, post_id):
        # claim in one atomic step, so a double click or the scheduler loop can't upload the same post twice
        p = db._norm("posts", db.col("posts").find_one_and_update(
            {"id": post_id, "status": {"$in": ["scheduled", "failed"]}}, {"$set": {"status": "posting", "error": None}}))
        if not p:
            return
        m = db.moment(p["moment_id"])
        acc = db.find_one("accounts", {"id": p["account_id"]}) if p.get("account_id") else \
            db.find_one("accounts", {"platform": p["platform"]}, sort=[("id", 1)])
        if not acc:
            db.update("posts", {"id": post_id}, status="failed", error="account removed")
            return
        publish("posts", None)
        try:
            try:
                ext_id, url = UPLOADERS[acc["platform"]](acc, m)
            except Exception as e:
                # Instagram sometimes fails to process a perfectly valid file; a second upload usually works
                if acc["platform"] != "instagram" or "rocessing" not in str(e):
                    raise
                log(f"post #{m['id']} to Instagram: processing failed, uploading once more in 60 s", "warn")
                time.sleep(60)
                ext_id, url = UPLOADERS[acc["platform"]](acc, m)
            db.update("posts", {"id": post_id}, status="posted", external_id=ext_id, url=url,
                      posted_at=time.time(), error=None)
            log(f"posted #{m['id']} to {acc['platform']} ({acc['name']}): {url}")
        except Exception as e:
            db.update("posts", {"id": post_id}, status="failed", error=str(e)[-800:])
            log(f"post #{m['id']} to {acc['platform']} ({acc['name']}) failed: {e}", "error")
            if acc["platform"] == "youtube" and is_upload_limit(e):
                n = db.count("posts", {"account_id": acc["id"], "status": "posted", "posted_at": {"$gt": time.time() - 86400}})
                db.update("accounts", {"id": acc["id"]}, daily_cap=max(1, n), daily_cap_at=time.time(),
                          paused_until=time.time() + 3 * 3600)
                log(f"{acc['name']}: YouTube daily upload limit reached after {n} uploads in 24 h. Shorts pause 3 h, "
                    f"then post at most {max(1, n) - 1} a day (1 kept free for the Director's long video)", "warn")
        left = db.count("posts", {"moment_id": m["id"], "status": {"$in": ["scheduled", "posting"]}})
        if not left and db.count("posts", {"moment_id": m["id"], "status": "posted"}):
            db.update_moment(m["id"], status="posted")
            publish("moment", {"id": m["id"], "status": "posted"})
        publish("posts", None)
