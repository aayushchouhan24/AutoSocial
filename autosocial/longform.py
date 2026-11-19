"""Long-form (16:9) assembly for the Director: AI voiceover, one part per chapter, concat, thumbnail.

Every part is rendered to the same format (1920x1080, 30 fps, H.264 high, AAC 48 kHz stereo) so the final
video is a plain stream-copy concat. Stream audio is loudness-normalised and ducked under the narration.
"""
import os
import re
from pathlib import Path

from .config import ASSETS, FFMPEG
from .events import log
from .media import probe, run
from .render import encoder, sfx_path

W, H, FPS = 1920, 1080, 30
FONT = ASSETS / "fonts" / "Montserrat-Black.ttf"
FONT_BOLD = ASSETS / "fonts" / "Montserrat-ExtraBold.ttf"
AUD = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
FF = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]


def _venc():
    if encoder() == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr", "-cq", "21", "-b:v", "9M",
                "-maxrate", "14M", "-bufsize", "20M", "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", "60"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", "60"]


def _txt(path: Path, text: str) -> str:
    """drawtext reads the text from a file: no escaping trouble with quotes, colons or %."""
    path.write_text(text, encoding="utf8")
    return str(path).replace("\\", "/").replace(":", "\\:")


def _font(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:")


def _lines(tmp: Path, text, font, size, color, x, y_top, borderw=0, line_gap=1.08):
    """One drawtext per line (a newline inside drawtext renders as a box with text shaping on). x may use
    tw (line width); y_top is where the first line starts. expansion=none: '%' in names stays literal."""
    out = []
    for i, ln in enumerate(str(text).split("\n")):
        f = _txt(tmp.with_name(f"{tmp.name}_l{i}.txt"), ln)
        out.append(f"drawtext=fontfile='{_font(font)}':textfile='{f}':expansion=none:fontsize={size}:fontcolor={color}:"
                   + (f"borderw={borderw}:bordercolor=black:" if borderw else "")
                   + f"x={x}:y=({y_top})+{i}*{int(size * line_gap)}")
    return ",".join(out)


def wrap(text, width=14, lines=2):
    out, cur = [], ""
    for w in str(text).split():
        if cur and len(cur) + 1 + len(w) > width:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    out.append(cur)
    return "\n".join(out[:lines])


# ---------------------------------------------------------------- voice
def speak(text: str, out: Path, voice="Matthew") -> float:
    """AWS Polly voiceover (generative engine, neural fallback). Needs AWS credentials on the server
    (an EC2 IAM role with polly:SynthesizeSpeech). Returns the audio length in seconds."""
    import boto3
    polly = boto3.client("polly", region_name=os.getenv("POLLY_REGION", "us-east-1"))
    last = None
    for engine in ("generative", "neural"):
        try:
            r = polly.synthesize_speech(Engine=engine, OutputFormat="mp3", SampleRate="24000", Text=text[:2900],
                                        VoiceId=voice)
            out.write_bytes(r["AudioStream"].read())
            return probe(out)["duration"]
        except Exception as e:
            last = e
    raise RuntimeError(f"voiceover failed (Polly): {last}")


def voice_ok(voice="Matthew"):
    try:
        import boto3
        boto3.client("polly", region_name=os.getenv("POLLY_REGION", "us-east-1")).describe_voices(LanguageCode="en-US")
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- parts
def part(src: Path, a: float, b: float, out: Path, narr: Path | None = None, narr_len=0.0, narr_at=0.25,
         chapter: str | None = None, credit: str | None = None, whoosh=True, duck=0.16):
    """Render src[a:b] as a 16:9 part. Narration (if any) starts at narr_at with the stream audio ducked
    under it. If the narration is longer than the footage, the last frame holds."""
    info = probe(src)
    a = max(0.0, a)
    b = min(b, info["duration"]) if info["duration"] else b
    dur = max(1.0, b - a)
    total = max(dur, narr_at + narr_len + 0.5) if narr else dur
    hold = total - dur
    tmp = out.with_suffix("")
    cmd = FF + ["-hwaccel", "cuda", "-ss", f"{a:.3f}", "-t", f"{dur:.3f}", "-i", str(src)]
    idx = 1
    if not info["audio"]:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        sa = f"[{idx}:a]"
        idx += 1
    else:
        sa = "[0:a]"
    ni = wi = None
    if narr:
        cmd += ["-i", str(narr)]
        ni, idx = idx, idx + 1
    wpath = sfx_path("whoosh") if whoosh else None
    if wpath:
        cmd += ["-i", str(wpath)]
        wi, idx = idx, idx + 1

    v = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
         f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={FPS},format=yuv420p")
    if hold > 0.05:
        v += f",tpad=stop_mode=clone:stop_duration={hold:.3f}"
    if chapter:
        v += (f",drawtext=fontfile='{_font(FONT)}':textfile='{_txt(tmp.with_name(tmp.name + '_ch.txt'), chapter.replace(chr(10), ' '))}':"
              f"expansion=none:fontsize=58:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=22:x=64:y=64:"
              f"enable='between(t,0.25,4.2)'")
    if credit:
        v += (f",drawtext=fontfile='{_font(FONT_BOLD)}':textfile='{_txt(tmp.with_name(tmp.name + '_cr.txt'), credit.replace(chr(10), ' '))}':"
              f"expansion=none:fontsize=32:fontcolor=white@0.92:box=1:boxcolor=black@0.45:boxborderw=12:x=w-tw-44:y=h-th-40")
    v += f",fade=t=in:st=0:d=0.2,fade=t=out:st={max(0, total - 0.25):.3f}:d=0.25[v]"

    n0, n1 = narr_at, narr_at + narr_len
    dk = (f"if(lt(t,{n0 - 0.3:.3f}),1,if(lt(t,{n0:.3f}),1-(1-{duck})*(t-{n0 - 0.3:.3f})/0.3,"
          f"if(lt(t,{n1:.3f}),{duck},if(lt(t,{n1 + 0.5:.3f}),{duck}+(1-{duck})*(t-{n1:.3f})/0.5,1))))")
    au = [f"{sa}aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-17:TP=-2:LRA=11,"
          + (f"volume='{dk}':eval=frame," if narr else "") + f"apad=whole_dur={total:.3f}[sa]"]
    mix = ["[sa]"]
    if narr:
        d = int(narr_at * 1000)
        au.append(f"[{ni}:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5,adelay={d}|{d}[na]")
        mix.append("[na]")
    if wi is not None:
        au.append(f"[{wi}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.35[wa]")
        mix.append("[wa]")
    au.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first,"
              f"afade=t=in:st=0:d=0.15,afade=t=out:st={max(0, total - 0.3):.3f}:d=0.3,alimiter=limit=0.95[a]")
    fc = v + ";" + ";".join(au)
    run(cmd + ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}", *_venc(), *AUD,
               "-movflags", "+faststart", str(out)], timeout=1800)
    return total


def montage(flashes, out: Path, each=2.2):
    """Quick cold-open flashes [(src, t)] cut together (no narration yet)."""
    parts = []
    for i, (src, t) in enumerate(flashes):
        p = out.with_name(f"{out.stem}_f{i}.mp4")
        part(src, max(0, t - each / 2), t + each / 2, p, whoosh=(i > 0))
        parts.append(p)
    concat(parts, out)
    for p in parts:
        p.unlink(missing_ok=True)
    return out


def still(img: Path, out: Path, narr: Path | None, narr_len: float, text: str):
    """Outro card: blurred thumbnail frame, big text, narration."""
    total = max(4.0, narr_len + 1.2)
    cmd = FF + ["-loop", "1", "-t", f"{total:.3f}", "-i", str(img)]
    cmd += ["-i", str(narr)] if narr else ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    lines = wrap(text, 22, 2)
    n = lines.count("\n") + 1
    txt = _lines(out.with_name(out.stem + "_t"), lines, FONT, 96, "#FFE600", "(w-tw)/2", f"(h-{n}*104)/2", borderw=8)
    v = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2,eq=brightness=-0.12,"
         f"{txt},fps={FPS},format=yuv420p,fade=t=in:st=0:d=0.3,"
         f"fade=t=out:st={total - 0.5:.3f}:d=0.5[v]")
    a = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5,adelay=300|300,"
         f"apad=whole_dur={total:.3f},afade=t=out:st={total - 0.4:.3f}:d=0.4[a]")
    run(cmd + ["-filter_complex", v + ";" + a, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}", *_venc(), *AUD,
               "-movflags", "+faststart", str(out)])
    return total


def concat(parts, out: Path):
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{Path(p).as_posix()}'\n" for p in parts), encoding="utf8")
    run(FF + ["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out)],
        timeout=1800)
    lst.unlink(missing_ok=True)
    return out


# ---------------------------------------------------------------- thumbnail
def thumbnail(src: Path, t: float, text: str, out: Path):
    """1280x720 YouTube thumbnail: punchy frame + 2 lines of big yellow text with a thick outline."""
    lines = wrap(str(text).upper(), 13, 2)
    n = lines.count("\n") + 1
    vf = (f"scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,"
          f"eq=contrast=1.12:saturation=1.45:brightness=0.02,unsharp=5:5:0.9,"
          + _lines(out.with_name(out.stem + "_t"), lines, FONT, 122, "#FFE600", "56", f"h-56-{n}*126", borderw=12))
    run(FF + ["-ss", f"{max(0, t):.2f}", "-i", str(src), "-frames:v", "1", "-vf", vf, "-q:v", "2", str(out)])
    for f in out.parent.glob(out.stem + "_t_l*.txt"):
        f.unlink(missing_ok=True)
    return out


def ts(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def clean_chapter(s):
    return re.sub(r"\s+", " ", str(s)).strip()[:40]
