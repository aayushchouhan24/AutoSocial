"""The last pass over an Editor video: captions timed to the words actually spoken (Whisper on the finished
audio) and one continuous music bed that ducks under the voice. Captions are never drawn inside scenes, so they
are always in sync, never doubled and never garbled."""
import re
import shutil
from pathlib import Path

from . import longform
from .config import FFMPEG
from .media import probe, run

FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
YELLOW, WHITE = "&H0000D7FF&", "&H00FFFFFF&"
# looks whose captions are quiet film subtitles; kinetic shows the words as the visuals (no captions)
SUBTITLE_LOOKS = {"cinematic", "documentary", "minecraft"}
NO_CAPTION_LOOKS = {"kinetic"}


def _t(s):
    s = max(0.0, s)
    return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}"


def _esc(w):
    return w.replace("\\", "").replace("{", "(").replace("}", ")")


def chunks(words, max_words=3, max_chars=24, gap=0.45):
    """Group words into caption lines: break on sentence ends, long pauses, or size."""
    out, cur = [], []
    for i, w in enumerate(words):
        if not w.get("w"):
            continue
        if cur and (len(cur) >= max_words or sum(len(x["w"]) + 1 for x in cur) + len(w["w"]) > max_chars or w["s"] - cur[-1]["e"] > gap):
            out.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?…]$", w["w"]):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def captions_ass(words, W, H, look, out: Path):
    """An .ass file of the captions for a W x H video in the look's caption style. None when there is nothing to show."""
    if look in NO_CAPTION_LOOKS or not words:
        return None
    vertical = H > W
    sub = look in SUBTITLE_LOOKS
    if sub:
        size, margin = round(H * (0.03 if vertical else 0.045)), round(H * (0.2 if vertical else 0.07))
        style = f"Style: Cap,Montserrat ExtraBold,{size},{WHITE},{WHITE},&H00000000&,&H90000000&,0,0,0,0,100,100,0,0,1,{max(2, size // 16)},2,2,80,80,{margin},1"
        groups = chunks(words, max_words=8, max_chars=44, gap=0.6)
    else:
        size, margin = round(H * (0.052 if vertical else 0.075)), round(H * (0.27 if vertical else 0.1))
        style = f"Style: Cap,Montserrat Black,{size},{WHITE},{WHITE},&H00000000&,&H80000000&,-1,0,0,0,100,100,0,0,1,{max(4, size // 11)},3,2,60,60,{margin},1"
        groups = chunks(words)
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
             "[V4+ Styles]", "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
             "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             style, "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for gi, g in enumerate(groups):
        nxt = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else g[-1]["e"] + 0.5
        end = min(g[-1]["e"] + 0.35, nxt)
        if sub:
            text = " ".join(_esc(w["w"]) for w in g)
            lines.append(f"Dialogue: 0,{_t(g[0]['s'])},{_t(end)},Cap,,0,0,0,,{{\\fad(120,120)}}{text}")
            continue
        for k, w in enumerate(g):                     # karaoke: the word being said in yellow, a small pop on it
            s = w["s"] if k else g[0]["s"]
            e = g[k + 1]["s"] if k + 1 < len(g) else end
            parts = [(f"{{\\c{YELLOW}\\fscx108\\fscy108}}{_esc(x['w']).upper()}{{\\c{WHITE}\\fscx100\\fscy100}}" if j == k else _esc(x["w"]).upper())
                     for j, x in enumerate(g)]
            lines.append(f"Dialogue: 0,{_t(s)},{_t(max(e, s + 0.05))},Cap,,0,0,0,,{' '.join(parts)}")
    out.write_text("\n".join(lines) + "\n", encoding="utf8")
    return out


def finish(src: Path, out: Path, words, look, track=None, music_vol=0.3):
    """src (video with voice) -> out: captions burned in, music under the voice (ducks while someone speaks)."""
    info = probe(src)
    W, H, dur = info.get("width") or 1920, info.get("height") or 1080, info["duration"]
    work = out.parent / "finish"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (work / "fonts").mkdir()
    for f in FONTS_DIR.glob("*.ttf"):
        shutil.copy2(f, work / "fonts" / f.name)
    ass = captions_ass(words, W, H, look, work / "captions.ass")
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(Path(src).resolve())]
    if track:
        cmd += ["-stream_loop", "-1", "-i", str(Path(track["path"]).resolve())]
        a = (f"[0:a]aresample=48000,asplit=2[vo][key];[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={music_vol},"
             f"afade=t=in:d=1.5,afade=t=out:st={max(0.0, dur - 2.5):.2f}:d=2.5[mu];"
             f"[mu][key]sidechaincompress=threshold=0.025:ratio=9:attack=15:release=400:makeup=1[duck];"
             f"[vo][duck]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        a = "[0:a]anull[a]"
    v = "[0:v]subtitles=captions.ass:fontsdir=fonts[v]" if ass else "[0:v]null[v]"
    cmd += ["-filter_complex", f"{v};{a}", "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}", *longform._venc(), *longform.AUD,
            "-movflags", "+faststart", str(Path(out).resolve())]
    run(cmd, cwd=work, timeout=3600)
    shutil.rmtree(work, ignore_errors=True)
    return out
