"""Background music for long videos: NoCopyrightSounds (NCS) releases from their YouTube channel.

NCS lets creators use their releases in YouTube videos as long as the track is credited in the description,
so every video that uses a track gets the credit lines from `credit()`. Tracks are downloaded once into
data/music/ with a .json next to each (title, link, energy 0-1).
"""
import json
import random
import re
import subprocess
from pathlib import Path

from .config import DATA, FFMPEG, PYTHON, yt_cookie_args
from .events import log

MUSIC_DIR = DATA / "music"
MUSIC_DIR.mkdir(parents=True, exist_ok=True)
NCS = "https://www.youtube.com/@NoCopyrightSounds/videos"


def tracks():
    out = []
    for j in sorted(MUSIC_DIR.glob("*.json")):
        try:
            t = json.loads(j.read_text(encoding="utf8"))
            if (MUSIC_DIR / t["file"]).exists():
                out.append({**t, "path": str(MUSIC_DIR / t["file"])})
        except Exception:
            pass
    return out


def _energy(path):
    import numpy as np
    pcm = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", "4000",
                          "-f", "s16le", "pipe:1"], capture_output=True).stdout
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if not len(a):
        return 0.5
    win = a[: len(a) // 4000 * 4000].reshape(-1, 4000)
    rms = np.sqrt((win ** 2).mean(axis=1))
    onset = np.abs(np.diff(rms)).mean() * 40              # how punchy (beats) vs smooth
    return float(min(1.0, max(0.0, rms.mean() * 3 + onset)))


def ensure(n=24):
    """Download up to n recent NCS releases (audio only). Safe to call often: skips what's there."""
    have = {t["id"] for t in tracks()}
    if len(have) >= n:
        return len(have)
    args = [PYTHON, "-m", "yt_dlp", "--no-warnings", *yt_cookie_args("music")]
    r = subprocess.run(args + ["--flat-playlist", "--playlist-end", "80", "-j", NCS], capture_output=True, text=True,
                       timeout=180)
    es = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
    es = [e for e in es if "NCS" in (e.get("title") or "") and 100 < (e.get("duration") or 0) < 420]
    es.sort(key=lambda e: -(e.get("view_count") or 0))
    for e in es:
        if len(have) >= n:
            break
        if e["id"] in have:
            continue
        f = MUSIC_DIR / f"{e['id']}.m4a"
        d = subprocess.run(args + ["-f", "ba/b", "-x", "--audio-format", "m4a", "-o", str(MUSIC_DIR / f"{e['id']}.%(ext)s"),
                                   f"https://www.youtube.com/watch?v={e['id']}"], capture_output=True, text=True, timeout=300)
        if d.returncode != 0 or not f.exists():
            log(f"music: {e.get('title')} download failed", "warn")
            continue
        title = re.sub(r"\s*\|\s*.*$", "", e.get("title") or "").strip()
        meta = {"id": e["id"], "file": f.name, "title": title, "url": f"https://youtu.be/{e['id']}",
                "duration": e.get("duration"), "energy": round(_energy(f), 3)}
        (MUSIC_DIR / f"{e['id']}.json").write_text(json.dumps(meta), encoding="utf8")
        have.add(e["id"])
    log(f"music: {len(have)} NCS tracks ready")
    return len(have)


def pick(mood="hype", exclude=(), rng=None):
    """A track for the mood: hype = high energy, chill = low. Never one already used in this video."""
    ts = [t for t in tracks() if t["id"] not in exclude] or tracks()
    if not ts:
        return None
    ts.sort(key=lambda t: t["energy"], reverse=(mood != "chill"))
    rng = rng or random
    return rng.choice(ts[: max(3, len(ts) // 3)])


def credit(used):
    """Description lines NCS asks for."""
    lines = []
    for t in used:
        lines += [f"Music: {t['title']}", "Music provided by NoCopyrightSounds", f"Watch: {t['url']}", ""]
    return "\n".join(lines).strip()
