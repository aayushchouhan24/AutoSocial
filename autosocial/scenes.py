"""Generated scenes: video with no footage. Claude writes each scene as a small Remotion component (built from the
kit in motion/src/kit; the user's own uploaded images can be used in them), and motion/gen.mjs renders them.
No image or video generation models: every frame is drawn by code. A scene that fails gets one repair round (Claude sees the
error), then a plain title card, so one bad scene never sinks the video."""
import contextvars
import json
import re
import shutil
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel

from .events import log
from .judge import ask

MOTION_DIR = Path(__file__).resolve().parent.parent / "motion"

# look -> (label, how to draw it)
STYLES = {
    "stickman": ("Stickman explainer", "Classic stick-figure animation: <Stickman> characters acting out the story on a light flat "
                 "background (cream, white or pastel), a <Ground> line, <Bubble> speech bubbles, simple props drawn as SVG "
                 "shapes. Funny, expressive poses; change pose every 1-2 s. Thick black lines, one accent color."),
    "minecraft": ("Minecraft-style voxel", "Blocky voxel world in 3D: <World> with <Terrain>, <Tree>, <Block> builds and <Blocky> "
                  "characters (skin steve/zombie). Bright sky, sweeping camera moves between 2-3 keyframes, build things block "
                  "by block by showing more blocks over time."),
    "roblox": ("Roblox-style blocky", "Roblox-like blocky 3D: <World> with flat colored platforms made of <Block> (type can be any "
               "CSS color), obby/parkour courses, bright saturated colors, <Blocky skin=\"noob\"> characters doing jump/dance."),
    "cartoon": ("Flat cartoon", "Flat vector cartoon: bold shapes drawn with SVG/divs, rounded characters (circles, rounded rects) "
                "with simple faces, bright palette, squash-and-stretch with usePop/spring, playful camera."),
    "kinetic": ("Kinetic typography", "Text-driven motion design: big bold words animating in (<Title>, custom spring text), "
                "shapes and lines sweeping, strong contrast, one or two accent colors, fast rhythm."),
    "infographic": ("Infographic / explainer", "Clean data explainer: <Bars> charts, big numbers counting up, icons drawn with SVG, "
                    "arrows and labels, calm gradient background, clear hierarchy."),
    "product": ("Product launch", "Premium launch film: dark background, glowing gradients, product name revealed with <Title>, "
                "feature callouts sliding in, slow push-in <Camera>, light particles, a confident end line."),
    "cinematic": ("Cinematic", "Movie-trailer look drawn in code: layered silhouettes (SVG skylines, mountains, figures) against "
                  "dramatic gradient skies, volumetric light rays, lens flares, slow parallax camera, <Film> letterbox and "
                  "grain, <Vignette>, weather <Particles>, big serif title cards, hard cuts to black."),
    "anime": ("Anime", "Anime-trailer look drawn in code: radial speed lines, impact frames (black/white flash with a "
              "silhouette), sharp diagonal panels, cel-shaded gradient skies, sakura/sparkle particles, <Flash> and "
              "<Shake> on hits, huge bold captions that slam in."),
    "documentary": ("Documentary", "Clean documentary look: maps and routes drawn in SVG, timelines, dates and numbers that "
                    "count up, quote cards, slow drifting <Camera>, calm lower-third text, <Vignette>, no gimmicks."),
}

KIT_DOC = """KIT API (import from "../../kit"; units: px for 2D, grid blocks for 3D; t = seconds into THIS scene):
- useT(): current time in seconds. prog(t, a, b): eased 0..1 between seconds a and b. usePop(at): spring 0..1 from second at.
  kf(t, [[t0, v0], [t1, v1], ...]): value from keyframes. Easing (re-exported from remotion).
- <Bg from to angle>children</Bg>: gradient background (fills the frame).
- <Camera zoom={[1, 1.08]} x={[0, -40]} y={[0, 0]}>children</Camera>: slow zoom/drift over the whole scene.
- <Shake a b amp/>-wrapper: <Shake a={1.2} b={1.6}>children</Shake>. <Flash at color/>. <Vignette strength/>. <Film bars grain/>.
- <Title text sub at color accent size y font/>: big word-by-word title, last word in the accent color.
- <Caption text start end color accent y per/>: karaoke captions of the narration (spread over start..end).
- <Bubble text x y at width dark/>: speech bubble pointing down at (x, y).
- <Bars data={[{label, value, color}]} at max unit/>: animated bar chart.
- <Still src="img0.jpg" from={{s:1.05,x:0,y:0}} to={{s:1.18,x:-30,y:-10}} fit/>: AI image with a camera move (full frame).
- <Particles kind="rain|snow|sparks|dust|confetti" count color/>.
- <Stickman beats={[{t, x, y, pose, face, mood}]} scale color width head accessory talkFrom talkTo/>: stick figure that
  moves between beats (x,y = feet position in px; it walks/runs while x changes if the pose is walk/run).
  pose: stand walk run wave point jump sit cheer think fall shrug fight. face: 1 right, -1 left.
  mood: happy sad angry shock neutral. accessory: none cap tie cape glasses. scale 1 = about 300 px tall.
  talkFrom/talkTo: seconds its mouth moves.
- <Ground y color width/>: floor line for stickmen.
- 3D: <World cam={[[t, x, y, z], ...]} look={[x, y, z]} sky fog>...3D children...</World> (camera moves between keyframes).
  Inside World only: <Terrain size seed height water snow/>, groundAt(x, z, seed, height) = y to stand on,
  <Block p={[x, y, z]} type="grass|dirt|stone|sand|water|wood|leaves|plank|brick|snow|lava|gold|diamond|obsidian|glass|tnt|coal|iron|#hex" glow/>,
  <Tree p={[x, y, z]} h/>, <Blocky path={[[t, x, z], ...]} y skin="steve|noob|zombie|robot" action="none|wave|jump|mine|dance"
  actionFrom scale hat/> (y = groundAt(...) - 0.5). Raw three.js JSX (<mesh>, <boxGeometry>, <meshStandardMaterial>...) also works.
- <Card title text bg/>: a plain title card.
From "remotion" you may use AbsoluteFill, Sequence, Img, staticFile, interpolate, spring, random, useCurrentFrame, useVideoConfig."""

SCENE_RULES = """You write ONE scene of a video as a Remotion React component in TypeScript (TSX).
Output only the file content. Rules:
- `export default function Scene() { ... }`. No props. Deterministic: no Math.random (use random("seed") from remotion), no Date.
- Imports allowed ONLY from "react", "remotion", "../../kit", "@remotion/three", "@react-three/fiber", "three".
  No network, no fetch, no browser storage, no external URLs, no fonts from the web.
- The frame is {W}x{H} at 30 fps and the scene lasts {SECONDS} s; use the whole frame, keep text inside the middle 90%
  (for vertical video keep text away from the bottom 15% too). Text must be large and readable on a phone.
- Animate everything: something must move at all times; big moments get a pop, flash or shake. No static slides.
- If there is narration, show it with <Caption text=... start={VO_START} end={VO_END} /> unless the style says otherwise,
  and time the action to it.
- Use the kit (documented below) as building blocks; add your own SVG/divs/three.js for anything else.
- Images: only the user's files listed under IMAGES (use them where they fit), via <Still src="..."/> or
  <Img src={staticFile("...")}/>. Never invent image files: draw everything else with SVG, divs or three.js.
"""


class SceneCode(BaseModel):
    code: str


_ALLOWED = {"react", "remotion", "../../kit", "@remotion/three", "@react-three/fiber", "three"}
_BANNED = re.compile(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|eval|Function|require|importScripts|localStorage|"
                     r"sessionStorage|indexedDB|document\.cookie|navigator|window\.open|process)\b|import\s*\(|https?://(?!www\.w3\.org)")


def check(code: str):
    """The scene runs in the renderer's browser: only the kit and render libraries, nothing that reaches out."""
    for m in re.finditer(r"""(?:import|export)\s[^;'"]*?from\s*['"]([^'"]+)['"]|import\s*['"]([^'"]+)['"]""", code):
        mod = m.group(1) or m.group(2)
        if mod not in _ALLOWED:
            raise ValueError(f"import from {mod!r} is not allowed")
    bad = _BANNED.search(code)
    if bad:
        raise ValueError(f"{bad.group(0)!r} is not allowed in a scene")
    if "export default" not in code:
        raise ValueError("the scene must `export default` a component")


def _strip(code: str) -> str:
    m = re.search(r"```(?:tsx|ts|jsx|typescript)?\s*\n(.*?)```", code, re.S)
    return (m.group(1) if m else code).strip() + "\n"


def write_scene(shot, look, ctx, size, cfg, error=None, prev=None):
    """Claude writes the code of one scene. shot: {scene, narration, card, seconds, images, vo: (start, end)}."""
    label, guide = STYLES.get(look, STYLES["kinetic"])
    w, h = size
    vo = shot.get("vo") or (0, 0)
    sys = (SCENE_RULES.replace("{W}", str(w)).replace("{H}", str(h)).replace("{SECONDS}", f"{shot['seconds']:.1f}")
           .replace("{VO_START}", f"{vo[0]:.2f}").replace("{VO_END}", f"{vo[1]:.2f}") + "\n" + KIT_DOC)
    text = (f"VIDEO: {ctx['prompt']}\nGUIDELINES: {ctx.get('guide') or '(none)'}\n\nVISUAL STYLE: {label}. {guide}\n\n"
            f"THIS SCENE ({shot['index'] + 1} of {ctx['count']}, {shot['seconds']:.1f} s):\n{shot['scene']}\n\n"
            f"NARRATION (spoken {vo[0]:.2f}-{vo[1]:.2f} s): {shot.get('narration') or '(none: music only)'}\n"
            f"ON-SCREEN TEXT: {shot.get('card') or '(your call)'}\n"
            f"IMAGES: {', '.join(shot.get('images') or []) or '(none)'}\n"
            f"PREVIOUS SCENE: {ctx.get('prev_scene') or '(this is the first)'}")
    if error:
        text += f"\n\nYOUR PREVIOUS CODE FAILED. Fix it (keep the idea, simplify if needed).\nERROR:\n{error}\n\nCODE:\n{prev}"
    code = _strip(ask(sys, [{"type": "text", "text": text}], SceneCode, cfg).parsed_output.code)
    check(code)
    return code


def _node_render(job_dir: Path, public: Path, size, scenes, work: Path, progress=lambda m: None, stall=480):
    job = work / "gen_job.json"
    job.write_text(json.dumps({"dir": str(job_dir.relative_to(MOTION_DIR)), "public": str(public), "width": size[0],
                               "height": size[1], "fps": 30, "concurrency": 4,
                               "scenes": [{"id": s["id"], "seconds": s["seconds"], "out": str(s["out"])} for s in scenes]}))
    # stream progress; a render that makes no progress for `stall` seconds is stopped (its scenes then count as
    # failed and become title cards), so a hung or hopeless scene can never block the edit forever
    import threading
    p = subprocess.Popen(["node", str(MOTION_DIR / "gen.mjs"), str(job)], cwd=str(MOTION_DIR), stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, bufsize=1)
    err = []
    threading.Thread(target=lambda: err.extend(p.stderr), daemon=True).start()
    seen, last, final = [time.time()], [], None
    watchdog = threading.Thread(target=_watch, args=(p, seen, stall), daemon=True)
    watchdog.start()
    for line in p.stdout:
        seen[0] = time.time()
        if not line.startswith("{"):
            continue
        j = json.loads(line)
        if "progress" in j:
            progress(f"Rendering scene {j['n']}/{j['of']} · {j['frames'] * 100 // max(1, j['total'])}%")
        else:
            final = j
    p.wait()
    if final is None:
        done = [s["id"] for s in scenes if Path(s["out"]).exists()]
        why = "stopped: no progress for a long time (server busy or scene too heavy)" if seen[0] < 0 else               f"scene renderer crashed: {''.join(err)[-600:]}"
        return {"done": done, "failed": [{"id": s["id"], "error": why} for s in scenes if s["id"] not in done]}
    return final


def _watch(p, seen, stall):
    while p.poll() is None:
        time.sleep(10)
        if time.time() - seen[0] > stall:
            seen[0] = -1                     # marks "killed for stalling"
            p.kill()
            return


def render(shots, look, ctx, size, work: Path, cfg, progress=lambda m: None):
    """shots: dicts with scene/narration/card/seconds/images/vo. Returns {index: mp4 path} for every shot."""
    if not (MOTION_DIR / "node_modules").exists():
        raise RuntimeError("the motion renderer (motion/node_modules) isn't installed on this server")
    job_dir = MOTION_DIR / "src" / "gen" / uuid.uuid4().hex[:10]
    job_dir.mkdir(parents=True)
    public = work / "public"
    public.mkdir(exist_ok=True)
    try:
        ctx = {**ctx, "count": len(shots)}

        def write(i, error=None, prev=None):
            s = shots[i]
            c = {**ctx, "prev_scene": shots[i - 1]["scene"] if i else None}
            try:
                return write_scene(s, look, c, size, cfg, error, prev)
            except Exception as e:
                log(f"editor: scene {i + 1} code failed: {str(e)[:200]}", "warn")
                return None

        progress("Writing the scenes")
        with ThreadPoolExecutor(4) as ex:
            # copy_context: thread-pool workers keep the cost attribution of this edit
            codes = [f.result() for f in [ex.submit(contextvars.copy_context().run, write, i) for i in range(len(shots))]]
        fallback = {}
        for i, s in enumerate(shots):
            s["id"], s["out"] = f"S{i}", work / f"scene{i}.mp4"
            if codes[i] is None:
                fallback[i] = True
        for rnd in range(3):        # 0: as written, 1: repaired by Claude, 2: plain title cards
            todo = [i for i in range(len(shots)) if not Path(shots[i]["out"]).exists()]
            if not todo:
                break
            for i in todo:
                if rnd == 2 or fallback.get(i):
                    codes[i] = _card_code(shots[i])
                (job_dir / f"S{i}.tsx").write_text(codes[i], encoding="utf8")
            progress(["Rendering the scenes", "Fixing scenes that failed", "Rendering title cards"][rnd])
            res = _node_render(job_dir, public, size, [shots[i] for i in todo], work, progress)
            errs = {f["id"]: f["error"] for f in res.get("failed", [])}
            if errs:
                log(f"editor: {len(errs)} scene(s) failed (round {rnd + 1}): {next(iter(errs.values()))[:200]}", "warn")
            for k, e in errs.items():
                if e.startswith("stopped:"):              # too slow, not broken: a title card, no repair round
                    fallback[int(k[1:])] = True
            if rnd == 0 and errs:
                bad = [int(k[1:]) for k, e in errs.items() if not e.startswith("stopped:")]
                with ThreadPoolExecutor(4) as ex:
                    fixed = [f.result() for f in [ex.submit(contextvars.copy_context().run, write, i, errs[f"S{i}"], codes[i]) for i in bad]]
                for i, c in zip(bad, fixed):
                    codes[i] = c
                    if c is None:
                        fallback[i] = True
            elif rnd == 1:
                for k in errs:
                    fallback[int(k[1:])] = True
            for f in job_dir.glob("*.tsx"):
                f.unlink()
        missing = [i for i in range(len(shots)) if not Path(shots[i]["out"]).exists()]
        if missing:
            raise RuntimeError(f"{len(missing)} scene(s) could not be rendered")
        return {i: Path(shots[i]["out"]) for i in range(len(shots))}
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


def _card_code(shot):
    title = json.dumps((shot.get("card") or shot.get("narration") or shot["scene"])[:80])
    vo = shot.get("vo") or (0, 0)
    cap = (f'<Caption text={json.dumps(shot["narration"])} start={{{vo[0]:.2f}}} end={{{vo[1]:.2f}}} />'
           if shot.get("narration") else "")
    return (f'import React from "react";\nimport {{ Card, Caption }} from "../../kit";\n'
            f'export default function Scene() {{ return <><Card title={title} />{cap}</>; }}\n')
