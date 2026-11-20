"""Orchestrator: decides which streams to record, wires chat/audio/clips into the live
detectors, turns detections into moments and hands them to the pipeline."""
import asyncio
import time
from pathlib import Path

from . import db, ytcookies
from .chat import ChatClient
from .detector import ChannelDetector
from .events import log, publish
from .pipeline import Pipeline, public
from .recorder import Recorder, cleanup_buffer
from .twitch_api import Helix


class Manager:
    def __init__(self):
        self.loop = None
        self.helix = Helix()
        self.chat = ChatClient(self._on_chat, self._on_chat_event)
        self.recorders: dict[str, Recorder] = {}
        self.detectors: dict[str, ChannelDetector] = {}
        self.live: dict[str, dict] = {}          # helix stream info by login
        self.auto: list[str] = []                 # auto-discovered logins
        self.pipeline = Pipeline(self)
        self.ytchat = {}                          # YouTube chat readers by login
        self._yt_lag: dict[str, float] = {}       # measured YouTube chat delay per source

    # ---------------------------------------------------------------- inputs
    def _det(self, login):
        if login not in self.detectors:
            self.detectors[login] = ChannelDetector(login)
        return self.detectors[login]

    def _yt_chat(self, ch, ts, user, text):      # from YouTube chat reader threads
        now = time.time()
        if now - ts > 90:
            return                                 # backlog from before we joined: not live signal
        # YouTube hands chat over in batches ~5-10 s late. Shift every message by the measured delay so the
        # real spacing between messages is kept (no fake spike each time a batch lands).
        lag = self._yt_lag.get(ch, now - ts)
        lag = 0.9 * lag + 0.1 * (now - ts)
        self._yt_lag[ch] = lag
        self.loop.call_soon_threadsafe(self._on_chat, ch, ts + lag, user, text, {})

    def _on_chat(self, ch, ts, user, text, tags):
        if ch in self.detectors:
            self.detectors[ch].add_message(ts, user, text)

    def _on_chat_event(self, ch, ts, kind, tags):
        if ch in self.detectors:
            self.detectors[ch].add_event(ts, kind, tags)

    def _on_audio(self, login, ts, dbfs):     # called from recorder threads
        self.loop.call_soon_threadsafe(self._audio_main, login, ts, dbfs)

    def _audio_main(self, login, ts, dbfs):
        if login in self.detectors:
            self.detectors[login].add_audio(ts, dbfs)

    # ---------------------------------------------------------------- loops
    async def start(self):
        self.loop = asyncio.get_running_loop()
        from .render import ensure_sfx
        await asyncio.to_thread(ensure_sfx)
        if not self.helix.enabled:
            log("TWITCH_CLIENT_ID/SECRET not set: auto-discovery and Twitch-clip signals are off; "
                "manual channels still record", "warn")
        await self.pipeline.resume()
        from .scanner import StoryScanner, motion_loop
        self.scanner = StoryScanner(self)
        tasks = [self.chat.run(), self._watch_loop(), self._tick_loop(), self._clips_loop(),
                 motion_loop(self), self.scanner.run(),
                 self._cleanup_loop(), self.pipeline.run()]
        await asyncio.gather(*tasks)

    async def _watch_loop(self):
        while True:
            try:
                await self.reconcile()
            except Exception as e:
                log(f"watcher error: {e}", "error")
            await asyncio.sleep(60)

    async def reconcile(self):
        cfg = db.settings()
        manual = db.find("channels", {"source": "manual", "enabled": 1}, sort=[("priority", -1)])
        disabled = {c["login"] for c in db.find("channels", {"enabled": 0}, fields=["login"])}
        yt = {c["login"]: c["url"] for c in manual if c.get("url")}     # YouTube live sources
        logins = [c["login"] for c in manual if not c.get("url")]
        if self.helix.enabled:
            live = await self.helix.streams_for(logins) if logins else {}
            cats = cfg.get("auto_categories") or ([cfg["auto_category"]] if cfg.get("auto_category") else [])
            langs = cfg.get("auto_languages") or ([cfg["auto_language"]] if cfg.get("auto_language") else [])
            per_cat, priority = [], []        # top N per game; "Name | N" = priority game with its own N
            for entry in cats:
                cat, _, n = entry.partition("|")
                cat = cat.strip()
                want_n = int(n) if n.strip().isdigit() else int(cfg["auto_top_n"])
                picks = []
                if want_n <= 0:
                    continue
                try:
                    top = await self.helix.top_streams(cat, 60, langs or None)
                except Exception as e:
                    log(f"category {cat!r}: {e}", "warn")
                    continue
                for s in top:
                    lg = s["user_login"].lower()
                    if s["viewer_count"] >= int(cfg["auto_min_viewers"]) and lg not in logins \
                            and lg not in disabled and lg not in live:
                        live[lg] = s
                        picks.append(lg)
                    if len(picks) >= want_n:
                        break
                (priority if n.strip().isdigit() else per_cat).append(picks)
            # priority games first (all their picks), then round-robin across the rest
            auto = [lg for p in priority for lg in p]
            auto += [lg for rnd in range(max((len(p) for p in per_cat), default=0))
                     for p in per_cat if rnd < len(p) for lg in [p[rnd]]]
            self.live, self.auto = live, auto
            for lg in auto:
                if not db.exists("channels", {"login": lg}):
                    db.insert("channels", dict(login=lg, display_name=live[lg]["user_name"], source="auto",
                                               enabled=1, created_at=time.time()))
            # manual channels first (by priority), then auto picks; offline manual ones are skipped
            want = list(yt) + [l for l in logins if l in live] + auto
            # a YouTube source whose streamer is live on Twitch too (channel "yt-<login>", or its `twitch` field):
            # record Twitch instead (no YouTube bot wall/cookies, and no duplicate clips of the same stream)
            twins = {c["login"]: (c.get("twitch") or c["login"].removeprefix("yt-")).lower() for c in manual if c.get("url")}
            if twins:
                try:
                    on_twitch = await self.helix.streams_for([t for t in twins.values() if t not in disabled])
                except Exception as e:
                    on_twitch = {}
                    log(f"Twitch check for YouTube channels failed: {e}", "warn")
                for y, t in twins.items():
                    if t in on_twitch:
                        live.setdefault(t, on_twitch[t])
                        want = [x for x in want if x != t]
                        want[want.index(y)] = t
        else:
            want = list(yt) + logins
        want = want[: int(cfg["max_recorders"])]

        for lg in list(self.recorders):
            if lg not in want:
                self.recorders.pop(lg).stop()
                if lg in self.ytchat:
                    self.ytchat.pop(lg).stop()
                await self.chat.part(lg)
                log(f"[{lg}] stopped watching")
        for lg in want:
            if lg not in self.recorders:
                r = Recorder(lg, cfg["quality"], self._on_audio, yt.get(lg))
                self.recorders[lg] = r
                self._det(lg)
                r.start()
                if lg not in yt:
                    await self.chat.join(lg)
                else:
                    self.detectors[lg].no_chat = True    # until chat starts flowing
                    from .ytchat import YTChatReader
                    self.ytchat[lg] = YTChatReader(lg, yt[lg], self._yt_chat)
                log(f"[{lg}] watching")
        publish("state", self.state())

    async def _tick_loop(self):
        while True:
            await asyncio.sleep(1)
            cfg = db.settings()
            now = time.time()
            stats = {}
            for lg, det in list(self.detectors.items()):
                rec = self.recorders.get(lg)
                if not rec:
                    continue
                try:
                    m = det.tick(now, cfg)
                except Exception as e:
                    log(f"[{lg}] detector error: {e}", "error")
                    continue
                stats[lg] = det.last
                if m and rec.state == "live":
                    await self.create_moment(m)
            if stats:
                publish("stats", stats)

    async def create_moment(self, m):
        if m.get("trigger") == "auto":
            # cap per channel so 24 streams can't flood the pipeline; keep the best of each hour
            cap = int(db.setting("max_clips_per_channel_hour") or 4)
            n = db.count("moments", {"channel": m["channel"], "created_at": {"$gt": time.time() - 3600}})
            if n >= cap and not str(m["channel"]).startswith("yt-"):
                return None
        info = self.live.get(m["channel"], {})
        mid = db.insert("moments", dict(
            channel=m["channel"], peak_ts=m["peak_ts"], start_ts=m["start_ts"], end_ts=m["end_ts"], score=m["score"],
            category_guess=m["category_guess"], signals=m["signals"], trigger=m["trigger"], status="detected",
            stream_title=info.get("title"), game=info.get("game_name"), created_at=time.time(), updated_at=time.time()))
        log(f"#{mid} moment on {m['channel']}: {m['category_guess']} score {m['score']} ({m['trigger']})")
        publish("moment", public(db.moment(mid)))
        await self.pipeline.enqueue(mid)
        return mid

    async def clip_now(self, login, seconds_back=45):
        det = self._det(login)
        return await self.create_moment(det.manual_moment(seconds_back, db.settings()))

    async def _clips_loop(self):
        """Viewer-created Twitch clips = humans voting that something just happened."""
        from datetime import datetime
        while True:
            await asyncio.sleep(60)
            if not self.helix.enabled:
                continue
            for lg in list(self.recorders):
                try:
                    for c in await self.helix.recent_clips(lg, time.time() - 180):
                        ts = datetime.fromisoformat(c["created_at"].replace("Z", "+00:00")).timestamp()
                        self._det(lg).add_twitch_clip(ts)
                except Exception as e:
                    log(f"[{lg}] clips poll failed: {e}", "warn")

    async def _cleanup_loop(self):
        while True:
            await asyncio.sleep(60)
            try:
                await asyncio.to_thread(cleanup_buffer, int(db.setting("buffer_minutes")))
                await asyncio.to_thread(cleanup_finished)
                if time.time() - getattr(self, "_mirrored", 0) > 3600:
                    self._mirrored = time.time()
                    from . import offload
                    await asyncio.to_thread(offload.mirror_shared)
            except Exception as e:
                log(f"cleanup error: {e}", "warn")

    # ---------------------------------------------------------------- panel state
    def state(self):
        chans = {c["login"]: c for c in db.find("channels")}
        rows = []
        for lg in sorted(set(self.recorders) | {l for l, c in chans.items() if c["source"] == "manual"}):
            r = self.recorders.get(lg)
            s = self.live.get(lg, {})
            c = chans.get(lg, {})
            rows.append({
                "login": lg, "source": c.get("source", "auto"), "enabled": c.get("enabled", 1), "url": c.get("url"),
                "chat_mode": (self.ytchat[lg].mode if lg in self.ytchat else "twitch"),
                "chat_count": (self.ytchat[lg].count if lg in self.ytchat else None),
                "watching": bool(r), "rec_state": r.state if r else "idle", "rec_error": r.last_error if r else "",
                "viewers": s.get("viewer_count"), "title": s.get("title"), "game": s.get("game_name"),
                "stats": self.detectors[lg].last if lg in self.detectors else {},
                "series": list(self.detectors[lg].series)[-180:] if lg in self.detectors else [],
            })
        return {"channels": rows, "helix": self.helix.enabled, "chat": self.chat.connected,
                "queue": self.pipeline.queue.qsize(), "paused": db.editor_busy(), "yt_cookies": ytcookies.status()}


def cleanup_finished(grace_min=20):
    """Delete a clip's video files once it's done: posted (all uploads finished), rejected, dismissed or failed.
    Keeps the database row (title, score, links) so history still shows in the panel."""
    import shutil
    from .config import CLIPS_DIR, EXPORT_DIR, RENDERS_DIR
    cutoff = time.time() - grace_min * 60
    freed = 0
    # Below-bar clips: drop the raw footage after the grace period but keep the finished short for 6 h,
    # so you can still pick one on the View page and post it yourself.
    for r in db.find("moments", {"status": {"$in": ["rejected", "review"]}, "updated_at": {"$lt": cutoff},
                                 "clip_path": {"$ne": None}, "render_path": {"$ne": None}},
                     fields=["render_path"]):
        keep = Path(r["render_path"])
        for d in [CLIPS_DIR / str(r["id"])]:
            if d.exists():
                freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                shutil.rmtree(d, ignore_errors=True)
        rd = RENDERS_DIR / str(r["id"])
        if rd.exists():
            for f in rd.rglob("*"):
                if f.is_file() and f.resolve() != keep.resolve() and f.suffix != ".jpg":
                    freed += f.stat().st_size
                    f.unlink(missing_ok=True)
        db.update("moments", {"id": r["id"]}, clip_path=None)
    long_cut = time.time() - 6 * 3600
    rows = db.find("moments", {"$and": [
        {"$or": [{"status": {"$in": ["posted", "dismissed", "failed"]}, "updated_at": {"$lt": cutoff}},
                 {"status": {"$in": ["rejected", "review"]}, "updated_at": {"$lt": long_cut}}]},
        {"$or": [{"render_path": {"$ne": None}}, {"clip_path": {"$ne": None}}]}]}, fields=["id"])
    for r in rows:
        mid = r["id"]
        if db.exists("posts", {"moment_id": mid, "status": {"$in": ["scheduled", "posting"]}}):
            continue                                   # an upload is still pending
        if waiting_for_more_channels(mid):
            continue                                   # a best clip that other channels still need
        for d in [CLIPS_DIR / str(mid), RENDERS_DIR / str(mid)] + list(EXPORT_DIR.glob(f"*/{mid}_*")):
            if d.exists():
                freed += sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                shutil.rmtree(d, ignore_errors=True)
        db.update("moments", {"id": mid}, render_path=None, clip_path=None, thumb_path=None)
    scan = CLIPS_DIR / "_scan"                         # story-scan scratch
    if scan.exists():
        for d in scan.iterdir():
            if d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
    if rows:
        log(f"cleanup: deleted video files of {len(rows)} finished clips ({freed / 1e9:.1f} GB)")


def waiting_for_more_channels(mid):
    """True for a best clip (all-channels score) that some enabled channel hasn't posted yet, while fresh."""
    from .publisher import clip_score
    cfg = db.settings()
    m = db.find_one("moments", {"id": mid})
    if not m or time.time() - m["created_at"] > float(cfg["max_clip_age_hours"]) * 3600:
        return False
    if clip_score(m) < float(cfg.get("all_channels_min_score", 75)):
        return False
    social = [a["id"] for a in db.find("accounts", {"enabled": 1, "platform": {"$ne": "export"}})]
    have = {p["account_id"] for p in db.find("posts", {"moment_id": mid, "status": "posted"})}
    return any(a not in have for a in social)
