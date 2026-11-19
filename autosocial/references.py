"""Reference study: what the best GTA 6 videos on YouTube are doing right now.

Once a day: the most-viewed GTA 6 videos of the week (6-40 min long), their auto-subtitles (what is said and
when), chapters and titles. Claude turns that into a playbook (hooks, structure, pacing, narration voice, what
the packaging promises) that the Director's showrunner and script doctor follow.
"""
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import List

from pydantic import BaseModel

from . import db
from .config import PYTHON, yt_cookie_args
from .events import log
from .judge import ask

SEARCHES = ["https://www.youtube.com/results?search_query=GTA+6&sp=EgQIAxAB",              # this week, videos
            "https://www.youtube.com/results?search_query=GTA+6+streamers&sp=EgQIAxAB",
            "https://www.youtube.com/results?search_query=GTA+6+funny+moments&sp=EgQIAxAB"]


def _ytdlp(args, timeout=180):
    r = subprocess.run([PYTHON, "-m", "yt_dlp", "--no-warnings", *yt_cookie_args("refs"), *args],
                       capture_output=True, text=True, timeout=timeout)
    return r.stdout


def _vtt_text(path):
    """Auto-subs (VTT) -> '[m:ss] text' lines, de-duplicated (YouTube repeats rolling lines)."""
    out, last = [], ""
    t = None
    for line in Path(path).read_text(encoding="utf8", errors="ignore").splitlines():
        m = re.match(r"(\d+):(\d+):(\d+)\.\d+ -->", line)
        if m:
            t = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            continue
        txt = re.sub(r"<[^>]+>", "", line).strip()
        if not txt or txt == last or "-->" in txt or txt.startswith(("WEBVTT", "Kind:", "Language:")):
            continue
        last = txt
        out.append((t or 0, txt))
    merged, cur, start = [], [], None
    for t, txt in out:
        if start is None:
            start = t
        cur.append(txt)
        if t - start >= 8:
            merged.append(f"[{start // 60}:{start % 60:02d}] {' '.join(cur)}")
            cur, start = [], None
    if cur:
        merged.append(f"[{(start or 0) // 60}:{(start or 0) % 60:02d}] {' '.join(cur)}")
    return merged


def _listen(e, td, cfg):
    """YouTube's captions need a PO token we don't have, so: download the audio (fast) and transcribe the
    first 8 minutes (the hook and the opening beats matter most) plus 2 minutes from the middle."""
    from .config import FFMPEG
    from .transcribe import transcribe
    _ytdlp(["-f", "ba/b", "-x", "--audio-format", "m4a", "-o", f"{td}/{e['id']}.%(ext)s",
            f"https://www.youtube.com/watch?v={e['id']}"], 600)
    src = Path(td) / f"{e['id']}.m4a"
    if not src.exists():
        return []
    dur = e.get("duration") or 600
    lines = []
    for start, length in ((0, 480), (max(480, dur // 2), 120)):
        if start >= dur:
            continue
        wav = Path(td) / f"{e['id']}_{start}.wav"
        subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", str(start), "-t", str(length), "-i",
                        str(src), "-ac", "1", "-ar", "16000", str(wav)], timeout=300)
        if wav.exists():
            tx = transcribe(wav, cfg, "en")
            if start:
                lines.append(f"--- from the middle ({start // 60} min) ---")
            lines += [f"[{int(start + s['s']) // 60}:{int(start + s['s']) % 60:02d}] {s['text']}" for s in tx["segments"]]
    return lines


def top_videos(n=6):
    seen, es = set(), []
    for url in SEARCHES:
        for l in _ytdlp(["--flat-playlist", "--playlist-end", "30", "-j", url]).splitlines():
            try:
                e = json.loads(l)
            except Exception:
                continue
            if e["id"] in seen or not (360 <= (e.get("duration") or 0) <= 2400):
                continue
            seen.add(e["id"])
            es.append(e)
    es.sort(key=lambda e: -(e.get("view_count") or 0))
    return es[:n]


class Playbook(BaseModel):
    formats_working: List[str]
    hook_patterns: List[str]
    structure_and_pacing: List[str]
    narration_voice: List[str]
    editing_cues: List[str]
    packaging: List[str]
    avoid: List[str]


SYSTEM = """You study the best-performing GTA 6 YouTube videos of this week to teach an AI showrunner and
scriptwriter how to make videos that hold viewers. You get, for each video: title, views, length, channel,
chapters and the transcript (with timestamps; the first minutes matter most).

Write a practical playbook from what these videos ACTUALLY do (quote short examples, cite which video):
- formats_working: which video formats/angles get views right now and why.
- hook_patterns: exactly how the first 15-30 seconds are built (first line, promise, open loops, cold open).
- structure_and_pacing: how long each beat runs, how they move between moments, where they re-hook, how they end.
- narration_voice: how the narrator talks (sentence length, humour, attitude, slang, reacting vs explaining).
- editing_cues: what the transcript reveals about editing (meme sounds, music drops, captions, zooms, cuts).
- packaging: what titles promise and how.
- avoid: what would feel cheap, slow or AI-made next to these.
Be concrete and short; each item one or two sentences."""


def refresh(cfg, force=False):
    doc = db.col("dtrends").find_one({"_id": "playbook"}) or {}
    if not force and time.time() - (doc.get("ts") or 0) < 20 * 3600:
        return doc.get("playbook")
    vids = top_videos()
    parts = []
    with tempfile.TemporaryDirectory() as td:
        for e in vids:
            lines = _listen(e, td, cfg)
            info = {}
            try:
                info = json.loads(_ytdlp(["-J", "--skip-download", f"https://www.youtube.com/watch?v={e['id']}"]) or "{}") or {}
            except Exception:
                pass
            chap = ", ".join(f"{int(c['start_time']) // 60}:{int(c['start_time']) % 60:02d} {c['title']}"
                             for c in (info.get("chapters") or [])[:20])
            parts.append(f"=== \"{e.get('title')}\" by {e.get('channel')} | {int(e.get('view_count') or 0):,} views | "
                         f"{(e.get('duration') or 0) // 60} min\nChapters: {chap or 'none'}\nTRANSCRIPT:\n"
                         + "\n".join(lines)[:14000])
    if not parts:
        return doc.get("playbook")
    pb = ask(SYSTEM, [{"type": "text", "text": "\n\n".join(parts)}], Playbook, cfg).parsed_output.model_dump()
    db.col("dtrends").replace_one({"_id": "playbook"}, {"_id": "playbook", "ts": time.time(), "playbook": pb,
                                                        "videos": [{"title": e.get("title"), "views": e.get("view_count"),
                                                                    "url": f"https://youtu.be/{e['id']}"} for e in vids]},
                                  upsert=True)
    log(f"director: studied {len(parts)} top GTA 6 videos for this week's playbook")
    return pb


def text():
    doc = db.col("dtrends").find_one({"_id": "playbook"}) or {}
    pb = doc.get("playbook")
    if not pb:
        return "(no reference study yet)"
    out = ["Studied: " + "; ".join(f"\"{v['title']}\" ({int(v.get('views') or 0):,} views)" for v in doc.get("videos", []))]
    for k, v in pb.items():
        out.append(f"{k.replace('_', ' ').upper()}:\n" + "\n".join(f"- {x}" for x in v))
    return "\n".join(out)
