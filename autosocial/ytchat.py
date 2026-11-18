"""YouTube live chat for YouTube sources.

Primary: yt-dlp follows the live chat in real time (no quota; unofficial: can break when YouTube changes).
Backup:  official YouTube Data API liveChatMessages, polled every ~2.5 min with your connected YouTube
         login (free, ~5 quota points per poll). Used automatically when yt-dlp produces nothing.
Messages go into the same detector as Twitch chat, so YouTube streams get chat velocity / mood / "clip it".
"""
import asyncio
import json
import subprocess
import sys
import threading
import time

from .config import DATA, yt_cookie_args
from .events import log
from .recorder import NO_WINDOW

CHAT_DIR = DATA / "ytchat"
CHAT_DIR.mkdir(parents=True, exist_ok=True)


def _parse_line(line):
    """yt-dlp live_chat json line -> [(ts, user, text)]"""
    out = []
    try:
        d = json.loads(line)
    except ValueError:
        return out
    for a in d.get("replayChatItemAction", {}).get("actions", []):
        r = a.get("addChatItemAction", {}).get("item", {}).get("liveChatTextMessageRenderer")
        if not r:
            continue
        txt = "".join(x.get("text") or (x.get("emoji", {}).get("shortcuts") or [""])[0]
                      for x in r.get("message", {}).get("runs", []))
        user = (r.get("authorName") or {}).get("simpleText") or "?"
        ts = int(r.get("timestampUsec") or 0) / 1e6 or time.time()
        out.append((ts, user, txt))
    return out


class YTChatReader:
    """One per YouTube source. Runs yt-dlp; falls back to the official API if yt-dlp stays silent."""

    def __init__(self, login, url, on_message):
        self.login, self.url, self.on_message = login, url, on_message
        self.mode = "starting"          # yt-dlp | api | off
        self.last_msg = 0.0
        self.count = 0
        self._stop = threading.Event()
        self._proc = None
        threading.Thread(target=self._run, daemon=True, name=f"ytchat-{login}").start()

    def stop(self):
        self._stop.set()
        if self._proc:
            try:
                self._proc.kill()
            except Exception:
                pass

    def _emit(self, ts, user, text):
        self.last_msg = time.time()
        self.count += 1
        self.on_message(self.login, ts, user, text)

    def _run(self):
        fails = 0
        while not self._stop.is_set():
            got = self._run_ytdlp()
            if self._stop.is_set():
                break
            fails = 0 if got else fails + 1
            if fails >= 2:                       # yt-dlp not working right now: official API for 30 min
                log(f"[{self.login}] chat: yt-dlp gave nothing, using the official API for a while", "warn")
                self._run_api(minutes=30)
                fails = 0
            self._stop.wait(20)

    # ---- primary: yt-dlp
    def _run_ytdlp(self):
        self.mode = "yt-dlp"
        out = CHAT_DIR / f"{self.login}.%(ext)s"
        part = CHAT_DIR / f"{self.login}.live_chat.json.part"
        for f in CHAT_DIR.glob(f"{self.login}.live_chat.json*"):
            f.unlink(missing_ok=True)
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "yt_dlp", *yt_cookie_args(f"chat-{self.login}"), "--skip-download", "--write-subs", "--sub-langs", "live_chat",
             "--no-warnings", "--quiet", "--no-continue", "-o", str(out), self.url],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        got, pos, started = 0, 0, time.time()
        while not self._stop.is_set():
            time.sleep(2)
            target = part if part.exists() else CHAT_DIR / f"{self.login}.live_chat.json"
            if target.exists():
                with open(target, encoding="utf8", errors="ignore") as fh:
                    fh.seek(pos)
                    data = fh.read()
                    # only consume complete lines
                    cut = data.rfind("\n")
                    if cut >= 0:
                        pos += len(data[:cut + 1].encode("utf8"))
                        for line in data[:cut + 1].splitlines():
                            for ts, user, text in _parse_line(line):
                                self._emit(ts, user, text)
                                got += 1
            if self._proc.poll() is not None:
                break
            if not got and time.time() - started > 150:      # nothing after 2.5 min: give up this try
                self._proc.kill()
                break
        return got

    # ---- backup: official API
    def _run_api(self, minutes):
        from . import db
        from .publisher import _yt_client
        self.mode = "api"
        acc = db.find_one("accounts", {"platform": "youtube", "enabled": 1}, sort=[("id", 1)]) or \
            db.find_one("accounts", {"platform": "youtube"}, sort=[("id", 1)])
        if not acc:
            self.mode = "off"
            return
        try:
            vid = subprocess.run([sys.executable, "-m", "yt_dlp", *yt_cookie_args(f"chat-{self.login}"), "--print", "id", "--no-warnings", self.url],
                                 capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW).stdout.strip()
            yt = _yt_client(acc)
            items = yt.videos().list(part="liveStreamingDetails", id=vid).execute().get("items", [])
            chat_id = items and items[0].get("liveStreamingDetails", {}).get("activeLiveChatId")
            if not chat_id:
                return
            token, end = None, time.time() + minutes * 60
            while not self._stop.is_set() and time.time() < end:
                r = yt.liveChatMessages().list(liveChatId=chat_id, part="snippet,authorDetails",
                                               pageToken=token, maxResults=2000).execute()
                for it in r.get("items", []):
                    sn = it.get("snippet", {})
                    if sn.get("type") != "textMessageEvent":
                        continue
                    from datetime import datetime
                    ts = datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00")).timestamp()
                    self._emit(ts, it.get("authorDetails", {}).get("displayName", "?"),
                               sn.get("textMessageDetails", {}).get("messageText", ""))
                token = r.get("nextPageToken")
                self._stop.wait(max(150, r.get("pollingIntervalMillis", 0) / 1000))   # ~5 points per poll
        except Exception as e:
            log(f"[{self.login}] chat API error: {str(e)[:200]}", "warn")
