"""Vertical 9:16 editor: layout (facecam stack / blur / center), word-by-word captions,
hook + context card, punch-in zooms, SFX, loudness normalisation, NVENC encode."""
import os
import re
from pathlib import Path

from .config import FFMPEG, SFX_DIR
from .events import log
from .media import cuda_in, frame, has_gpu, probe, run

W, H = 1080, 1920
YELLOW, RED, WHITE = "&H0000E5FF&", "&H004D4DFF&", "&H00FFFFFF&"
SFX_GEN = {
    "boom": ["-f", "lavfi", "-i", "aevalsrc='0.9*sin(2*PI*(70-40*t)*t)*exp(-3.5*t)':d=1.2:s=48000"],
    "whoosh": ["-f", "lavfi", "-i", "anoisesrc=d=0.6:c=pink:a=0.5:r=48000",
               "-af", "highpass=f=700,lowpass=f=6000,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3"],
    "riser": ["-f", "lavfi", "-i", "aevalsrc='0.35*sin(2*PI*(200+700*t*t)*t)*(t/1.5)':d=1.5:s=48000"],
    "ding": ["-f", "lavfi", "-i",
             "aevalsrc='0.5*sin(2*PI*1320*t)*exp(-3*t)+0.3*sin(2*PI*1980*t)*exp(-4*t)':d=1.2:s=48000"],
}
_encoder = None


def ensure_sfx():
    for name, args in SFX_GEN.items():
        if not any((SFX_DIR / f"{name}{ext}").exists() for ext in (".mp3", ".wav")):
            try:
                run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *args, str(SFX_DIR / f"{name}.wav")])
            except Exception as e:
                log(f"could not generate sfx {name}: {e}", "warn")


def sfx_path(kind):
    """A sound for this kind: the licensed pack (assets/sfx) plus CC0 variants from Openverse (data/sfx/<kind>/),
    picked at random so the same whoosh doesn't repeat all video. Synthesized .wav only as a last resort."""
    import random
    from .config import DATA
    pool = [p for p in [SFX_DIR / f"{kind}.mp3"] + sorted((DATA / "sfx" / kind).glob("*.mp3")) if p.exists()]
    if pool:
        return random.choice(pool)
    p = SFX_DIR / f"{kind}.wav"
    return p if p.exists() else None


OPENVERSE = {"whoosh": "whoosh", "impact": "cinematic impact", "boom": "boom hit", "riser": "riser",
             "ding": "ding", "scratch": "record scratch", "bass": "bass drop", "buzzer": "wrong buzzer"}


def fetch_openverse_sfx(per_kind=4):
    """Grow the SFX pack with CC0 (public-domain, no attribution) sounds from Openverse. Safe to call often."""
    import httpx
    from .config import DATA
    got = 0
    for kind, q in OPENVERSE.items():
        d = DATA / "sfx" / kind
        d.mkdir(parents=True, exist_ok=True)
        if len(list(d.glob("*.mp3"))) >= per_kind:
            continue
        try:
            r = httpx.get("https://api.openverse.org/v1/audio/", params={"q": q, "license": "cc0", "page_size": 20},
                          timeout=30).json()
            for it in r.get("results", []):
                if len(list(d.glob("*.mp3"))) >= per_kind:
                    break
                if not (300 <= (it.get("duration") or 0) <= 4000) or not str(it.get("url", "")).endswith(".mp3"):
                    continue
                f = d / f"ov_{it['id']}.mp3"
                b = httpx.get(it["url"], timeout=60, follow_redirects=True)
                if b.status_code == 200 and len(b.content) > 4000:
                    f.write_bytes(b.content)
                    got += 1
        except Exception as e:
            log(f"openverse sfx {kind}: {e}", "warn")
    if got:
        log(f"sfx: +{got} CC0 sounds from Openverse")
    return got


def encoder():
    global _encoder
    if _encoder is None:
        out = run([FFMPEG, "-hide_banner", "-encoders"]).decode("utf8", "ignore")
        _encoder = "h264_nvenc" if "h264_nvenc" in out and has_gpu() else "libx264"
    return _encoder


def _enc_args(enc):
    # high-bitrate master: YouTube/Instagram re-encode anyway, so give them as much detail as possible
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "vbr", "-cq", "19", "-b:v", "11M",
                "-maxrate", "16M", "-bufsize", "24M", "-spatial-aq", "1", "-temporal-aq", "1", "-rc-lookahead", "32",
                "-bf", "3", "-profile:v", "high"]
    # X264_PRESET: the worker server (no GPU encoder) uses a faster preset
    return ["-c:v", "libx264", "-preset", os.getenv("X264_PRESET", "medium"), "-crf", "18", "-profile:v", "high"]


FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
SCALE = "flags=lanczos+accurate_rnd"
SHARP = "unsharp=5:5:0.55:5:5:0"          # light sharpening after upscaling Twitch's 720p/1080p crops


# ---------------------------------------------------------------- captions (ASS)
def _t(sec):
    sec = max(0.0, sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(s):
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def _norm(w):
    return re.sub(r"[^\w']", "", w.lower())


def build_ass(words, plan, layout, channel, dur, cfg, cards=()):
    font = cfg.get("caption_font", "Montserrat Black")
    # Text never sits on the streamer's face: in the stacked layout the hook straddles the line between
    # webcam and gameplay, and captions sit in the lower gameplay area.
    cap_y = {"stacked": 1450, "blur": 1480, "center": 1450}.get(layout, 1450)
    hook_pos = {"stacked": "\\an5\\pos(540,640)", "blur": "\\an8\\pos(540,240)"}.get(layout, "\\an8\\pos(540,150)")
    ctx_y = {"stacked": 705, "blur": 400}.get(layout, 300)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        (f"Style: Cap,{font},98,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,8,4,5,60,60,0,1"
         if cfg.get("caption_style", "clean") == "karaoke" else
         f"Style: Cap,Montserrat ExtraBold,70,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,5,2,5,80,80,0,1"),
        f"Style: Hook,{font},80,&H00101010,&H00101010,&H0000E5FF,&H0000E5FF,-1,0,0,0,100,100,0,0,3,20,0,8,60,60,0,1",
        f"Style: Ctx,Montserrat ExtraBold,44,&H00FFFFFF,&H00FFFFFF,&H40000000,&H40000000,-1,0,0,0,100,100,0,0,3,14,0,8,70,70,0,1",
        f"Style: Card,{font},66,&H00101010,&H00101010,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,2,0,3,18,0,5,60,60,0,1",
        f"Style: Credit,Montserrat ExtraBold,34,&H50FFFFFF,&H50FFFFFF,&H90000000,&H00000000,-1,0,0,0,100,100,0,0,1,3,0,2,60,60,70,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    overlays = bool(cfg.get("text_overlays", False))       # off = captions only, no hook/context/credit text
    hook = _esc(plan.get("hook", "")).upper() if overlays else ""
    ctx = _esc(plan.get("context", "")) if overlays else ""
    if hook:
        # pops in (overshoot) then holds; on screen for the first 2.6 s
        lines.append(f"Dialogue: 2,{_t(0)},{_t(min(2.6, dur))},Hook,,0,0,0,,{{{hook_pos}\\fscx70\\fscy70"
                     f"\\t(0,120,\\fscx106\\fscy106)\\t(120,200,\\fscx100\\fscy100)\\fad(0,150)}}{hook}")
    if ctx:
        y = ctx_y if hook else ctx_y - 60
        lines.append(f"Dialogue: 2,{_t(0)},{_t(min(5.5, dur))},Ctx,,0,0,0,,{{\\an8\\pos(540,{y})\\fad(120,200)}}{ctx}")
    credit = f"youtube.com/{channel[3:]}" if channel.startswith("yt-") else f"twitch.tv/{channel}"
    if overlays:
        lines.append(f"Dialogue: 1,{_t(0)},{_t(dur)},Credit,,0,0,0,,{_esc(credit)}")
    # (chapter cards and "EARLIER..." boxes removed: they covered the video and looked cheap)

    clean = cfg.get("caption_style", "clean") != "karaoke"
    emph = set() if clean else {_norm(w) for w in plan.get("emphasis_words", []) if _norm(w)}
    per = max(3, int(cfg.get("caption_words_per_chunk", 3))) if clean else int(cfg.get("caption_words_per_chunk", 3))
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= per or w["s"] - cur[-1]["e"] > 0.5 or sum(len(x["w"]) for x in cur) > 16
                    or re.search(r"[.?!]$", cur[-1]["w"])):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    for ci, ch in enumerate(chunks):
        chunk_end = ch[-1]["e"] + 0.25
        if ci + 1 < len(chunks):
            chunk_end = min(chunk_end, chunks[ci + 1][0]["s"])
        if clean:
            # clean captions: the whole phrase, normal case, no colours or bouncing
            txt = " ".join(f"{{\\fnDeva Black}}{_esc(x['w'])}{{\\fnMontserrat ExtraBold}}" if re.search(r"[ऀ-ॿ]", x["w"])
                           else _esc(x["w"]) for x in ch)
            if chunk_end > ch[0]["s"]:
                lines.append(f"Dialogue: 0,{_t(ch[0]['s'])},{_t(chunk_end)},Cap,,0,0,0,,{{\\an5\\pos(540,{cap_y})}}{txt}")
            continue
        for i, w in enumerate(ch):
            st = w["s"]
            en = ch[i + 1]["s"] if i + 1 < len(ch) else chunk_end
            if en <= st:
                continue
            parts = []
            for j, x in enumerate(ch):
                txt = _esc(x["w"]).upper()
                if re.search(r"[ऀ-ॿ]", txt):      # Hindi word: Devanagari font, then back
                    txt = f"{{\\fnDeva Black}}{txt}{{\\fn{font}}}"
                if j == i:
                    col = RED if _norm(x["w"]) in emph else YELLOW
                    parts.append(f"{{\\c{col}\\fscx112\\fscy112}}{txt}{{\\c{WHITE}\\fscx100\\fscy100}}")
                elif _norm(x["w"]) in emph:
                    parts.append(f"{{\\c{RED}}}{txt}{{\\c{WHITE}}}")
                else:
                    parts.append(txt)
            pop = "\\t(0,90,\\fscx108\\fscy108)\\t(90,160,\\fscx100\\fscy100)" if i == 0 else ""
            lines.append(f"Dialogue: 0,{_t(st)},{_t(en)},Cap,,0,0,0,,{{\\an5\\pos(540,{cap_y}){pop}}}{' '.join(parts)}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- render
def cam_crop(fc, W, H, panel=1080 / 640):
    """Pixel crop (x, y, w, h) for the top facecam panel: the panel's aspect, inside the webcam box,
    with the streamer's face centred (eyes a touch above the middle). Without a known face it is the
    centre of the webcam box, as before."""
    bx, by, bw, bh = fc["x"] * W, fc["y"] * H, fc["w"] * W, fc["h"] * H
    if bw / bh > panel:
        cw, ch = bh * panel, bh
    else:
        cw, ch = bw, bw / panel
    if fc.get("fw"):
        # don't let the face get tiny in a big/wide cam: face about a third of the panel height
        ch_face = fc.get("fh", fc["fw"]) * H * 3.0
        if ch_face < ch:
            ch, cw = max(ch_face, ch * 0.55), max(ch_face, ch * 0.55) * panel
    fx = fc.get("fcx", fc["x"] + fc["w"] / 2) * W
    fy = fc.get("fcy", fc["y"] + fc["h"] / 2) * H
    x = min(max(bx, fx - cw / 2), bx + bw - cw)
    y = min(max(by, fy - ch * 0.45), by + bh - ch)
    ev = lambda n: max(2, int(n) // 2 * 2)
    return ev(x), ev(y), ev(cw), ev(ch)


def pick_layout(layout, facecam):
    has_cam = bool(facecam and "w" in facecam)
    if layout in (None, "", "auto"):
        return "stacked" if has_cam else ("center" if facecam and "cx" in facecam else "blur")
    if layout == "stacked" and not has_cam:
        return "blur"
    return layout


def snap(t, words, side):
    """Move a cut point off any word it would slice: a start moves to just before that word, an end to just
    after it. Keeps every cut in the silence between words."""
    for w in words:
        if w["s"] - 0.05 < t < w["e"] + 0.05:
            return max(0.0, w["s"] - 0.12) if side == "start" else w["e"] + 0.15
    return t


def build_parts(plan, words=None):
    """Edit decision list: the plan's story segments, in play order, with dead-air gaps cut out of each and
    every cut point snapped to a gap between words. Returns [{a, b, role, label}] in raw-clip seconds."""
    segs = plan.get("segments") or [{"start": plan["start"], "end": plan["end"], "role": "payoff", "label": ""}]
    cuts = sorted(tuple(c) for c in plan.get("cuts") or [])
    parts = []
    for s in segs:
        a0, b0 = float(s["start"]), float(s["end"])
        if words:                                    # snap the story cut points first (never mid-word) ...
            a0, b0 = snap(a0, words, "start"), snap(b0, words, "end")
        pieces = [(a0, b0)]
        if True:                                     # ... then remove dead air and audio dropouts                                     # teaser too: audio dropouts must never reach the short
            for ca, cb in cuts:
                nxt = []
                for a, b in pieces:
                    if cb <= a or ca >= b:
                        nxt.append((a, b))
                    else:
                        if ca > a:
                            nxt.append((a, ca))
                        if cb < b:
                            nxt.append((cb, b))
                pieces = nxt
        pieces = [(a, b) for a, b in pieces if b - a >= 0.4]
        for i, (a, b) in enumerate(pieces):
            parts.append({"a": a, "b": b, "role": s.get("role", "payoff"),
                          "label": (s.get("label") or "") if i == 0 else "", "new_seg": i == 0})
    return parts


def render(raw: Path, plan: dict, words: list, channel: str, layout: str, facecam, cfg, out: Path):
    raw, out = Path(raw).resolve(), Path(out).resolve()     # ffmpeg runs with cwd=work
    info = probe(raw)
    layout = pick_layout(layout, facecam)
    work = out.parent
    work.mkdir(parents=True, exist_ok=True)

    parts = build_parts(plan, words)
    offs, t = [], 0.0
    for p in parts:
        offs.append(t)
        t += p["b"] - p["a"]
    dur = t

    def M(t_raw, skip_teaser=True):
        """raw-clip time -> output time (first matching part; the teaser only if nothing else has it)."""
        order = [i for i, p in enumerate(parts) if not (skip_teaser and p["role"] == "teaser")] + \
                [i for i, p in enumerate(parts) if p["role"] == "teaser"]
        for i in order:
            p = parts[i]
            if p["a"] <= t_raw < p["b"]:
                return offs[i] + t_raw - p["a"]
        return None

    # captions: words of every part (a teaser shows its own words again)
    clip_words = []
    for i, p in enumerate(parts):
        for w in words:
            if w["w"] and p["a"] - 0.05 <= w["s"] < p["b"]:
                s0 = offs[i] + w["s"] - p["a"]
                clip_words.append({"w": w["w"], "s": s0, "e": min(offs[i] + w["e"] - p["a"], offs[i] + p["b"] - p["a"])})
    clip_words.sort(key=lambda w: w["s"])
    cards = []                                    # chapter cards + "EARLIER" after a cold-open teaser
    for i, p in enumerate(parts):
        if p["label"] and offs[i] > 0.5:
            cards.append((offs[i], p["label"].upper()))
        if i and parts[i - 1]["role"] == "teaser" and p["role"] != "teaser":
            cards.append((offs[i], "EARLIER..."))
    (work / "captions.ass").write_text(build_ass(clip_words, plan, layout, channel, dur, cfg, cards), encoding="utf8")

    # --- inputs: one seeked input per part, concatenated in story order
    inputs = []
    for p in parts:
        inputs += [*cuda_in(), "-ss", f"{p['a']:.3f}", "-t", f"{p['b'] - p['a']:.3f}", "-i", str(raw)]
    n = len(parts)
    lens = [p["b"] - p["a"] for p in parts]
    v = "".join(f"[{i}:v]setpts=PTS-STARTPTS,trim=duration={lens[i]:.3f}[v{i}];" for i in range(n))
    if info["audio"]:
        v += "".join(f"[{i}:a]asetpts=PTS-STARTPTS,aresample=48000:async=1,apad,atrim=0:{lens[i]:.3f},"
                     f"afade=t=in:d=0.025,afade=t=out:st={max(0.0, lens[i] - 0.04):.3f}:d=0.04[a{i}];"
                     for i in range(n))
        v += "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[src][srca];"
    else:
        v += "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[src];"

    # --- video graph
    fps = int(cfg.get("render_fps") or 0) or (60 if info.get("fps", 30) >= 50 else 30)
    fps = min(fps, int(round(info.get("fps", fps))) or fps)
    if layout == "stacked":
        cx_, cy_, cw_, ch_ = cam_crop(facecam, info["w"], info["h"])
        v += (f"[src]split=2[c][g];"
              f"[c]crop={cw_}:{ch_}:{cx_}:{cy_},"
              f"scale=1080:640:{SCALE},{SHARP},setsar=1[cam];"
              f"[g]crop=ih*1080/1280:ih,scale=1080:1280:{SCALE},{SHARP},setsar=1[game];[cam][game]vstack[base];")
    elif layout == "center":
        # full-screen camera / IRL: 9:16 crop centred on the streamer's face (falls back to frame centre)
        cx = float((facecam or {}).get("cx", 0.5))
        v += (f"[src]crop=ih*9/16:ih:max(0\\,min(iw-ih*9/16\\,iw*{cx:.3f}-ih*9/32)):0,"
              f"scale=1080:1920:{SCALE},{SHARP},setsar=1[base];")
    else:
        v += (f"[src]split=2[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
              f"boxblur=10:2,eq=brightness=-0.15:saturation=1.2,scale=1080:1920[bg];"
              f"[b]scale=1400:-2:{SCALE},crop=1080:ih,{SHARP},setsar=1[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2[base];")
    zooms = sorted(z for z in (M(float(z)) for z in plan.get("zoom_at", [])) if z is not None)         if cfg.get("shorts_zooms", False) else []          # off by default: punch-ins without a reason looked random
    v += f"[base]fps={fps}[f0];"
    if zooms:
        # eased punch-in: ramps in over 0.18 s, holds, eases out over 0.35 s (no hard jump)
        ease = "+".join(f"clip(min((it-{z:.2f})/0.18,({min(dur, z + 1.6):.2f}-it)/0.35),0,1)" for z in zooms)
        v += (f"[f0]zoompan=z='1+0.13*min(1,{ease})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
              f":d=1:s=1080x1920:fps={fps}[v1];")
    else:
        v += "[f0]null[v1];"
    (work / "fonts").mkdir(exist_ok=True)          # copy next to the ASS file: no Windows path escaping
    for f in FONTS_DIR.glob("*.ttf"):
        if not (work / "fonts" / f.name).exists():
            __import__("shutil").copy2(f, work / "fonts" / f.name)
    # thin progress bar along the top edge (retention cue)
    v += (f"color=c=0xFFE500:s=1080x8:r={fps}[pb];[v1][pb]overlay=x='-W+W*t/{max(dur, 0.1):.3f}':y=0:shortest=1[v2];"
          f"[v2]subtitles=captions.ass:fontsdir='fonts',format=yuv420p[vout]")

    # --- audio graph
    if info["audio"]:
        a = "[srca]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a0];"
    else:
        idx = inputs.count("-i")
        inputs += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        a = f"[{idx}:a]anull[a0];"
    mix = ["[a0]"]
    if cfg.get("sfx_enabled", True):
        cues = []
        for cue in plan.get("sfx", [])[:3]:
            t0 = M(float(cue["t"]))
            if t0 is not None:
                cues.append((cue["kind"], t0 - (1.5 if cue["kind"] == "riser" else 0), 0.8))
        # soft whoosh on every cut between story segments
        for i, p in enumerate(parts):
            if i and p["new_seg"] and not any(abs(c[1] - offs[i]) < 0.6 for c in cues):
                cues.append(("whoosh", offs[i] - 0.25, 0.35))
        for kind, t0, vol in cues[:7]:
            sp = sfx_path(kind)
            if not sp or not (0 <= t0 < dur):
                continue
            idx = inputs.count("-i")
            inputs += ["-i", str(sp.resolve())]
            ms = int(t0 * 1000)
            a += f"[{idx}:a]aresample=48000,volume={vol},adelay={ms}|{ms}[s{idx}];"
            mix.append(f"[s{idx}]")
    if len(mix) > 1:
        a += f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first[aout]"
    else:
        a += "[a0]anull[aout]"

    def attempt(enc):
        run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *inputs,
             "-filter_complex", v + ";" + a, "-map", "[vout]", "-map", "[aout]",
             *_enc_args(enc), "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
             "-movflags", "+faststart", "-t", f"{dur:.3f}", str(out.name)], cwd=work, timeout=1800)

    try:
        attempt(encoder())
    except RuntimeError as e:
        if encoder() == "libx264":
            raise
        log(f"NVENC render failed, retrying on CPU: {str(e)[-200:]}", "warn")
        attempt("libx264")

    thumb_t = (zooms[0] + 0.3) if zooms else min(dur * 0.4, dur - 0.5)
    thumb = frame(out, thumb_t, out.with_suffix(".jpg"), width=540)
    return out, thumb, layout
