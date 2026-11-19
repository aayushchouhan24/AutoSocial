"""Speech-to-text with word timestamps (faster-whisper; GPU when available)."""
import os
import site
import sys
import threading
from pathlib import Path

from .events import log

_model = None
_batched = None
_device = None
_lock = threading.Lock()


def _add_cuda_dlls():
    # pip wheels nvidia-cublas-cu12 / nvidia-cudnn-cu12 put DLLs in site-packages/nvidia/*/bin
    roots = site.getsitepackages() + [str(Path(sys.prefix) / "Lib" / "site-packages")]
    for r in roots:
        nv = Path(r) / "nvidia"
        if nv.exists():
            for b in nv.glob("*/bin"):
                os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")
                if hasattr(os, "add_dll_directory"):
                    try:
                        os.add_dll_directory(str(b))
                    except OSError:
                        pass


def _load(cfg, force_cpu=False):
    global _model, _device
    from faster_whisper import WhisperModel
    if not force_cpu:
        try:
            _add_cuda_dlls()
            _model = WhisperModel(cfg["whisper_model"], device="cuda", compute_type="int8_float16")
            _device = "cuda"
            log(f"whisper {cfg['whisper_model']} loaded on GPU")
            return
        except Exception as e:
            log(f"whisper GPU load failed ({e}); using CPU", "warn")
    _model = WhisperModel(cfg["whisper_cpu_model"], device="cpu", compute_type="int8")
    _device = "cpu"
    log(f"whisper {cfg['whisper_cpu_model']} loaded on CPU")


def _audio(path):
    """Decode to 16 kHz mono float32 with ffmpeg (avoids PyAV version issues)."""
    import numpy as np
    from .config import FFMPEG
    from .media import run
    pcm = run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
               "-f", "s16le", "pipe:1"])
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def _run(path, language=None):
    from faster_whisper import BatchedInferencePipeline
    global _batched
    if _device == "cuda":
        if _batched is None or _batched.model is not _model:
            _batched = BatchedInferencePipeline(model=_model)
        segs, info = _batched.transcribe(_audio(path), batch_size=16, word_timestamps=True, vad_filter=True,
                                            language=language)
    else:
        segs, info = _model.transcribe(_audio(path), language=language, word_timestamps=True, vad_filter=True, beam_size=5,
                                       condition_on_previous_text=False)
    words, segments = [], []
    for s in segs:
        segments.append({"s": round(s.start, 2), "e": round(s.end, 2), "text": s.text.strip()})
        for w in s.words or []:
            words.append({"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)})
    return {"language": info.language, "segments": segments, "words": words,
            "text": " ".join(s["text"] for s in segments)}


def audio_clock(path):
    """Knots [(decoded_s, clip_s)] that map a time in the decoded audio (what Whisper hears: samples back to
    back) to the clip's own clock (stream timestamps, which the video, ffmpeg -ss and the render use).
    The 4 s buffer segments leave a 20-35 ms hole in the audio timestamps at every seam. Plain decoding drops
    the holes, so without this mapping word times fall behind ~0.7% (about 1 s, 3 minutes into a clip) and
    captions show up early."""
    import json
    from fractions import Fraction
    from .config import FFPROBE
    from .media import run
    # decoded frames, not packets: in MP4 a packet's duration is stretched over the hole after it, so only the
    # real sample count per frame shows where the holes are
    j = json.loads(run([FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=time_base,sample_rate:format=start_time:frame=pts,nb_samples", "-of", "json",
                        str(path)]))
    if not j.get("streams"):
        return []
    tb = Fraction(j["streams"][0]["time_base"])
    sr = int(j["streams"][0]["sample_rate"])
    zero = Fraction(j.get("format", {}).get("start_time") or "0")      # ffmpeg -ss counts from here
    knots, pos, end = [], Fraction(0), None
    for fr in j.get("frames", []):
        pts, n = fr.get("pts"), fr.get("nb_samples")
        if pts is None or not n:
            continue
        t, d = pts * tb, Fraction(int(n), sr)
        if end is None or abs(t - end) > Fraction(1, 500):               # timestamp jump > 2 ms
            knots.append((float(pos), float(t - zero)))
        pos += d
        end = t + d
    return knots


def to_clip_clock(tx, path):
    """Move a transcript's word/segment times from decoded-audio time onto the clip's clock (idempotent)."""
    import bisect
    if not tx or tx.get("clock") == "clip":
        return tx
    knots = audio_clock(path)
    if knots:
        xs = [k[0] for k in knots]

        def f(t):
            i = max(0, bisect.bisect_right(xs, t) - 1)
            return round(max(0.0, knots[i][1] + float(t) - knots[i][0]), 2)

        for w in tx.get("words", []):
            w["s"], w["e"] = f(w["s"]), f(w["e"])
        for s in tx.get("segments", []):
            s["s"], s["e"] = f(s["s"]), f(s["e"])
    tx["clock"] = "clip"
    return tx


def transcribe(path, cfg, language=None):
    with _lock:
        if _model is None:
            _load(cfg)
        try:
            tx = _run(path, language)
        except RuntimeError as e:       # e.g. missing cuBLAS DLL only shows up at first inference
            if _device == "cuda":
                log(f"whisper GPU inference failed ({e}); switching to CPU", "warn")
                _load(cfg, force_cpu=True)
                tx = _run(path, language)
            else:
                raise
    return to_clip_clock(tx, path)


# ---------------------------------------------------------------- Hinglish
DEVANAGARI = __import__("re").compile(r"[ऀ-ॿ]")
HINGLISH_SYSTEM = """You fix and convert live-stream speech transcripts for short-video captions. The speech is
Hindi/Hinglish from an Indian gaming creator. Output Hinglish: Hindi written in English letters the way Indian
creators and their fans type on YouTube/Instagram.

Rules:
- Exactly ONE output word for each numbered input word, same order, same numbering. Never merge, split, add
  or drop words; if a word is filler noise, still return a short word for it.
- Common spellings: bhai, yaar, nahi, kya, hai, hain, haan, accha, theek, kar raha, kar rahe, chal, chalo, abhi,
  bahut, matlab, kyunki, mujhe, tujhe, humein, wala, wali, sab, log, dekho, arre, abe, oye, pakka, ekdum, bas.
- English words in English spelling: game, car, police, mission, map, bro, guys, chat, like, subscribe, stream.
- Fix words the speech model clearly misheard, using the sentence around them, the streamer and the game
  (GTA 6 places/people: Vice City, Leonida, Port Gellhorn, Lucia, Jason; GTA 5: Los Santos). Only fix when the
  intended word is obvious from context; otherwise keep the sound.
- Numbers as digits (5, 10K). No punctuation except ? and ! at the end of a word when it's clearly a question
  or exclamation.
- Strong swear words: mask the middle with ** (f**k, ch**d, b**ch, m**c). Mild ones stay (abe, saala).
Return only the words list."""


def hinglish(tx, cfg, context=""):
    """Turn a Hindi transcript into clean Hinglish captions word by word (timings untouched): converts the
    script, fixes clear mis-hearings from context, keeps spellings consistent, masks strong swears."""
    from typing import List
    from pydantic import BaseModel
    from .judge import ask

    class Out(BaseModel):
        words: List[str]

    words = tx.get("words", [])
    if not words:
        return tx
    CHUNK = 160
    for k in range(0, len(words), CHUNK):
        chunk = words[k:k + CHUNK]
        listing = "\n".join(f"{i + 1}. {w['w']}" for i, w in enumerate(chunk))
        # surrounding speech as plain sentences helps the model understand what is being said
        prev = " ".join(w["w"] for w in words[max(0, k - 40):k])
        text = (f"{context}\nEarlier speech (context only, do not output): {prev or '(start)'}\n\n"
                f"Convert these {len(chunk)} words:\n{listing}")
        try:
            out = ask(HINGLISH_SYSTEM, [{"type": "text", "text": text}], Out, cfg).parsed_output.words
        except Exception as e:
            log(f"hinglish conversion failed: {str(e)[:150]}", "warn")
            return tx
        out = [str(o).strip().split(". ", 1)[-1] if str(o).strip()[:1].isdigit() and ". " in str(o) else str(o).strip()
               for o in out]
        if len(out) != len(chunk):
            log(f"hinglish: got {len(out)} words for {len(chunk)}; keeping originals where missing", "warn")
            out = (out + [w["w"] for w in chunk])[:len(chunk)]
        for w, o in zip(chunk, out):
            if o:
                w["w"] = o
    for s in tx.get("segments", []):                     # rebuild segment text from the words
        s["text"] = " ".join(w["w"] for w in words if s["s"] - 0.05 <= w["s"] < s["e"] + 0.05) or s["text"]
    tx["text"] = " ".join(s["text"] for s in tx.get("segments", []))
    tx["script"] = "hinglish"
    return tx


def speech_language(channel, cfg):
    """Your YouTube creators speak Hindi/Hinglish: forcing Hindi stops Whisper from mis-detecting mixed
    Hindi-English as English (garbled / translated captions). Hindi output is then converted to Hinglish."""
    if str(channel).startswith("yt-"):
        return cfg.get("youtube_speech_language") or None
    return None
