"""Extra moment finders on top of chat/audio spikes.

motion_loop  - live visual signal: keyframes of each new 4 s segment are compared, so big on-screen changes
               (cutscene starts, explosions, a new area) feed the detector. Keyframes only = very cheap.
StoryScanner - every few minutes, for the biggest live streams, the AI reads the last ~3 minutes of
               transcript + chat and points out moments the spike detector misses: story reveals, first
               reactions to something new, a great line, wholesome moments, quiet tension that pays off.
"""
import asyncio
import subprocess
import time
from typing import List, Literal

import numpy as np
from pydantic import BaseModel

from . import db
from .config import CLIPS_DIR, FFMPEG
from .events import log
from .recorder import NO_WINDOW, segments

KEYS = (32, 18)            # tiny grayscale keyframes (w, h)


def _keyframes(seg):
    """Grayscale keyframes of one .ts segment (Twitch keyframes every ~2 s)."""
    r = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-skip_frame", "nokey", "-i", str(seg),
                        "-an", "-fps_mode", "passthrough", "-vf", f"scale={KEYS[0]}:{KEYS[1]},format=gray", "-f", "rawvideo", "pipe:1"],
                       capture_output=True, timeout=30, creationflags=NO_WINDOW)
    a = np.frombuffer(r.stdout, dtype=np.uint8)
    n = a.size // (KEYS[0] * KEYS[1])
    return a[: n * KEYS[0] * KEYS[1]].reshape(n, KEYS[1], KEYS[0]).astype(np.int16) if n else None


async def motion_loop(mgr):
    last_seen: dict[str, float] = {}
    last_frame: dict[str, np.ndarray] = {}
    sem = asyncio.Semaphore(6)               # keyframe decodes in parallel

    async def one(lg):
        segs = segments(lg)[:-1]              # skip the segment still being written
        for ts, p in [(ts, p) for ts, p in segs if ts > last_seen.get(lg, time.time() - 20)][-2:]:
            last_seen[lg] = ts
            try:
                async with sem:
                    fr = await asyncio.to_thread(_keyframes, p)
            except Exception:
                continue
            if fr is None or not len(fr) or lg not in mgr.detectors:
                continue
            prev = last_frame.get(lg)
            seq = ([prev] if prev is not None else []) + list(fr)
            for k in range(1, len(seq)):
                mgr.detectors[lg].add_motion(ts + (k - 1) * 2, float(np.abs(seq[k] - seq[k - 1]).mean()))
            last_frame[lg] = fr[-1]

    while True:
        await asyncio.sleep(4)
        live = [lg for lg, r in list(mgr.recorders.items()) if r.state == "live" and lg in mgr.detectors]
        await asyncio.gather(*(one(lg) for lg in live), return_exceptions=True)


# ---------------------------------------------------------------- AI story scan
class Find(BaseModel):
    t: float                # seconds from the start of the window where the moment peaks
    kind: Literal["story", "reveal", "first_reaction", "funny", "fail", "rage", "wholesome", "epic", "wtf"]
    why: str
    score: float            # 0-1: how sure you are this makes a good short on its own


class Finds(BaseModel):
    moments: List[Find]


SCAN_SYSTEM = """You scout a live Twitch/YouTube stream for a viral clip channel. You get the last few minutes of
the stream as a timestamped transcript plus the live chat. Find moments worth a 30-50 s short that a chat-spike
detector would miss: story twists and reveals, the streamer's first reaction to something new (a mechanic,
place, character, car, feature), a great line or joke, a fail, rage, a wholesome moment, quiet tension that
pays off. Use chat to judge what viewers found interesting. Ignore menus, loading, ads, small talk, reading
chat, and anything still building up with no payoff yet. Return an empty list if nothing qualifies. Be strict:
score 0.8+ only for moments you'd bet on."""

from .judge import AUDIENCE as _AUD
SCAN_SYSTEM += _AUD


class StoryScanner:
    def __init__(self, mgr):
        self.mgr = mgr
        self.last: dict[str, float] = {}

    async def run(self):
        while True:
            await asyncio.sleep(60)
            cfg = db.settings()
            if not cfg.get("story_scan_enabled", True):
                continue
            every = float(cfg.get("story_scan_minutes", 10)) * 60
            live = [lg for lg, r in self.mgr.recorders.items() if r.state == "live" and time.time() - r.since > 200]
            # your YouTube creators first, then Twitch by viewers
            live.sort(key=lambda lg: (not lg.startswith("yt-"), -(self.mgr.live.get(lg, {}).get("viewer_count") or 0)))
            n = int(cfg.get("story_scan_channels", 6)) + sum(1 for lg in live if lg.startswith("yt-"))
            for lg in live[:n]:
                if time.time() - self.last.get(lg, 0) >= every:
                    self.last[lg] = time.time()
                    asyncio.create_task(self._scan(lg, cfg))

    async def _scan(self, lg, cfg):
        from .judge import ask
        from .media import extract
        from .transcribe import speech_language, transcribe
        try:
            end = time.time() - 6
            start = end - float(cfg.get("story_scan_window", 180))
            work = CLIPS_DIR / "_scan" / lg
            raw, cs = await asyncio.to_thread(extract, lg, start, end, work)
            async with self.mgr.pipeline.gpu:
                tx = await asyncio.to_thread(transcribe, raw, cfg,
                                             speech_language(lg, cfg))
            langs = cfg.get("auto_languages") or []
            if (langs and tx.get("language") not in langs) or len(tx.get("words", [])) < 40:
                return
            det = self.mgr.detectors.get(lg)
            chat = det.chat_between(cs, end + 10) if det else []
            info = self.mgr.live.get(lg, {})
            text = (f"Streamer: {lg} | Game: {info.get('game_name') or '?'} | Title: {info.get('title') or '?'}\n\n"
                    "TRANSCRIPT:\n" + "\n".join(f"[{s['s']:6.1f}] {s['text']}" for s in tx["segments"]) +
                    "\n\nCHAT:\n" + ("\n".join(f"[{ts - cs:6.1f}] {u}: {x}" for ts, u, x in chat) or "(none)"))
            async with self.mgr.pipeline.ai:
                resp = await asyncio.to_thread(ask, SCAN_SYSTEM, [{"type": "text", "text": text}], Finds, cfg)
            for f in resp.parsed_output.moments:
                if f.score < float(cfg.get("story_scan_min", 0.7)):
                    continue
                peak = cs + f.t
                near = db.exists("moments", {"channel": lg, "peak_ts": {"$gt": peak - 90, "$lt": peak + 90}})
                if near:
                    continue                    # the spike detector already caught it
                log(f"[{lg}] story scan: {f.kind} ({f.score:.2f}) - {f.why[:120]}")
                await self.mgr.create_moment({
                    "channel": lg, "peak_ts": peak, "start_ts": peak - float(cfg["pre_sec"]),
                    "end_ts": peak + float(cfg["post_sec"]), "score": round(f.score * 10, 1),
                    "category_guess": f.kind, "trigger": "ai_scan", "signals": {"scan": f.why},
                })
        except Exception as e:
            log(f"[{lg}] story scan failed: {str(e)[:200]}", "warn")
