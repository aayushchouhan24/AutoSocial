"""Live recorder: streamlink -> ffmpeg -> 4s .ts segments (rolling buffer) + live audio loudness."""
import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

import re

from .config import BUFFER_DIR, FFMPEG, PYTHON, TWITCH_OAUTH_TOKEN, YT_BLOCKED_HELP, YT_BLOCKED_MSG, yt_cookie_args
from .events import log, publish

SEG_SECONDS = 4
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def seg_time(p: Path) -> float:
    return datetime.strptime(p.stem, "%Y%m%d_%H%M%S").timestamp()


def segments(login: str):
    d = BUFFER_DIR / login
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.ts")):
        try:
            out.append((seg_time(p), p))
        except ValueError:
            pass
    return out


class Recorder:
    def __init__(self, login, quality, on_audio, url=None):
        self.url = url or f"https://twitch.tv/{login}"
        self.login = login
        self.quality = quality
        self.on_audio = on_audio            # (login, ts, dbfs)
        self.dir = BUFFER_DIR / login
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state = "starting"             # starting | live | offline | error | stopped
        self.since = time.time()
        self.last_error = ""
        self._stop = threading.Event()
        self._procs = []
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"rec-{login}")

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._kill()
        self._set("stopped")

    def _set(self, state, err=""):
        if state != self.state:
            self.state, self.since = state, time.time()
            publish("recorder", {"login": self.login, "state": state, "error": err})
        self.last_error = err or self.last_error

    def _kill(self):
        for p in self._procs:
            try:
                p.kill()
            except Exception:
                pass
        self._procs = []

    def _run(self):
        while not self._stop.is_set():
            started = time.time()
            try:
                self._record_once()
            except Exception as e:
                self._set("error", str(e))
                log(f"[{self.login}] recorder error: {e}", "error")
            self._kill()
            if self._stop.is_set():
                break
            # quick exit = offline; otherwise the stream dropped -> retry fast
            wait = (90 if self.is_youtube else 45) if time.time() - started < 20 else 3
            if self.state == "live":
                log(f"[{self.login}] stream ended/dropped, retrying in {wait}s", "warn")
            if self.state != "error":           # keep the error visible in the panel until it clears
                self._set("offline")
            self._stop.wait(wait)

    @property
    def is_youtube(self):
        return "youtu" in self.url

    def _source_cmd(self):
        if self.is_youtube:
            # yt-dlp instead of streamlink: it takes a cookies file, which YouTube needs from datacenter IPs
            h = re.search(r"(\d{3,4})p", self.quality)
            fmt = f"best[height<={h.group(1)}]/best" if h else "best"
            return [PYTHON, "-m", "yt_dlp", *yt_cookie_args(f"rec-{self.login}"), "-f", fmt, "--hls-use-mpegts", "--no-part",
                    "--no-warnings", "--quiet", "-o", "-", self.url]
        sl_cmd = [PYTHON, "-m", "streamlink", "--stdout", "--loglevel", "warning",
                  "--twitch-low-latency", "--hls-live-edge", "3", "--stream-segment-threads", "2",
                  "--retry-open", "1"]
        if TWITCH_OAUTH_TOKEN and "twitch.tv" in self.url:
            sl_cmd += ["--twitch-api-header", f"Authorization=OAuth {TWITCH_OAUTH_TOKEN}"]
        return sl_cmd + [self.url, self.quality]

    def _record_once(self):
        sl_cmd = self._source_cmd()

        ff_cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-fflags", "+genpts", "-i", "pipe:0",
                  # 1) copy video+audio into 4s segments named by wall-clock start
                  "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy",
                  "-f", "segment", "-segment_time", str(SEG_SECONDS), "-reset_timestamps", "1",
                  "-strftime", "1", str(self.dir / "%Y%m%d_%H%M%S.ts"),
                  # 2) decoded mono 16 kHz audio to stdout for live loudness
                  "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"]

        sl = subprocess.Popen(sl_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        ff = subprocess.Popen(ff_cmd, stdin=sl.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=NO_WINDOW)
        sl.stdout.close()
        self._procs = [sl, ff]

        sl_err = []
        threading.Thread(target=lambda: sl_err.extend(sl.stderr.read().decode("utf8", "ignore").splitlines()[-5:]),
                         daemon=True).start()

        chunk = 16000 * 2 // 2   # 0.5 s of s16 mono
        got_audio = False
        while not self._stop.is_set():
            buf = ff.stdout.read(chunk)
            if not buf:
                break
            if not got_audio:
                got_audio = True
                self._set("live")
                log(f"[{self.login}] recording live")
            a = np.frombuffer(buf, dtype=np.int16).astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(a * a)) + 1e-9)
            self.on_audio(self.login, time.time(), 20 * np.log10(rms))
        ff.wait(timeout=10)
        if got_audio and not self._stop.is_set():       # a live stream dropped: say why
            try:
                sl.wait(timeout=5)
            except Exception:
                pass
            ff_err = ff.stderr.read().decode("utf8", "ignore").strip().splitlines()[-2:] if ff.stderr else []
            why = " | ".join(l.strip() for l in (sl_err[-2:] + ff_err) if l.strip())
            log(f"[{self.login}] drop: source exit {sl.poll()}, ffmpeg exit {ff.poll()}: {why[-300:] or 'no message'}", "warn")
        if not got_audio:
            msg = " | ".join(l for l in sl_err if l.strip())
            if "confirm you" in msg and "not a bot" in msg:
                if self.last_error != YT_BLOCKED_MSG:
                    log(f"[{self.login}] {YT_BLOCKED_MSG} Fix: {YT_BLOCKED_HELP}", "error")
                self._set("error", YT_BLOCKED_MSG)
            elif "No playable streams" in msg or "not currently live" in msg or "offline" in msg.lower() or not msg:
                self._set("offline")
            else:
                self._set("error", msg[-300:])


def cleanup_buffer(minutes: int):
    cutoff = time.time() - minutes * 60
    removed = 0
    for d in BUFFER_DIR.iterdir():
        if not d.is_dir():
            continue
        for ts, p in segments(d.name):
            if ts < cutoff:
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
    return removed
