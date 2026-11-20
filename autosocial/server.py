"""Web panel API + websocket."""
import asyncio
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, db, events, publisher, storage
from .config import DATA, DEFAULT_SETTINGS
from .director import Director, panel as director_panel
from .editor import Editor, kind_of, pdir, safe_name
from .manager import Manager
from .pipeline import media_url, public

STATIC = Path(__file__).parent / "static"
manager = Manager()
scheduler = publisher.Scheduler()
director = Director(manager)
editor = Editor(manager, director)
app = FastAPI(title="AutoSocial")
app.mount("/media", StaticFiles(directory=DATA), name="media")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
auth.install(app)          # Google login; only users with hasAccess on can use the panel
from . import stats as _stats  # noqa: E402
_stats.start()             # Stats page sampler: history is ready when the page opens
from . import offload as _offload  # noqa: E402
_offload.drop_orphans()    # worker jobs whose waiter died with the previous process
from . import ytcookies  # noqa: E402
ytcookies.start()          # tests the YouTube cookies every 30 min and keeps the rotated ones


class _GZipNotMedia:
    """gzip JSON/JS/CSS (the panel is ~115 KB of script); never videos under /media (breaks range requests)."""
    def __init__(self, app):
        from starlette.middleware.gzip import GZipMiddleware
        self.app, self.gz = app, GZipMiddleware(app, minimum_size=1000)

    async def __call__(self, scope, receive, send):
        plain = scope["type"] != "http" or scope["path"].startswith("/media")
        await (self.app if plain else self.gz)(scope, receive, send)


app.add_middleware(_GZipNotMedia)


@app.get("/")
def index():
    # version assets by mtime so the browser never runs a stale app.js after an update
    v = int(max((STATIC / f).stat().st_mtime for f in ("app.js", "app.css")))
    html = (STATIC / "index.html").read_text(encoding="utf8").replace("__V__", str(v))
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/api/state")
def state():
    s = manager.state()
    s["counts"] = {r["_id"]: r["n"] for r in
                   db.col("moments").aggregate([{"$group": {"_id": "$status", "n": {"$sum": 1}}}])}
    s["accounts"] = [publisher.public_account(a) for a in publisher.accounts()]
    s["youtube_client"] = publisher.youtube_has_client()
    return s


# ---------------------------------------------------------------- channels
class ChannelIn(BaseModel):
    login: str
    priority: int = 50


class ChannelPatch(BaseModel):
    enabled: bool | None = None
    priority: int | None = None
    layout: str | None = None
    facecam: dict | None = None
    reset_facecam: bool = False


@app.get("/api/channels")
def channels():
    return db.find("channels", sort=[("source", 1), ("priority", -1), ("login", 1)])


@app.post("/api/channels")
def add_channel(c: ChannelIn):
    # accepts one or many: "xqc, kaicenat https://twitch.tv/summit1g"
    import re
    logins = []
    for r in c.login.replace(",", " ").split():
        if "youtube.com" in r.lower() or "youtu.be" in r.lower():
            # YouTube live: https://www.youtube.com/@handle/live, /gtavi/live, /channel/UC.../live, /watch?v=...
            url = r if r.startswith("http") else "https://" + r
            if "watch?v=" not in url and not url.rstrip("/").endswith("/live"):
                url = url.rstrip("/") + "/live"        # channel link -> its current live stream
            m = re.search(r"youtube\.com/(?:@|c/|user/|channel/)?([\w.-]+)", url) or re.search(r"v=([\w-]+)", url)
            slug = (m.group(1) if m else str(abs(hash(url)))).lower()
            login, name = f"yt-{slug}"[:60], f"YouTube {slug}"
        else:
            url = None
            login = r.lower().replace("https://", "").replace("http://", "").replace("www.", "")                 .replace("twitch.tv/", "").strip("/")
            name = login
        if not login:
            continue
        if db.exists("channels", {"login": login}):
            db.update("channels", {"login": login}, source="manual", enabled=1, priority=c.priority, url=url)
        else:
            db.insert("channels", dict(login=login, display_name=name, source="manual", enabled=1,
                                       priority=c.priority, url=url, created_at=time.time()))
        logins.append(login)
    if not logins:
        raise HTTPException(400, "login required")
    events.on_loop(lambda: asyncio.create_task(manager.reconcile()))   # plain def runs in a worker thread
    return {"ok": True, "login": ", ".join(logins)}


@app.patch("/api/channels/{login}")
async def patch_channel(login: str, p: ChannelPatch):
    ch = {"login": login}
    if p.enabled is not None:
        db.update("channels", ch, enabled=int(p.enabled))
    if p.priority is not None:
        db.update("channels", ch, priority=p.priority)
    if p.layout is not None:
        db.update("channels", ch, layout=p.layout)
    if p.facecam is not None:
        db.update("channels", ch, facecam=p.facecam)
    if p.reset_facecam:
        db.update("channels", ch, facecam=None)
    await manager.reconcile()
    return {"ok": True}


@app.delete("/api/channels/{login}")
async def delete_channel(login: str):
    # auto-discovered channels would be re-added on the next scan, so keep them as a blocked row
    ch = db.find_one("channels", {"login": login})
    if ch and ch["source"] == "auto":
        db.update("channels", {"login": login}, enabled=0)
    else:
        db.delete("channels", {"login": login})
    await manager.reconcile()          # stop the recorder right away
    return {"ok": True}


@app.post("/api/channels/{login}/clip")
async def clip_now(login: str, seconds: int = 45):
    if login not in manager.recorders:
        raise HTTPException(400, "channel is not being recorded")
    return {"id": await manager.clip_now(login, max(10, min(seconds, 180)))}


# ---------------------------------------------------------------- moments
LIST_COLS = ["channel", "peak_ts", "start_ts", "end_ts", "score", "category_guess", "trigger", "status", "clip_path",
             "judge", "virality", "render_path", "thumb_path", "title", "description", "hashtags", "edits",
             "stream_title", "game", "error", "created_at", "updated_at"]


@app.get("/api/moments")
def moments(status: str | None = None, limit: int = 200):
    if status:
        sts = status.split(",")
        rows = db.find("moments", {"status": {"$in": sts}}, sort=[("vscore", -1), ("id", -1)], limit=limit,
                       fields=LIST_COLS)
    else:
        rows = db.find("moments", sort=[("id", -1)], limit=limit, fields=LIST_COLS)
    out = []
    ids = [r["id"] for r in rows]
    posted = {}
    if ids:      # where each clip already went (so the View page can show it / avoid double posting)
        names = {a["id"]: a["name"] for a in db.find("accounts", fields=["name"])}
        for p in db.find("posts", {"status": {"$ne": "failed"}, "moment_id": {"$in": ids}}):
            posted.setdefault(p["moment_id"], []).append(
                {"account_id": p["account_id"], "name": names.get(p["account_id"]), "status": p["status"],
                 "url": p["url"]})
    for r in rows:
        for f in ("judge", "edits", "virality"):
            r[f] = db.jl(r.get(f))
        r["posted_to"] = posted.get(r["id"], [])
        out.append(public(r))
    return out


@app.post("/api/moments/{mid}/post_to/{aid}")
def post_to(mid: int, aid: int):
    """Post this clip right now to the account you picked (your choice overrides the autopilot queue)."""
    m = db.moment(mid)
    acc = next((a for a in publisher.accounts() if a["id"] == aid), None)
    if not m or not acc:
        raise HTTPException(404)
    if not m.get("render_path") or not Path(m["render_path"]).exists():
        raise HTTPException(400, "this clip's video was already cleaned up")
    if db.exists("posts", {"moment_id": mid, "account_id": aid, "status": {"$ne": "failed"}}):
        raise HTTPException(400, f"already posted to {acc['name']}")
    if m["status"] in ("review", "rejected", "dismissed"):
        db.update_moment(mid, status="approved", error=None)
    publisher.queue_post(mid, acc)
    events.log(f"#{mid} posting now to {acc['name']} (picked by you)")
    return {"ok": True}


@app.get("/api/moments/{mid}")
def get_moment(mid: int):
    m = db.moment(mid)
    if not m:
        raise HTTPException(404)
    return public(m)


class MomentEdit(BaseModel):
    title: str | None = None
    description: str | None = None
    hashtags: str | None = None
    hook: str | None = None
    context: str | None = None
    start: float | None = None
    end: float | None = None
    segments: list[dict] | None = None
    layout: str | None = None


@app.patch("/api/moments/{mid}")
def edit_moment(mid: int, e: MomentEdit):
    m = db.moment(mid)
    if not m:
        raise HTTPException(404)
    fields = {k: v for k, v in e.model_dump().items() if v is not None}
    meta = {k: fields.pop(k) for k in ("title", "description", "hashtags") if k in fields}
    if fields.get("segments"):
        from .judge import span
        fields["start"], fields["end"] = span(fields["segments"])
    edits = {**(m.get("edits") or {}), **fields}
    db.update_moment(mid, edits=edits, **meta)
    events.publish("moment", public(db.moment(mid)))
    return {"ok": True}


@app.post("/api/moments/{mid}/{action}")
async def moment_action(mid: int, action: str):
    m = db.moment(mid)
    if not m:
        raise HTTPException(404)
    if action == "approve":
        if not m.get("render_path"):
            raise HTTPException(400, "not rendered yet")
        db.update_moment(mid, status="approved")
    elif action == "reject":             # cancel: never post it (pending uploads too); cleanup deletes the files
        db.update_moment(mid, status="dismissed", error="removed by you")
        db.update("posts", {"moment_id": mid, "status": "scheduled"}, status="failed", error="cancelled")
        events.publish("posts", None)
    elif action in ("rerender", "improve"):
        if not m.get("judge"):
            raise HTTPException(400, "not judged yet")
        await manager.pipeline.enqueue_rerender(mid, improve=(action == "improve"))
    elif action == "retry":
        db.update_moment(mid, status="detected", error=None)
        await manager.pipeline.enqueue(mid)
    elif action == "force":              # render a clip the AI rejected
        await manager.pipeline.enqueue_rerender(mid)
    elif action == "post_now":           # skip the queue: post now to ONE social account (+ export folder)
        if not m.get("render_path"):
            raise HTTPException(400, "not rendered yet")
        db.update_moment(mid, status="approved")
        accs = publisher.accounts(enabled_only=True)
        social = [a for a in accs if a["platform"] != "export"]
        social_ids = [a["id"] for a in db.find("accounts", {"platform": {"$ne": "export"}}, fields=["id"])]
        already = db.exists("posts", {"moment_id": mid, "status": {"$ne": "failed"}, "account_id": {"$in": social_ids}})
        if social and not already:
            # the account that has posted least in the last 24h gets it
            load = lambda a: db.count("posts", {"account_id": a["id"], "created_at": {"$gt": time.time() - 86400}})
            publisher.queue_post(mid, min(social, key=load))
        for a in accs:
            if a["platform"] == "export" and not db.exists(
                    "posts", {"moment_id": mid, "account_id": a["id"], "status": {"$ne": "failed"}}):
                publisher.queue_post(mid, a)
    else:
        raise HTTPException(400, "unknown action")
    events.publish("moment", public(db.moment(mid)))
    return {"ok": True}


# ---------------------------------------------------------------- posts
@app.get("/api/posts")
def posts():
    rows = db.find("posts", sort=[("scheduled_at", -1)], limit=400)
    ms = {m["id"]: m for m in db.find("moments", {"id": {"$in": list({r["moment_id"] for r in rows})}},
                                      fields=["title", "channel", "thumb_path", "updated_at"])}
    names = {a["id"]: a["name"] for a in db.find("accounts", fields=["name"])}
    rows = [r for r in rows if r["moment_id"] in ms]
    for r in rows:
        m = ms[r["moment_id"]]
        r.update(title=m["title"], channel=m["channel"], thumb_path=m["thumb_path"], mu=m["updated_at"],
                 account_name=names.get(r["account_id"]))
        r["thumb_url"] = (media_url(r["thumb_path"]) + f"?v={int(r['mu'] or 0)}") if r.get("thumb_path") else None
    return rows


@app.get("/api/autopilot")
def autopilot():
    cfg = db.settings()
    accs = [a for a in publisher.accounts(enabled_only=True) if a["platform"] != "export"]
    seen, q = set(), []
    for a in accs:                                   # clips still waiting for at least one posting account
        for r in publisher.pool(a["id"], cfg):
            if r["id"] not in seen:
                seen.add(r["id"])
                q.append(r)
    q = sorted(q, key=lambda r: (-r["rank"], -r["created_at"]))[:20]
    for r in q:
        r["thumb_url"] = (media_url(r["thumb_path"]) + f"?v={int(r['updated_at'] or 0)}") if r.get("thumb_path") else None
        r["video_url"] = media_url(r["render_path"]) if r.get("render_path") else None
        r.pop("render_path", None)
        r.pop("virality", None)
        r.pop("judge", None)
    return {"on": bool(cfg["auto_approve"]), "min_score": cfg["auto_approve_min_virality_twitch"], "min_score_yt": cfg["auto_approve_min_virality_yt"],
            "max_age_h": cfg["max_clip_age_hours"],
            "accounts": [{"id": a["id"], "name": a["name"], "platform": a["platform"],
                          "next": publisher.next_slots(a, 3)} for a in accs],
            "queue": q}


class PostPatch(BaseModel):
    scheduled_at: float


@app.patch("/api/posts/{pid}")
def patch_post(pid: int, p: PostPatch):
    db.update("posts", {"id": pid, "status": "scheduled"}, scheduled_at=p.scheduled_at)
    events.publish("posts", None)
    return {"ok": True}


# ---------------------------------------------------------------- accounts
class AccountPatch(BaseModel):
    enabled: bool | None = None
    slots: list[str] | None = None
    privacy: str | None = None


class TokenIn(BaseModel):
    token: str
    ig_user_id: str | None = None


class ClientFile(BaseModel):
    text: str


@app.get("/api/accounts")
def get_accounts():
    return {"accounts": [publisher.public_account(a) for a in publisher.accounts()],
            "youtube_client": publisher.youtube_has_client()}


@app.patch("/api/accounts/{aid}")
def patch_account(aid: int, p: AccountPatch):
    if p.enabled is not None:
        db.update("accounts", {"id": aid}, enabled=int(p.enabled))
    if p.slots is not None:
        clean = sorted({s.strip() for s in p.slots if s.strip() and len(s.strip().split(":")) == 2})
        db.update("accounts", {"id": aid}, slots=clean)
    if p.privacy in ("public", "unlisted", "private"):
        db.update("accounts", {"id": aid}, privacy=p.privacy)
    return {"ok": True}


@app.delete("/api/accounts/{aid}")
def delete_account(aid: int):
    db.delete("accounts", {"id": aid, "platform": {"$ne": "export"}})
    db.update("posts", {"account_id": aid, "status": "scheduled"}, status="failed", error="account removed")
    return {"ok": True}


@app.post("/api/accounts/youtube/client")
def youtube_client(f: ClientFile):
    try:
        publisher.youtube_save_client(f.text)
    except Exception as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.post("/api/accounts/youtube/auth_url")
def youtube_auth_url(request: Request):
    if not publisher.youtube_has_client():
        raise HTTPException(400, "upload your Google OAuth client file first")
    base = auth.PUBLIC_URL or f'{request.headers.get("x-forwarded-proto", request.url.scheme)}://{request.headers.get("host", request.url.netloc)}'
    return {"url": publisher.youtube_auth_url(base), "web": publisher.youtube_is_web_client()}


@app.get("/api/accounts/youtube/callback")
async def youtube_callback(request: Request):
    """Google sends the browser here (Web OAuth client); finish, then back to the Accounts page."""
    from fastapi.responses import RedirectResponse
    try:
        await asyncio.to_thread(publisher.youtube_finish, str(request.url))
        events.log("YouTube channel connected (with analytics + playlists)")
    except Exception as e:
        events.log(f"YouTube connect failed: {e}")
    return RedirectResponse("/#accounts")


class PastedUrl(BaseModel):
    url: str


@app.post("/api/accounts/youtube/finish")
async def youtube_finish(p: PastedUrl):
    try:
        aid = await asyncio.to_thread(publisher.youtube_finish, p.url)
    except Exception as e:
        raise HTTPException(400, f"YouTube connect failed: {e}")
    events.log("YouTube channel connected (with analytics + playlists)")
    return {"ok": True, "id": aid}


@app.post("/api/accounts/instagram/connect")
async def instagram_connect(t: TokenIn):
    try:
        aid = await asyncio.to_thread(publisher.instagram_connect, t.token, t.ig_user_id)
    except Exception as e:
        raise HTTPException(400, str(e))
    events.log("Instagram account connected")
    return {"ok": True, "id": aid}


@app.post("/api/posts/{pid}/now")
async def post_now(pid: int):
    await scheduler.post(pid)
    return {"ok": True}


@app.post("/api/posts/{pid}/cancel")
def cancel_post(pid: int):
    db.update("posts", {"id": pid, "status": "scheduled"}, status="failed", error="cancelled")
    events.publish("posts", None)
    return {"ok": True}


# ---------------------------------------------------------------- settings / logs
@app.get("/api/settings")
def get_settings():
    return {"values": db.settings(), "defaults": DEFAULT_SETTINGS}


@app.put("/api/settings")
def put_settings(values: dict):
    db.set_settings(values)
    events.on_loop(lambda: asyncio.create_task(manager.reconcile()))   # plain def runs in a worker thread
    return db.settings()


class BarIn(BaseModel):
    bar: int


@app.post("/api/bar")
async def set_bar(p: BarIn):
    """The one number that splits Waiting from Below the bar: posting score for Twitch and YouTube.
    Re-checks waiting and below-bar clips right away (no AI cost)."""
    bar = max(0, min(100, int(p.bar)))
    db.set_settings({"auto_approve_min_virality_twitch": bar, "auto_approve_min_virality_yt": bar})
    checked, up, down = await asyncio.to_thread(publisher.rescore_rejected)
    return {"bar": bar, "checked": checked, "approved": up, "lowered": down}


@app.post("/api/rescore")
async def rescore():
    """Re-check waiting and below-bar clips with the current score settings (no AI cost)."""
    checked, up, down = await asyncio.to_thread(publisher.rescore_rejected)
    return {"checked": checked, "approved": up, "lowered": down}


# ---------------------------------------------------------------- Editor (your footage -> AI edit)
def _eview(p):
    p = dict(p)
    s3 = p.get("in_s3") and storage.enabled()
    # on disk -> /media link; moved to S3 -> signed S3 link
    link = lambda f: media_url(f) if f and Path(f).exists() else storage.url(f) if f and s3 else None
    for k in ("render_path", "preview_path", "thumb_path"):
        p[k.replace("_path", "_url")] = link(p.get(k))
    p["history"] = [{**h, "url": link(h["render_path"]), "preview_url": link(h.get("preview_path"))}
                    for h in (p.get("history") or [])]
    for f in p.get("files") or []:
        f["url"] = link(pdir(p["id"]) / "files" / f["name"])
    p["notes"] = {k: {kk: vv for kk, vv in v.items() if kk != "words"} for k, v in (p.get("notes") or {}).items()}
    return p


@app.get("/api/editor")
def editor_list():
    return [_eview(p) for p in db.find("eprojects", {}, sort=[("id", -1)], limit=50,
                                       fields=["name", "status", "stage", "progress", "thumb_path", "updated_at", "aspect"])]


class EProjectIn(BaseModel):
    name: str | None = None
    links: list[str] | None = None
    guide: str | None = None
    prompt: str | None = None
    aspect: str | None = None
    length: int | None = None
    look: str | None = None
    voiceover: bool | None = None


@app.post("/api/editor")
def editor_create(p: EProjectIn):
    from .editor import FIELDS as EF
    pid = db.insert("eprojects", dict(EF, name=(p.name or "New edit")[:80], created_at=time.time(), updated_at=time.time()))
    pdir(pid)
    return {"id": pid}


@app.get("/api/editor/{pid}")
def editor_get(pid: int):
    p = db.find_one("eprojects", {"id": pid})
    if not p:
        raise HTTPException(404)
    return _eview(p)


@app.patch("/api/editor/{pid}")
def editor_patch(pid: int, p: EProjectIn):
    vals = {k: v for k, v in p.model_dump().items() if v is not None}
    if "aspect" in vals and vals["aspect"] not in ("16:9", "9:16", "1:1"):
        raise HTTPException(400, "aspect must be 16:9, 9:16 or 1:1")
    if "links" in vals:
        vals["links"] = [u.strip() for u in vals["links"] if u.strip().startswith("http")][:6]
        vals["style"] = None                      # re-study references when they change
    db.update("eprojects", {"id": pid}, updated_at=time.time(), **vals)
    return {"ok": True}


EBUSY = ("queued", "ingesting", "planning", "rendering")
EKINDS = ("footage", "reference", "image", "music", "font", "other")


@app.put("/api/editor/{pid}/files")
async def editor_upload(pid: int, request: Request, name: str, kind: str | None = None):
    """Raw-body upload (streamed to disk, any size): fetch(url, {method: "PUT", body: file})."""
    p = await asyncio.to_thread(db.find_one, "eprojects", {"id": pid})
    if not p:
        raise HTTPException(404)
    fn = safe_name(name)
    dest = pdir(pid) / "files" / fn
    # disk writes happen off the event loop (in 8 MB pieces), so a big upload never stalls the panel
    f = await asyncio.to_thread(open, dest, "wb")
    try:
        buf = bytearray()
        async for chunk in request.stream():
            buf += chunk
            if len(buf) >= 8 << 20:
                await asyncio.to_thread(f.write, bytes(buf))
                buf.clear()
        await asyncio.to_thread(f.write, bytes(buf))
    finally:
        await asyncio.to_thread(f.close)
    k = kind if kind in EKINDS else kind_of(fn)
    files = [x for x in (p.get("files") or []) if x["name"] != fn] + [{"name": fn, "kind": k, "size": dest.stat().st_size}]
    notes = {kk: vv for kk, vv in (p.get("notes") or {}).items() if kk != fn}
    await asyncio.to_thread(lambda: db.update("eprojects", {"id": pid}, files=files, notes=notes, updated_at=time.time(),
                                              **({"style": None} if k == "reference" else {})))
    return {"ok": True, "name": fn, "kind": k}


@app.patch("/api/editor/{pid}/files/{name}")
def editor_file_kind(pid: int, name: str, kind: str):
    p = db.find_one("eprojects", {"id": pid})
    if not p:
        raise HTTPException(404)
    if kind not in EKINDS:
        raise HTTPException(400, "unknown file type")
    files = [{**x, "kind": kind} if x["name"] == name else x for x in (p.get("files") or [])]
    db.update("eprojects", {"id": pid}, files=files, style=None, updated_at=time.time())
    return {"ok": True}


@app.delete("/api/editor/{pid}/files/{name}")
def editor_file_delete(pid: int, name: str):
    p = db.find_one("eprojects", {"id": pid})
    if not p:
        raise HTTPException(404)
    storage.delete(pdir(pid) / "files" / safe_name(name))
    db.update("eprojects", {"id": pid}, files=[x for x in (p.get("files") or []) if x["name"] != name],
              notes={k: v for k, v in (p.get("notes") or {}).items() if k != name}, updated_at=time.time())
    return {"ok": True}


class FeedbackIn(BaseModel):
    feedback: str | None = None


@app.post("/api/editor/{pid}/run")
def editor_run(pid: int, f: FeedbackIn):
    p = db.find_one("eprojects", {"id": pid})
    if not p:
        raise HTTPException(404)
    if not (p.get("prompt") or "").strip():
        raise HTTPException(400, "tell the AI what to make first")
    if p["status"] in EBUSY:
        raise HTTPException(400, "already working on it")
    db.update("eprojects", {"id": pid}, status="queued", error=None, stage="Queued", progress=0,
              feedback=(f.feedback or "").strip() or None, updated_at=time.time())
    editor.poke()
    return {"ok": True}


@app.delete("/api/editor/{pid}")
def editor_delete(pid: int):
    p = db.find_one("eprojects", {"id": pid})
    if p and p["status"] in EBUSY:     # the worker would recreate the folder and leave orphan files
        raise HTTPException(400, "still editing; wait until it finishes")
    storage.delete_dir(pdir(pid))                 # disk and S3
    db.delete("eprojects", {"id": pid})
    return {"ok": True}


@app.get("/api/costs")
def costs_report():
    from . import costs
    return costs.report()


@app.get("/api/costs/aws")
def costs_aws(period: str = "month", group: str = "service", group2: str = "", start: str = "", end: str = "",
              refresh: bool = False):
    from . import costs
    key = f"aws_bill|{period}|{group}|{group2}" + (f"|{start}|{end}" if period == "custom" else "")
    if refresh:                                   # bypass the 6 h cache (a few cents of Cost Explorer requests)
        costs.db.col("cost_cache").delete_many({"_id": {"$in": [key, "credits_left"]}})
    return {**costs.aws_bill(period, group, group2=group2, start=start or None, end=end or None),
            "credits_left": costs.credits_left()}


@app.get("/api/costs/instances")
def costs_instances(period: str = "month", start: str = "", end: str = "", refresh: bool = False):
    from . import costs
    if refresh:
        costs.db.col("cost_cache").delete_many({"_id": {"$regex": "^instances\\|"}})
    return costs.instances(period, start or None, end or None)


@app.get("/api/stats")
def machine_stats(since: float = 0, host: str = ""):
    import socket
    import time as _t
    from . import stats
    me = socket.gethostname()
    hosts = [{"name": me, "role": "main", "alive": True}] + [
        {"name": w["_id"], "role": "worker", "alive": w.get("ts", 0) > _t.time() - 30, "slots": w.get("slots"), "running": w.get("running")}
        for w in db.col("workers").find().sort("_id", 1)]
    if host and host != me:
        return {**stats.remote(host, since), "hosts": hosts, "host": host,
                "app": {"jobs_running": next((h.get("running") for h in hosts if h["name"] == host), None)}}
    st = manager.state()
    return {**stats.snapshot(since), "hosts": hosts, "host": me, "app": {
        "recording": sum(1 for c in st["channels"] if c["watching"]), "queue": st["queue"], "paused": st.get("paused"),
        "editor_busy": db.editor_busy(), "director": getattr(director, "busy", None)}}


@app.get("/api/youtube/cookies")
def yt_cookies_status(test: bool = False):
    return ytcookies.check() if test else ytcookies.status()


@app.put("/api/youtube/cookies")
async def yt_cookies_upload(request: Request):
    """Raw cookies.txt body. Tested with yt-dlp before it replaces the current cookies."""
    data = await request.body()
    if len(data) > 2 << 20:
        raise HTTPException(413, "too big for a cookies.txt")
    try:
        return await asyncio.to_thread(ytcookies.replace, data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/logs")
def logs(limit: int = 200):
    return db.logs(limit)


# ---------------------------------------------------------------- Director (long videos)
class LinkIn(BaseModel):
    url: str


@app.get("/api/director")
def director_state():
    return director_panel(director)


@app.post("/api/director/link")
def director_link(l: LinkIn):
    try:
        return director.add_manual(l.url)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/director/collect")
async def director_collect():
    async def go():
        for fn in (director.collect_live, director.collect_twitch):
            await fn()
        await asyncio.to_thread(director.collect_youtube)
        director.poke()
    events.spawn(go())
    return {"ok": True}


@app.post("/api/director/plan")
async def director_plan(replace: bool = False):
    from datetime import datetime, timezone
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    n = await director.plan_day(day, replace=replace)
    if not n:
        raise HTTPException(400, f"Nothing planned: needs 8+ ready library moments (now {len(director.library())}) "
                                 f"and a YouTube account without a video today.")
    return {"planned": n}


@app.post("/api/director/links/{lid}/{action}")
def director_link_action(lid: int, action: str):
    l = db.find_one("dlinks", {"id": lid})
    if not l:
        raise HTTPException(404, "no such link")
    if action == "now":                      # watch next, ahead of the queue and the daily cap
        if l["status"] == "scanning":
            raise HTTPException(400, "already being watched")
        db.update("dlinks", {"id": lid}, priority=1, status="new", error=None)
    elif action == "skip":
        if l["status"] == "scanning":
            raise HTTPException(400, "already being watched")
        db.update("dlinks", {"id": lid}, status="skipped", priority=0)
    else:
        raise HTTPException(400, "unknown action")
    director.poke()
    events.publish("director", None)
    return {"ok": True}


@app.post("/api/director/videos/{vid}/{action}")
def director_video(vid: int, action: str):
    v = db.find_one("dvideos", {"id": vid})
    if not v:
        raise HTTPException(404, "no such video")
    if action == "post":
        if v["status"] != "ready":
            raise HTTPException(400, "the video isn't ready yet")
        events.on_loop(lambda: asyncio.create_task(director.post_due(vid, force=True)))   # plain def runs in a worker thread
    elif action in ("approve", "unapprove"):
        db.update("dvideos", {"id": vid}, approved=(action == "approve"))
    elif action == "make":                   # make it anyway (below the critic's bar) or retry a failed render
        if v["status"] not in ("rejected", "failed", "ready"):
            raise HTTPException(400, f"can't remake while {v['status']}")
        db.update("dsegments", {"id": {"$in": [i["segment_id"] for i in v["plan"]["items"]]}}, used_by=vid)
        db.update("dvideos", {"id": vid}, status="planned", error=None, retry_at=0)
        director.poke()
    elif action == "delete":
        if v["status"] in ("posting", "voicing", "rendering"):
            raise HTTPException(400, f"busy ({v['status']}), try again in a minute")
        director._drop_video(vid)
    else:
        raise HTTPException(400, "unknown action")
    events.publish("director", None)
    return {"ok": True}


@app.websocket("/ws")
async def ws(sock: WebSocket):
    if not auth.ws_allowed(sock):
        await sock.close(code=1008)
        return
    await sock.accept()
    qu = events.subscribe()
    try:
        await sock.send_json({"type": "state", "data": manager.state()})
        while True:
            await sock.send_json(await qu.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        events.unsubscribe(qu)
