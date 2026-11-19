"""Long-form (16:9) assembly for the Director: AI voiceover, one part per chapter, concat, thumbnail.

Every part is rendered to the same format (1920x1080, 30 fps, H.264 high, AAC 48 kHz stereo) so the final
video is a plain stream-copy concat. Stream audio is loudness-normalised and ducked under the narration.
"""
import os
import re
from pathlib import Path

from .config import ASSETS, FFMPEG
from .events import log
from .media import cuda_in, probe, run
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
            from . import costs
            costs.polly(len(text[:2900]), engine)
            return probe(out)["duration"]
        except Exception as e:
            last = e
    raise RuntimeError(f"voiceover failed (Polly): {last}")


TTS_PYTHON = {"qwen": os.getenv("QWEN_TTS_PYTHON", "/home/ubuntu/autosocial/qwentts/bin/python")}
TTS_DEFAULT_PY = os.getenv("TTS_PYTHON", "/home/ubuntu/autosocial/tts/bin/python")
VOICES_DIR = ASSETS.parent / "data" / "voices"


TTS_PYTHON["qwen-clone"] = TTS_PYTHON["qwen"]


def voice_profile(cfg, account_name=None):
    """Each YouTube channel can have its own narrator: Settings > Director > Channel voices, lines like
    "Virtual Replay | qwen-clone | F_qwen_friend.wav | 1.0 | -1.5" = channel | engine | voice file in
    data/voices (its .txt = what is said in it) | speed | pitch in semitones. Others use the default engine."""
    for row in cfg.get("dir_voices") or []:
        parts = [x.strip() for x in str(row).split("|")]
        if len(parts) >= 2 and account_name and parts[0].lower() == account_name.lower():
            ref = parts[2] if len(parts) > 2 and parts[2] else ""
            refp = (VOICES_DIR / ref) if ref and not Path(ref).is_absolute() else Path(ref) if ref else None
            return {"engine": parts[1], "ref": str(refp) if refp else "",
                    "ref_text": refp.with_suffix(".txt").read_text(encoding="utf8").strip()
                    if refp and refp.with_suffix(".txt").exists() else "",
                    "tempo": float(parts[3]) if len(parts) > 3 and parts[3] else 1.0,
                    "pitch": float(parts[4]) if len(parts) > 4 and parts[4] else 0.0,
                    "emotion": float(parts[5]) if len(parts) > 5 and parts[5] else float(cfg.get("dir_voice_emotion", 0.7)),
                    "cfg": float(parts[6]) if len(parts) > 6 and parts[6] else 0.35}
    eng = str(cfg.get("dir_voice_engine") or "chatterbox-turbo")
    return {"engine": eng, "ref": str(cfg.get("dir_voice_ref") or ""), "ref_text": "",
            "tempo": float(cfg.get("dir_voice_tempo", 0.75)), "pitch": 0.0,
            "emotion": float(cfg.get("dir_voice_emotion", 0.7)), "cfg": 0.35}


def speak_many(lines, cfg, account_name=None):
    """Voice every (text, out_path) of a video in one go with the open-source TTS on the GPU (model loaded once),
    then apply the voice's speed / pitch (rubberband: natural sound, formants kept). Engines: qwen-clone (the
    exact voice of a sample, same on every line), chatterbox-turbo, chatterbox, qwen (voice described in
    words), polly (AWS fallback). Returns durations in seconds."""
    import json as _json
    import subprocess as _sp
    vp = voice_profile(cfg, account_name)
    eng = vp["engine"]
    if eng == "polly":
        return [speak(t, Path(p).with_suffix(".mp3"), cfg.get("dir_voice") or "Matthew") for t, p in lines]
    if eng == "chatterbox" and not (vp["ref"] and Path(vp["ref"]).is_file()):
        vp["ref"] = ""                                   # chatterbox's own voice
    job = {"engine": eng, "ref": vp["ref"], "ref_text": vp["ref_text"], "instruct": cfg.get("dir_voice_instruct") or "",
           "exaggeration": vp["emotion"], "cfg_weight": vp["cfg"],
           "lines": [{"text": t, "out": str(p)} for t, p in lines]}
    r = _sp.run([TTS_PYTHON.get(eng, TTS_DEFAULT_PY), str(Path(__file__).with_name("tts_worker.py"))],
                input=_json.dumps(job), capture_output=True, text=True, timeout=3600)
    out = [l for l in r.stdout.splitlines() if l.startswith("{")]
    if r.returncode != 0 or not out:
        raise RuntimeError(f"voiceover failed ({eng}): {(r.stderr or r.stdout)[-500:]}")
    durs = _json.loads(out[-1])["durations"]
    if abs(vp["tempo"] - 1) > 0.01 or abs(vp["pitch"]) > 0.01:
        af = f"rubberband=tempo={vp['tempo']}:pitch={2 ** (vp['pitch'] / 12):.5f}:formant=preserved"
        for i, (_, p) in enumerate(lines):
            tmp = Path(p).with_name(Path(p).stem + "_fx.wav")
            run(FF + ["-i", str(p), "-af", af, str(tmp)])
            tmp.replace(p)
            durs[i] = probe(p)["duration"]
    return durs


def voice_ok(voice="Matthew"):
    try:
        import boto3
        boto3.client("polly", region_name=os.getenv("POLLY_REGION", "us-east-1")).describe_voices(LanguageCode="en-US")
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- captions (16:9)
def captions_ass(words, a, b, out: Path, max_words=3):
    """Word-by-word captions for the streamer's speech in [a, b] (seconds in the source), as an .ass file
    timed from 0. 1-3 words on screen, the word being said in yellow."""
    ws = [w for w in words if w.get("w") and a - 0.05 <= w["s"] < b - 0.1]
    if not ws:
        return None

    def t(x):
        x = max(0.0, x)
        return f"{int(x // 3600)}:{int(x % 3600 // 60):02d}:{x % 60:05.2f}"

    def clean(s):
        return s.replace("{", "(").replace("}", ")").replace("\\", "").upper()

    chunks, cur = [], []
    for w in ws:
        if cur and (len(cur) >= max_words or w["s"] - cur[-1]["e"] > 0.45 or w["s"] - cur[0]["s"] > 1.6):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    chunks = [c for c in chunks if len(c) > 1 or len(c[0]["w"].strip(".,!?")) > 3]
    ev = []
    for ci, ch in enumerate(chunks):
        end = min(ch[-1]["e"] + 0.25, chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else ch[-1]["e"] + 0.4)
        for i, w in enumerate(ch):
            ws_ = w["s"]
            we = ch[i + 1]["s"] if i + 1 < len(ch) else end
            txt = " ".join(("{\\c&H00E6FF&}" + clean(x["w"]) + "{\\c&HFFFFFF&}") if j == i else clean(x["w"])
                           for j, x in enumerate(ch))
            ev.append(f"Dialogue: 0,{t(ws_ - a)},{t(we - a)},Cap,,0,0,0,,{txt}")
    out.write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Montserrat Black,78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,7,3,2,120,120,120,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ev) + "\n", encoding="utf8")
    return out


# ---------------------------------------------------------------- parts
def part(src: Path, a: float, b: float, out: Path, narr: Path | None = None, narr_len=0.0, narr_at=0.25,
         chapter: str | None = None, credit: str | None = None, whoosh=True, duck=0.16, fx=None):
    """Render src[a:b] as a 16:9 part. Narration (if any) starts at narr_at with the stream audio ducked
    under it. If the narration is longer than the footage, the last frame holds.

    fx (all times in seconds from the start of this part):
      ass:    captions .ass file
      zooms:  [(start, end, cx, cy, scale)] instant punch-ins centred on (cx, cy) in 0-1 frame coordinates
      popups: [(start, end, text)] big meme text
      sfx:    [(t, kind, volume)] boom / ding / whoosh / riser
      music:  (path, offset_in_track, volume) background bed for the whole part
    """
    fx = fx or {}
    info = probe(src)
    a = max(0.0, a)
    b = min(b, info["duration"]) if info["duration"] else b
    dur = max(1.0, b - a)
    # dead-air cuts (seconds from the part start): keep the rest, shift every effect time accordingly
    cuts = sorted((max(0.0, c0), min(dur, c1)) for c0, c1 in (fx.get("cuts") or []) if c1 - c0 >= 0.5 and c0 < dur)
    keep, p0 = [], 0.0
    for c0, c1 in cuts:
        if c0 - p0 > 0.3:
            keep.append((p0, c0))
        p0 = max(p0, c1)
    if cuts and dur - p0 > 0.3:
        keep.append((p0, dur))
    if not keep:
        cuts = []

    def rm(t):
        return t - sum(max(0.0, min(c1, t) - c0) for c0, c1 in cuts)
    if cuts:
        fx = dict(fx)
        fx["zooms"] = [(rm(z0), rm(z1), *rest) for z0, z1, *rest in fx.get("zooms") or []]
        fx["popups"] = [(rm(p0_), rm(p1_), txt) for p0_, p1_, txt in fx.get("popups") or []]
        fx["sfx"] = [(rm(t_), k, vol) for t_, k, vol in fx.get("sfx") or []]
        fx["pip"] = [(rm(p0_), rm(p1_)) for p0_, p1_ in fx.get("pip") or []]
    dur_eff = sum(k1 - k0 for k0, k1 in keep) if keep else dur
    sel = "+".join(f"between(t,{k0:.3f},{k1:.3f})" for k0, k1 in keep)
    total = max(dur_eff, narr_at + narr_len + 0.5) if narr else dur_eff
    hold = total - dur_eff
    tmp = out.with_suffix("")
    cmd = FF + [*cuda_in(), "-ss", f"{a:.3f}", "-t", f"{dur:.3f}", "-i", str(src)]
    idx = 1
    if not info["audio"]:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        sa = f"[{idx}:a]"
        idx += 1
    else:
        sa = "[0:a]"
    ni = None
    if narr:
        cmd += ["-i", str(narr)]
        ni, idx = idx, idx + 1
    sfx_in = []
    hits = list(fx.get("sfx") or [])
    if whoosh:
        hits.insert(0, (0.0, "whoosh", 0.35))
    for t_, kind, vol in hits:
        p = sfx_path(kind)
        if p and 0 <= t_ < total:
            cmd += ["-i", str(p)]
            sfx_in.append((idx, t_, vol))
            idx += 1
    oi = None
    if fx.get("overlay") and Path(fx["overlay"][0]).exists():     # Remotion motion graphic (alpha)
        cmd += ["-i", str(fx["overlay"][0])]
        oi, idx = idx, idx + 1
    sti = None
    if fx.get("sting") and fx["sting"][0]:
        cmd += ["-ss", f"{fx['sting'][1]:.2f}", "-i", str(fx["sting"][0])]
        sti, idx = idx, idx + 1
    mi = None
    if fx.get("music") and fx["music"][0]:
        mp, moff, mvol = fx["music"]
        cmd += ["-ss", f"{moff:.2f}", "-i", str(mp)]
        mi, idx = idx, idx + 1

    v = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
         f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={FPS},format=yuv420p")
    if sel:
        v += f",select='{sel}',setpts=N/{FPS}/TB"
    if fx.get("grade", True):                   # light grade: a bit more contrast + colour, crisper detail
        v += ",eq=contrast=1.06:saturation=1.13:gamma=0.98,unsharp=5:5:0.45"
    if fx.get("crop"):                          # trim the edges where chat boxes / alerts usually sit
        c = float(fx["crop"])
        v += f",crop=iw/{c}:ih/{c},scale={W}:{H}:flags=lanczos"
    if hold > 0.05:
        v += f",tpad=stop_mode=clone:stop_duration={hold:.3f}"
    ov = fx.get("overlays") or {}

    def px(bx):
        x, y = int(max(0, bx["x"]) * W) // 2 * 2, int(max(0, bx["y"]) * H) // 2 * 2
        w_ = int(min(bx["w"], 1 - max(0, bx["x"])) * W) // 2 * 2
        h_ = int(min(bx["h"], 1 - max(0, bx["y"])) * H) // 2 * 2
        return x, y, max(16, w_), max(16, h_)
    blur = [bx for bx in ov.get("blur") or [] if bx.get("w", 0) > 0.02 and bx.get("h", 0) > 0.02][:6]
    face = ov.get("face")
    pips = [(p0_, p1_) for p0_, p1_ in fx.get("pip") or [] if p1_ > p0_ and p0_ < total] if face else []
    if blur or pips:
        n = len(blur) + (1 if pips else 0)
        v += f",split={n + 1}[m0]" + "".join(f"[s{i}]" for i in range(n)) + ";"
        last = "[m0]"
        for i, bx in enumerate(blur):           # stream overlays (chat, alerts, goals) blurred, game untouched
            x, y, w_, h_ = px(bx)
            v += f"[s{i}]crop={w_}:{h_}:{x}:{y},gblur=sigma=16[bl{i}];{last}[bl{i}]overlay={x}:{y}[mb{i}];"
            last = f"[mb{i}]"
        if pips:                                # facecam pops out bigger on the reaction
            x, y, w_, h_ = px(face)
            pw = min(W * 0.40, w_ * 2.1)
            pw = int(min(pw, H * 0.55 * w_ / max(1, h_))) // 2 * 2       # never taller than 55% of the frame
            ph = int(pw * h_ / max(1, w_)) // 2 * 2
            cxr, cyr = face["x"] + face["w"] / 2, face["y"] + face["h"] / 2
            ox = 30 if cxr < 0.5 else W - pw - 42
            oy = 30 if cyr < 0.5 else H - ph - 42
            en = "+".join(f"between(t,{p0_:.3f},{p1_:.3f})" for p0_, p1_ in pips)
            v += (f"[s{len(blur)}]crop={w_}:{h_}:{x}:{y},scale={pw}:{ph}:flags=lanczos,"
                  f"pad={pw + 12}:{ph + 12}:6:6:white[pip];{last}[pip]overlay={ox}:{oy}:enable='{en}'[mp];")
            last = "[mp]"
        v += f"{last}null"
    zooms = [z for z in (fx.get("zooms") or []) if z[1] > z[0] and z[0] < total][:4]
    if zooms:
        v += f",split={len(zooms) + 1}[zb]" + "".join(f"[z{i}]" for i in range(len(zooms))) + ";"
        last = "[zb]"
        for i, (z0, z1, cx, cy, sc) in enumerate(zooms):
            sc = min(2.2, max(1.1, float(sc)))
            cw, chh = int(W / sc) // 2 * 2, int(H / sc) // 2 * 2
            x = int(min(W - cw, max(0, cx * W - cw / 2)))
            y = int(min(H - chh, max(0, cy * H - chh / 2)))
            v += f"[z{i}]crop={cw}:{chh}:{x}:{y},scale={W}:{H}:flags=lanczos[zz{i}];"
            v += f"{last}[zz{i}]overlay=0:0:enable='between(t,{z0:.3f},{z1:.3f})'[zo{i}];"
            last = f"[zo{i}]"
        v += f"{last}null"
    if fx.get("ass"):
        v += f",ass='{_font(Path(fx['ass']))}':fontsdir='{_font(ASSETS / 'fonts')}'"
    if oi is not None:                          # motion graphic replaces the drawtext lower-third
        st0 = float(fx["overlay"][1])
        v += (f"[pre_ov];[{oi}:v]format=yuva420p,setpts=PTS-STARTPTS+{st0:.3f}/TB[ov];"
              f"[pre_ov][ov]overlay=0:0:eof_action=pass")
        chapter = None
    if chapter:                                 # animated lower-third, top-left: slides in, holds, fades
        slide = "if(lt(t,0.12),-1600,if(lt(t,0.42),42-(1-(t-0.12)/0.3)*(1-(t-0.12)/0.3)*700,42))"
        fade = "if(lt(t,3.2),1,max(0,1-(t-3.2)/0.35))"
        who = (fx.get("who") or "").upper()
        if who:
            v += (f",drawtext=fontfile='{_font(FONT)}':textfile='{_txt(tmp.with_name(tmp.name + '_who.txt'), who)}':"
                  f"expansion=none:fontsize=28:fontcolor=black:box=1:boxcolor=#FFE600:boxborderw=10:"
                  f"x='{slide}':y=40:alpha='{fade}':enable='between(t,0.1,3.6)'")
        v += (f",drawtext=fontfile='{_font(FONT_BOLD)}':textfile='{_txt(tmp.with_name(tmp.name + '_card.txt'), chapter.replace(chr(10), ' '))}':"
              f"expansion=none:fontsize=42:fontcolor=white:box=1:boxcolor=black@0.72:boxborderw=16:"
              f"x='{slide}':y={92 if who else 42}:alpha='{fade}':enable='between(t,0.1,3.6)'")
    for i, (p0, p1, text) in enumerate(fx.get("popups") or []):
        if p0 >= total:
            continue
        v += "," + _lines(tmp.with_name(f"{tmp.name}_pop{i}"), wrap(str(text).upper(), 28, 2), FONT, 62, "#FFE600",
                          "(w-tw)/2", "h*0.62", borderw=6).replace(
            "x=(w-tw)/2:", f"enable='between(t,{p0:.3f},{p1:.3f})':x=(w-tw)/2:")
    if credit:
        v += (f",drawtext=fontfile='{_font(FONT_BOLD)}':textfile='{_txt(tmp.with_name(tmp.name + '_cr.txt'), credit.replace(chr(10), ' '))}':"
              f"expansion=none:fontsize=32:fontcolor=white@0.92:box=1:boxcolor=black@0.45:boxborderw=12:x=w-tw-44:y=h-th-40")
    v += ("[v]" if fx.get("nofade") else f",fade=t=in:st=0:d=0.2,fade=t=out:st={max(0, total - 0.25):.3f}:d=0.25[v]")

    n0, n1 = narr_at, narr_at + narr_len
    dk = (f"if(lt(t,{n0 - 0.3:.3f}),1,if(lt(t,{n0:.3f}),1-(1-{duck})*(t-{n0 - 0.3:.3f})/0.3,"
          f"if(lt(t,{n1:.3f}),{duck},if(lt(t,{n1 + 0.5:.3f}),{duck}+(1-{duck})*(t-{n1:.3f})/0.5,1))))")
    au = [f"{sa}aresample=48000," + (f"aselect='{sel}',asetpts=N/SR/TB," if sel else "")
          + "aformat=channel_layouts=stereo,loudnorm=I=-17:TP=-2:LRA=11," + ("volume=0," if fx.get("mute") else "")
          + (f"volume='{dk}':eval=frame," if narr else "") + f"apad=whole_dur={total:.3f}[sa]"]
    mix = ["[sa]"]
    if narr:
        d = int(narr_at * 1000)
        au.append(f"[{ni}:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5,adelay={d}|{d}[na]")
        mix.append("[na]")
    for k, (si, t_, vol) in enumerate(sfx_in):
        d = int(t_ * 1000)
        au.append(f"[{si}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol},adelay={d}|{d}[sx{k}]")
        mix.append(f"[sx{k}]")
    if mi is not None:
        mvol = fx["music"][2]
        # under narration the music dips further, so the words stay clear
        mdk = f"{mvol}*(1-0.55*between(t,{n0:.3f},{n1:.3f}))" if narr else f"{mvol}"
        au.append(f"[{mi}:a]atrim=0:{total:.3f},aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-20,"
                  f"volume='{mdk}':eval=frame,afade=t=in:st=0:d=0.6,afade=t=out:st={max(0, total - 0.8):.3f}:d=0.8[mu]")
        mix.append("[mu]")
    if sti is not None:                         # a short music sting under the title card
        au.append(f"[{sti}:a]atrim=0:2.8,aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-18,volume=0.45,"
                  f"afade=t=in:st=0:d=0.1,afade=t=out:st=1.8:d=1.0,apad=whole_dur={total:.3f}[st]")
        mix.append("[st]")
    au.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first,"
              f"afade=t=in:st=0:d=0.15,afade=t=out:st={max(0, total - 0.3):.3f}:d=0.3,alimiter=limit=0.95[a]")
    fc = v + ";" + ";".join(au)
    run(cmd + ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}", *_venc(), *AUD,
               "-movflags", "+faststart", str(out)], timeout=1800)
    for f in out.parent.glob(f"{tmp.name}_*.txt"):
        f.unlink(missing_ok=True)
    return total


def montage(flashes, out: Path, each=2.2, music=None):
    """Quick cold-open flashes [(src, t)] cut together (no narration yet), boom on every cut."""
    parts = []
    for i, (src, t) in enumerate(flashes):
        p = out.with_name(f"{out.stem}_f{i}.mp4")
        part(src, max(0, t - each / 2), t + each / 2, p, whoosh=(i > 0),
             fx={"zooms": [(each * 0.55, each, 0.5, 0.5, 1.25)], "sfx": [(0.02, "boom", 0.5)] if i else []})
        parts.append(p)
    concat(parts, out)
    for p in parts:
        p.unlink(missing_ok=True)
    return out


def still(img: Path, out: Path, narr: Path | None, narr_len: float, text: str, overlay: Path | None = None):
    """Outro card: blurred thumbnail frame, big text, narration."""
    total = max(6.0 if overlay else 4.0, narr_len + 1.2)
    cmd = FF + ["-loop", "1", "-t", f"{total:.3f}", "-i", str(img)]
    cmd += ["-i", str(narr)] if narr else ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    if overlay and Path(overlay).exists():
        cmd += ["-i", str(overlay)]
        text = ""                               # the end card carries the text
    v = f"[0:v]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},boxblur=6:2,scale={W}:{H},eq=brightness=-0.12"
    if text:
        lines = wrap(text, 22, 2)
        n = lines.count("\n") + 1
        v += "," + _lines(out.with_name(out.stem + "_t"), lines, FONT, 96, "#FFE600", "(w-tw)/2", f"(h-{n}*104)/2", borderw=8)
    if overlay and Path(overlay).exists():          # Remotion end card (subscribe + watch-next frame)
        v += "[bs];[2:v]format=yuva420p[ec];[bs][ec]overlay=0:0:eof_action=pass"
    v += f",fps={FPS},format=yuv420p,fade=t=in:st=0:d=0.3,fade=t=out:st={total - 0.5:.3f}:d=0.5[v]"
    a = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-1.5,adelay=300|300,"
         f"apad=whole_dur={total:.3f},afade=t=out:st={total - 0.4:.3f}:d=0.4[a]")
    run(cmd + ["-filter_complex", v + ";" + a, "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}", *_venc(), *AUD,
               "-movflags", "+faststart", str(out)])
    return total


def preview(src: Path, out: Path):
    """1080p copy at ~6 Mbps for the panel player (the master is ~9-14 Mbps)."""
    head = FF + ["-i", str(src)]
    tail = ["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    try:
        run(head + ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "23", "-b:v", "6M", "-maxrate", "8M",
                    "-bufsize", "12M"] + tail,
            timeout=1800)
    except Exception:
        run(head + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26"] + tail, timeout=3600)
    return out


MOTION_DIR = ASSETS.parent / "motion"


def motion_batch(items, work: Path, concurrency=4):
    """Remotion overlays for one video (flat 2D, no GPU needed): on the worker server when one is alive, else here,
    so the main server keeps its CPU for recording, detection and the Editor."""
    from . import offload
    return offload.run("motion", (items, work, concurrency), {}, offload.files_in(items), [o for _, _, o in items],
                       lambda: _motion_batch_here(items, work, concurrency))


def part_any(*args):
    """part() on the worker server while it has a free slot, else here: parts rendered in parallel spread over both."""
    from . import offload
    return offload.run("part", args, {}, offload.files_in(args), [args[3]], lambda: part(*args), spill=True)


def _motion_batch_here(items, work: Path, concurrency=4):
    """Render Remotion overlays (transparent ProRes 4444) for one video in one go: items = [(id, props, out)].
    Returns the set of outputs that rendered. Missing Node/Remotion = empty set (drawtext fallback)."""
    import json as _json
    import subprocess as _sp
    if not (MOTION_DIR / "node_modules").exists() or not items:
        return set()
    job = work / "motion_job.json"
    job.write_text(_json.dumps({"concurrency": concurrency,
                                "items": [{"id": i, "props": p, "out": str(o)} for i, p, o in items]}), encoding="utf8")
    try:
        r = _sp.run(["node", str(MOTION_DIR / "render.mjs"), str(job)], cwd=str(MOTION_DIR), capture_output=True,
                    text=True, timeout=3600)
        out = [l for l in r.stdout.splitlines() if l.startswith("{")]
        res = _json.loads(out[-1]) if out else {"done": [], "failed": [{"error": (r.stderr or "")[-300:]}]}
        if res.get("failed"):
            log(f"motion: {len(res['failed'])} overlays failed: {str(res['failed'][0])[:200]}", "warn")
        return set(res.get("done") or [])
    except Exception as e:
        log(f"motion: render failed: {e}", "warn")
        return set()
    finally:
        job.unlink(missing_ok=True)


TRANSITIONS = ["smoothleft", "fadeblack", "zoomin", "slideleft", "fade", "smoothright", "circleopen"]


def concat_xfade(parts, out: Path, td=0.35):
    """Join the parts with real transitions (xfade video + acrossfade audio). Returns each part's start time in
    the final video (they overlap by td)."""
    durs = [probe(p)["duration"] for p in parts]
    if len(parts) < 2:
        concat(parts, out)
        return [0.0]
    cmd = FF[:]
    for p in parts:
        cmd += ["-i", str(p)]
    fc, vlast, alast, off, starts = [], "[0:v]", "[0:a]", 0.0, [0.0]
    for i in range(1, len(parts)):
        off += durs[i - 1] - td
        starts.append(off)
        kind = "fadeblack" if i == len(parts) - 1 else TRANSITIONS[(i - 1) % len(TRANSITIONS)]
        fc.append(f"{vlast}[{i}:v]xfade=transition={kind}:duration={td}:offset={off:.3f}[v{i}]")
        fc.append(f"{alast}[{i}:a]acrossfade=d={td}:c1=tri:c2=tri[a{i}]")
        vlast, alast = f"[v{i}]", f"[a{i}]"
    run(cmd + ["-filter_complex", ";".join(fc), "-map", vlast, "-map", alast, *_venc(), *AUD,
               "-movflags", "+faststart", str(out)], timeout=3600)
    return starts


def concat(parts, out: Path):
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{Path(p).as_posix()}'\n" for p in parts), encoding="utf8")
    run(FF + ["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out)],
        timeout=1800)
    lst.unlink(missing_ok=True)
    return out


# ---------------------------------------------------------------- thumbnail
def thumbnail(src: Path, t: float, text: str, out: Path, face=None):
    """1280x720 YouTube thumbnail: graded frame with a vignette, the streamer's face cut out big on the right
    (white outline) when there's a facecam, and two lines of huge text on the left (white + yellow)."""
    words = str(text).upper().split()
    half = max(1, (len(words) + 1) // 2)
    l1, l2 = " ".join(words[:half]), " ".join(words[half:])
    fs = 118 if max(len(l1), len(l2)) <= 10 else 96
    tmp = out.with_name(out.stem + "_t")
    base = ("scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,"
            "eq=contrast=1.14:saturation=1.45:brightness=0.02,unsharp=5:5:0.9,vignette=PI/4.5")
    txt = (f"drawtext=fontfile='{_font(FONT)}':textfile='{_txt(tmp.with_name(tmp.name + '_1.txt'), l1)}':expansion=none:"
           f"fontsize={fs}:fontcolor=white:borderw=12:bordercolor=black:shadowx=6:shadowy=6:shadowcolor=black@0.6:"
           f"x=50:y=h-{2 * fs + 90}")
    if l2:
        txt += (f",drawtext=fontfile='{_font(FONT)}':textfile='{_txt(tmp.with_name(tmp.name + '_2.txt'), l2)}':expansion=none:"
                f"fontsize={fs}:fontcolor=#FFE600:borderw=12:bordercolor=black:shadowx=6:shadowy=6:shadowcolor=black@0.6:"
                f"x=50:y=h-{fs + 70}")
    if face and face.get("fcx") is not None and face.get("fw"):
        # tight portrait crop around the detected face (head + shoulders), not the whole webcam box
        fw_, fh_ = min(0.5, face["fw"] * 3.0), min(0.9, face["fh"] * 2.8)
        face = {"x": min(1 - fw_, max(0.0, face["fcx"] - fw_ / 2)), "y": min(1 - fh_, max(0.0, face["fcy"] - fh_ * 0.42)),
                "w": fw_, "h": fh_}
    if face and face.get("w", 0) > 0.03:
        # face crop from the source frame, scaled to 75% of the height, white outline, right side
        fw_, fh_ = face["w"], face["h"]
        th = 540
        tw = int(th * (fw_ * 16) / (fh_ * 9)) // 2 * 2
        fc = (f"[0:v]split=2[a][b];[a]{base}[bg];"
              f"[b]crop=iw*{fw_:.4f}:ih*{fh_:.4f}:iw*{face['x']:.4f}:ih*{face['y']:.4f},scale={tw}:{th},"
              f"eq=contrast=1.1:saturation=1.3,pad={tw + 16}:{th + 16}:8:8:white[f];"
              f"[bg][f]overlay=W-w-40:H-h-40,{txt}")
        run(FF + ["-ss", f"{max(0, t):.2f}", "-i", str(src), "-frames:v", "1", "-filter_complex", fc, "-q:v", "2", str(out)])
    else:
        run(FF + ["-ss", f"{max(0, t):.2f}", "-i", str(src), "-frames:v", "1", "-vf", base + "," + txt, "-q:v", "2", str(out)])
    for f in out.parent.glob(out.stem + "_t_*.txt"):
        f.unlink(missing_ok=True)
    return out


def ts(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def clean_chapter(s):
    return re.sub(r"\s+", " ", str(s)).strip()[:40]
