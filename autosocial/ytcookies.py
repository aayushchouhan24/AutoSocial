"""YouTube cookies: test, keep fresh, replace from the panel.

YouTube shows datacenter IPs a "confirm you're not a bot" wall; a signed-in cookies.txt gets past it. Google rotates
those cookies while they're used, and kills them when the same session is used elsewhere. So:
  - every 30 min the cookies are tested with yt-dlp; yt-dlp saves the rotated cookies, and those become the main
    file (they keep living as long as they're used)
  - when they die, the panel says so and takes a new cookies.txt (tested before it replaces anything)
Getting brand-new cookies needs a Google sign-in, which only a person can do."""
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .config import PYTHON, YT_COOKIES, YT_PROXY, _YT_COOKIE_COPIES
from .events import log

TEST_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"     # a short, permanent public video
EVERY = 1800
_status = {"present": False, "ok": None, "checked_at": 0.0, "error": "", "updated_at": 0.0}
_lock = threading.Lock()


def status():
    _status["present"] = YT_COOKIES.is_file()
    _status["updated_at"] = YT_COOKIES.stat().st_mtime if _status["present"] else 0.0
    if _status["updated_at"] > _status["checked_at"] + 5 and _status["ok"] is False:   # replaced since the last
        _status.update(ok=None, error="")                                             # check: test it soon
        threading.Thread(target=check, daemon=True).start()
    return dict(_status)


def valid_format(text: str) -> str | None:
    """None if it looks like a Netscape cookies.txt with a signed-in YouTube session, else what's wrong."""
    rows = [ln.split("\t") for ln in text.splitlines() if ln.strip() and not ln.startswith("#") or ln.startswith("#HttpOnly_")]
    rows = [r for r in rows if len(r) == 7]
    if not rows:
        return "not a cookies.txt file (Netscape format, 7 tab-separated columns)"
    yt = {r[5] for r in rows if "youtube.com" in r[0]}
    if not yt:
        return "it has no youtube.com cookies"
    if not yt & {"SID", "__Secure-3PSID", "__Secure-1PSID", "SAPISID", "LOGIN_INFO"}:
        return "the YouTube cookies aren't signed in (no SID/SAPISID): export them while logged in to YouTube"
    return None


def _test(path: Path) -> tuple[bool, str]:
    """yt-dlp through the same proxy the recorders use. It also writes the rotated cookies back into `path`."""
    args = [PYTHON, "-m", "yt_dlp", "--cookies", str(path), "--no-warnings", "--skip-download", "--print", "id", TEST_URL]
    if YT_PROXY:
        args[3:3] = ["--proxy", YT_PROXY]
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False, "the test timed out"
    if r.returncode == 0:
        return True, ""
    err = (r.stderr or r.stdout).strip().splitlines()
    msg = next((ln for ln in reversed(err) if "ERROR" in ln), err[-1] if err else "yt-dlp failed")
    return False, ("YouTube still asks to confirm you're not a bot: these cookies are expired or signed out"
                   if "not a bot" in msg else msg[-300:])


def _install(src: Path, fresh=False):
    """Make src the main cookies file (processes copy it on their next start). fresh: a different session, so
    drop every process's own copy too (they'd otherwise keep using the dead one)."""
    tmp = YT_COOKIES.with_suffix(".new")
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o600)
    os.replace(tmp, YT_COOKIES)
    for f in _YT_COOKIE_COPIES.glob("*.txt") if fresh and _YT_COOKIE_COPIES.is_dir() else []:
        f.unlink(missing_ok=True)


def check(refresh=True):
    """Test the current cookies; when they work, keep the rotated copy yt-dlp saved (that keeps them alive)."""
    with _lock:
        if not YT_COOKIES.is_file():
            _status.update(ok=None, error="no cookies file", checked_at=time.time())
            return status()
        was = _status["ok"]
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d) / "c.txt"
            shutil.copyfile(YT_COOKIES, copy)
            ok, err = _test(copy)
            if ok and refresh and not valid_format(copy.read_text(encoding="utf8", errors="ignore")):
                _install(copy)
        _status.update(ok=ok, error=err, checked_at=time.time())
        if was is not False and not ok:
            log(f"YouTube cookies stopped working ({err}). Upload new ones: sidebar > YouTube cookies", "error")
        return status()


def replace(data: bytes):
    """A cookies.txt from the panel: checked and tested before it replaces the current one."""
    text = data.decode("utf8", errors="ignore")
    bad = valid_format(text)
    if bad:
        raise ValueError(bad)
    with tempfile.TemporaryDirectory() as d:
        new = Path(d) / "c.txt"
        new.write_text(text, encoding="utf8")
        ok, err = _test(new)
        if not ok:
            raise ValueError(err)
        with _lock:
            _install(new, fresh=True)
            _status.update(ok=True, error="", checked_at=time.time())
    log("YouTube cookies replaced from the panel; YouTube streams reconnect within 90 s")
    return status()


def start():
    def loop():
        time.sleep(60)
        while True:
            try:
                check()
            except Exception as e:
                log(f"YouTube cookies check failed: {e}", "warn")
            time.sleep(EVERY)
    threading.Thread(target=loop, daemon=True, name="ytcookies").start()
