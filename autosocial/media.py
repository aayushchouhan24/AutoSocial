"""ffmpeg helpers: cut a moment out of the rolling buffer, grab frames, probe, facecam detection."""
import json
import subprocess
from pathlib import Path

from .config import FFMPEG, FFPROBE
from .recorder import NO_WINDOW, SEG_SECONDS, segments


def run(cmd, cwd=None, timeout=900):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} failed: {r.stderr.decode('utf8', 'ignore')[-800:]}")
    return r.stdout


def probe(path):
    out = run([FFPROBE, "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
               "-of", "json", str(path)])
    j = json.loads(out)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), {})
    has_audio = any(s["codec_type"] == "audio" for s in j["streams"])
    try:
        num, den = (v.get("r_frame_rate") or "30/1").split("/")
        fps = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        fps = 30.0
    return {"w": int(v.get("width", 1920)), "h": int(v.get("height", 1080)), "fps": fps,
            "duration": float(j["format"].get("duration", 0)), "audio": has_audio}


def extract(login, start_ts, end_ts, out_dir: Path):
    """Concat the buffer segments covering [start_ts, end_ts] into raw.mp4. Returns (path, real_start_ts)."""
    segs = segments(login)
    if not segs:
        raise RuntimeError("no buffered segments for channel")
    chosen = []
    for i, (ts, p) in enumerate(segs):
        nxt = segs[i + 1][0] if i + 1 < len(segs) else ts + SEG_SECONDS
        if nxt > start_ts and ts < end_ts:
            chosen.append((ts, p))
    if not chosen:
        raise RuntimeError("moment is outside the rolling buffer (already deleted or not recorded)")
    out_dir.mkdir(parents=True, exist_ok=True)
    lst = out_dir / "concat.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for _, p in chosen), encoding="utf8")
    raw = out_dir / "raw.mp4"
    run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(raw)])
    lst.unlink(missing_ok=True)
    return raw, chosen[0][0]


def frame(src, t, out, width=640):
    run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0, t):.2f}", "-i", str(src),
         "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out)])
    return out


_GPU = None


def has_gpu():
    """An NVIDIA GPU is usable here (the main server). ffmpeg is built with CUDA/NVENC everywhere, so ask the system."""
    global _GPU
    if _GPU is None:
        import os
        _GPU = os.path.exists("/dev/nvidia0") or os.path.exists("/dev/nvidiactl")
    return _GPU


def cuda_in():
    """ffmpeg input flags for GPU decoding, or nothing on a machine without a GPU (the worker)."""
    return ["-hwaccel", "cuda"] if has_gpu() else []


def tiny_frames(src, fps=4):
    """64x36 grayscale frames at `fps` as raw bytes. Decodes on the GPU when it can (about 10x less CPU)."""
    tail = ["-an", "-f", "rawvideo", "pipe:1"]
    try:
        return run([FFMPEG, "-hide_banner", "-loglevel", "error", "-hwaccel", "cuda", "-hwaccel_output_format", "cuda",
                    "-i", str(src), "-vf", f"fps={fps},scale_cuda=64:36,hwdownload,format=nv12,format=gray"] + tail)
    except Exception:
        pass                                          # no GPU / odd file: same frames on the CPU
    return run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf",
                f"fps={fps},scale=64:36,format=gray"] + tail)


def timeline(src, words, chat_lines, clip_start_ts):
    """Per-second analysis of a raw clip: loudness, motion, scene cuts, speech and chat.
    Used by the judge/editor to trim and by the renderer to remove dead air."""
    import numpy as np
    from collections import Counter
    from .detector import classify

    info = probe(src)
    n = max(1, int(info["duration"]))
    # audio loudness per second
    loud = [-90.0] * n
    if info["audio"]:
        # aresample fills the audio timestamp holes at buffer-segment seams, so second s of the samples is
        # second s of the clip (plain decoding drifts ~0.7%, like Whisper did before transcribe.audio_clock)
        pcm = run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(src), "-vn",
                   "-af", "aresample=async=1:min_hard_comp=0.01:first_pts=0", "-ac", "1", "-ar", "8000",
                   "-f", "s16le", "pipe:1"])
        a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        for s in range(n):
            seg = a[s * 8000:(s + 1) * 8000]
            if len(seg):
                loud[s] = round(float(20 * np.log10(np.sqrt(np.mean(seg * seg)) + 1e-9)), 1)
    # motion + scene cuts from tiny grayscale frames at 4 fps
    raw = tiny_frames(src)
    fr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 36, 64).astype(np.int16)
    diffs = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2)) if len(fr) > 1 else np.zeros(0)
    motion, cuts = [0.0] * n, [False] * n
    for i, d in enumerate(diffs):
        s = min(n - 1, (i + 1) // 4)
        motion[s] = max(motion[s], float(d))
        if d > 40:
            cuts[s] = True
    # speech + chat
    wps = Counter(int(w["s"]) for w in words)
    chat, mood = Counter(), {}
    for ts, user, text in chat_lines:
        s = int(ts - clip_start_ts)
        if 0 <= s < n:
            chat[s] += 1
            hits, _ = classify(text)
            for h in hits:
                mood.setdefault(s, Counter())[h] += 1
    rows = []
    for s in range(n):
        rows.append({"t": s, "loud": loud[s], "motion": round(motion[s], 1), "cut": cuts[s], "words": wps.get(s, 0),
                     "chat": chat.get(s, 0), "mood": mood[s].most_common(1)[0][0] if s in mood else ""})
    return rows


def dead_air(rows, words, start, end, min_sec=1.4, pad=0.25):
    """Stretches inside [start, end] with no speech and below-median loudness and motion -> cut list."""
    import statistics
    if not rows:
        return []
    ql = statistics.median(r["loud"] for r in rows)
    qm = statistics.median(r["motion"] for r in rows)
    spoken = [(w["s"] - 0.15, w["e"] + 0.15) for w in words]
    quiet = lambda s: rows[s]["loud"] < ql and rows[s]["motion"] <= qm * 1.2 and \
        not any(a < s + 1 and b > s for a, b in spoken)
    out, run_start = [], None
    for s in range(int(start), int(min(end, len(rows)))):
        if quiet(s):
            run_start = s if run_start is None else run_start
        else:
            if run_start is not None and s - run_start >= min_sec:
                out.append([run_start + pad, s - pad])
            run_start = None
    if run_start is not None and int(min(end, len(rows))) - run_start >= min_sec:
        out.append([run_start + pad, min(end, len(rows)) - pad])
    # never cut the first 2 s (hook) or the last 2 s (payoff)
    return [[max(a, start + 2), min(b, end - 2)] for a, b in out if min(b, end - 2) - max(a, start + 2) >= 0.8]


def timeline_text(rows, every=1):
    """Compact table for prompts: CSV of whole numbers (padding and decimals cost tokens on every call, the model
    needs neither)."""
    lines = ["t,loud_dB,motion,cut,words,chat,mood"]
    for r in rows[::every]:
        lines.append(f"{r['t']},{round(r['loud'])},{round(r['motion'])},{'X' if r['cut'] else ''},"
                     f"{r['words']},{r['chat']},{r['mood'] or ''}".rstrip(","))
    return "\n".join(lines)


YUNET = Path(__file__).resolve().parent.parent / "assets" / "models" / "face_detection_yunet_2023mar.onnx"


def _sample_frames(src, n=12, width=960):
    """n evenly spaced frames as BGR arrays (one ffmpeg call per frame, small)."""
    import cv2
    info = probe(src)
    dur = max(1.0, info["duration"])
    out = []
    tmp = Path(src).parent / "_fc.jpg"
    for k in range(n):
        try:
            frame(src, dur * (k + 0.5) / n, tmp, width=width)
        except RuntimeError:
            continue
        img = cv2.imread(str(tmp))
        if img is not None:
            out.append(img)
    tmp.unlink(missing_ok=True)
    return out


def _faces(img, det):
    """Faces as normalised (x, y, w, h, score). YuNet (robust: headsets, side angles, dark/neon rooms),
    Haar cascade as fallback."""
    import cv2
    H, W = img.shape[:2]
    if det is not None:
        det.setInputSize((W, H))
        _, faces = det.detect(img)
        if faces is None:
            return []
        return [(f[0] / W, f[1] / H, f[2] / W, f[3] / H, float(f[14])) for f in faces]
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return [(x / W, y / H, w / W, h / H, 0.7) for x, y, w, h in
            cascade.detectMultiScale(gray, 1.1, 5, minSize=(int(W * 0.02), int(W * 0.02)))]


def _webcam_rect(frames, cx, cy):
    """Find the webcam overlay's own frame: its border stays still while the game moves, so edges that
    are present in most frames outline the overlay. Returns the tightest stable rectangle around (cx, cy)."""
    import cv2
    import numpy as np
    H, W = frames[0].shape[:2]
    acc = np.zeros((H, W), np.float32)
    for f in frames:
        acc += (cv2.Canny(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), 60, 160) > 0)
    stable = ((acc / len(frames)) > 0.6).astype(np.uint8) * 255
    stable = cv2.dilate(stable, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(stable, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        a = (w * h) / (W * H)
        if not (0.015 < a < 0.3):
            continue
        ar = w / h if h else 0
        if not (0.7 < ar < 2.6):
            continue
        if x / W <= cx <= (x + w) / W and y / H <= cy <= (y + h) / H:
            if best is None or w * h < best[2] * best[3]:
                best = (x, y, w, h)
    if best is None:
        return None
    x, y, w, h = best
    return (x / W, y / H, w / W, h / H)


def detect_facecam(src):
    """Find the streamer's webcam. Returns (box, layout_hint):
    - ({x,y,w,h}, "stacked")  webcam overlay found (usually a corner/edge box)
    - ({hint, cx}, "center")  the stream IS the camera (IRL / just chatting)
    - (None, "blur")          no webcam: gameplay-only layout"""
    import cv2
    import numpy as np
    frames = _sample_frames(src)
    if not frames:
        return None, "blur"
    det = None
    if YUNET.exists():
        try:
            det = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), 0.55, 0.3, 50)
        except Exception:
            det = None
    per_frame = [[f for f in _faces(img, det) if f[2] > 0.012] for img in frames]
    # A webcam sits in the SAME place in most frames; faces in cutscenes/gameplay move around.
    best, best_hits = None, 0
    for fs in per_frame:
        for (x, y, w, h, _) in fs:
            cx, cy = x + w / 2, y + h / 2
            same = [f for other in per_frame for f in other
                    if abs(f[0] + f[2] / 2 - cx) < 0.04 and abs(f[1] + f[3] / 2 - cy) < 0.05 and 0.6 < f[2] / w < 1.6]
            hits = sum(1 for other in per_frame if any(
                abs(f[0] + f[2] / 2 - cx) < 0.04 and abs(f[1] + f[3] / 2 - cy) < 0.05 for f in other))
            if hits > best_hits:
                best, best_hits = same, hits
    if best_hits < max(3, int(0.4 * len(per_frame))):
        return None, "blur"
    x, y, w, h = (float(np.median([b[i] for b in best])) for i in range(4))
    cx, cy = x + w / 2, y + h / 2
    # Big stable face = the stream IS the camera (IRL / just chatting): crop around the face.
    if w > 0.11:
        return {"hint": "center", "cx": round(cx, 3)}, "center"
    # Webcam overlays sit near the edges/corners; a small face mid-screen is a game character.
    if not (cx < 0.33 or cx > 0.67 or cy < 0.25 or cy > 0.75):
        return None, "blur"
    rect = _webcam_rect(frames, cx, cy)
    if rect and rect[2] >= w * 1.8 and rect[3] >= h * 1.4:
        fx, fy, cw, ch = rect
        # trim the overlay border a touch so the frame line doesn't show
        pad_x, pad_y = cw * 0.02, ch * 0.02
        fx, fy, cw, ch = fx + pad_x, fy + pad_y, cw - 2 * pad_x, ch - 2 * pad_y
    else:
        # no clear frame: size a 16:9 box from the face (face is ~1/4-1/5 of the cam width)
        cw = min(0.35, max(0.18, w * 4.5))
        ch = cw
        fx = min(max(0.0, cx - cw / 2), 1 - cw)
        fy = min(max(0.0, cy - ch * 0.45), 1 - ch)
    # face centre + size (frame-normalised) so the render can centre the streamer in the top panel
    return {"x": round(fx, 4), "y": round(fy, 4), "w": round(cw, 4), "h": round(ch, 4),
            "fcx": round(cx, 4), "fcy": round(cy, 4), "fw": round(w, 4), "fh": round(h, 4)}, "stacked"


def audio_holes(src, min_len=0.2):
    """Stretches of digital silence (stream audio dropouts, ad-break seams): always cut these out."""
    import re as _re
    r = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", str(src), "-vn", "-af",
                        f"silencedetect=n=-60dB:d={min_len}", "-f", "null", "-"],
                       capture_output=True, timeout=300, creationflags=NO_WINDOW)
    txt = r.stderr.decode("utf8", "ignore")
    starts = [float(x) for x in _re.findall(r"silence_start: ([\d.]+)", txt)]
    ends = [float(x) for x in _re.findall(r"silence_end: ([\d.]+)", txt)]
    return [[a, b] for a, b in zip(starts, ends) if b - a <= 3.0]     # long silences are handled as dead air
