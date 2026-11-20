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
from .judge import ask, cached

MOTION_DIR = Path(__file__).resolve().parent.parent / "motion"
STYLE_DIR = Path(__file__).resolve().parent / "styles"

# look -> (label, how to draw it)
STYLES = {
    "stickman": ("Stickman explainer", "Classic stick-figure animation: <Stickman> characters acting out the story on a light flat "
                 "background (cream, white or pastel), a <Ground> line, <Bubble> speech bubbles, simple props drawn as SVG "
                 "shapes. Funny, expressive poses; change pose every 1-2 s. Thick black lines, one accent color."),
    "minecraft": ("Minecraft-style voxel", "Minecraft-like 3D made from the voxel kit: textured blocks, <Village>/<House> towns "
                  "with glowing windows, <Blocky> players and villagers (skin villager/farmer/smith, shadow for a mysterious "
                  "figure), <Room> for basements and caves with <Torch>es, <ArmorStand>s, <Stairs>, <Smoke> from chimneys. "
                  "Cinematic: low fov (35-45), slow orbit() or dolly camera moves, time of day for mood (golden/sunset/dusk/night/"
                  "cave, timeKeys to change it), <Grade> warm or cold, <Vignette>, compose every frame like a film shot."),
    "roblox": ("Roblox-style 3D story", "Roblox story-short look: smooth plastic <Avatar>s with drawn faces in a toy <City>, close-up "
               "reaction shots, bright daylight, fire/flying/strength powers, karaoke captions."),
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
- <Caption text start end variant="subtitle|karaoke" color accent y per/>: captions of the narration (spread over start..end).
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
- 3D (voxel, Minecraft/Roblox-like; 1 unit = 1 block, y up, ground top at y = 0, a block at y = 0.5 sits on it):
  <World cam={[[t, x, y, z], ...]} look={[x, y, z]} lookKeys={[[t, x, y, z], ...]} time="day|golden|sunset|dusk|night|cave"
    timeKeys={[[0, "sunset"], [5, "night"]]} fov={40}>...3D children...</World>. orbit(center, radius, height, fromDeg, toDeg, t0, t1)
    returns cam keyframes circling a point. KEEP THE CAMERA OUTSIDE BUILDINGS and at least 6 blocks from what it looks at,
    unless the shot is inside a <Room>. Put <Grade from="warm" to="cold"/>, <Vignette/>, captions AFTER the World (2D overlays).
    NEVER put HTML (div, span, text, Caption, Title) inside <World>: only 3D kit parts and three.js elements go there.
    Keep scenes bright enough to read: in night/cave scenes add <Torch>, lit windows or a <pointLight> near the subject.
  Inside World only:
  <Village houses={8} spacing={8} seed lightsOff={[startSec, everySec]} lit/>: flat grass, gravel road along x at z=0, houses in
    two rows (north row front at z=-4, south row at z=3..8), trees, lamp posts; lightsOff turns windows off one by one.
  <House p={[x, 0.5, z]} w h d wall="plank|cobble|brick" roof="brick|plank|cobble|log" lit lightsOffAt chimney rot/>: one cottage,
    p = front-left corner, door faces +z. <Flat size type/> grass floor; <Path from={[x, z]} to={[x, z]} width/> gravel road.
  <Terrain size seed height water snow/> hills; groundAt(x, z, seed, height) = y to stand on.
  <Block p={[x, y, z]} type="grass|dirt|stone|cobble|plank|log|leaves|glass|brick|sand|gravel|snow|water|lava|obsidian|gold|diamond|
    iron|coal|wool|hay|farmland|crops|window_lit|window_dark|door|#hex"/>, <Tree p h/>, <LampPost p lit/>, <Torch p lit/>,
  <ArmorStand p armor="iron|gold|diamond|leather|none" rot/>, <Room p w d h floor wall ceiling/> (hollow, for basements/caves:
    put the camera INSIDE it), <Stairs p n down type width/>, <Smoke p/> (chimney smoke).
  <Blocky path={[[t, x, z], ...]} y={0.5} skin="steve|noob|zombie|robot|villager|farmer|smith|shadow" action="none|wave|jump|mine|
    dance|hammer|cross" actionFrom face scale hat/>: walks along the path; villagers have robes and big noses; "shadow" is a black
    figure with red eyes. Raw three.js JSX (<mesh>, <boxGeometry>, <meshStandardMaterial>, <pointLight>) also works.
- <Grade from="warm|cold|none" to="warm|cold|none" strength/>: colour grade (over 2D or 3D). <Fade out dur/>: fade to/from black.
- ROBLOX-LIKE 3D (inside World): <Avatar path={[[t, x, z], ...]} y skin shirt pants hair="messy|spiky|long|cap|bald" hairColor
    face="smile|grin|laugh|shock|sad|worried|angry|sleepy" faceAt={[[t, face], ...]} accessory="none|halo|crown|headphones|glasses"
    action="none|wave|jump|cheer|point|laugh|lift|fly|fall|hold|crash" actionFrom look scale/> (about 2.5 units tall; face height
    y about 2.3); <City seed block shop trees/> toy town, roads along x=0 and z=0, yellow shop near (7, -7);
    <Fire p size from light/> 3D flame; <Moon p size/>.
  CAMERA FOR 3D: use shot(kind, {at: [x, z], face, target, size}, seconds) and spread it: <World {...shot("close", {at: [0, 0]}, 4)} time="day">.
    kinds: close (face fills the frame), medium, wide, low (heroic), high (small/lost), over (over the shoulder of `at` onto
    `target`), crowd (a group centred on `at`, size = group width), aerial (above, slow orbit), follow (walker from at to
    target). It always puts the camera in front of the face and never inside buildings. Prefer it to hand-written cam keys. World also takes fogDensity (0-1) or fogKeys={[[t, d], ...]} and fogColor.
- 2D SETS AND FX: <Sky top bottom sun={{x, y, r}} moon={{x, y}} stars clouds>children</Sky> (x, y 0-1 of the frame);
  <Skyline top color seed lit speed/>; <Hills y colors/>; <House2D x y w wall roof lit doorOpen sign/> (x, y = bottom centre px);
  <Shop2D y h color name/>; <Fog2D density keys={[[t, d]]} color/>; <Flame2D x y size from/>; <LightRays x y color/>;
  <SpeedLines x y color count/>; <ImpactFrame at/>; <Glow x y r color/>; <Push from to a b ox oy>children</Push> (zoom a shot).
- CARTOON / ANIME PEOPLE: <Kid beats={[{t, x, y, pose, mood, face}]} scale hair="messy|spiky|ponytail|bob|cap|curly|bald"
    hairColor skin shirt pants shoes eyesClosed={[t0, t1]} talkFrom talkTo prop="none|map|torch|phone"/> (flat cartoon kid,
    same poses as Stickman; scale 1.6 = 600 px tall); <AnimeFace x y size hair eyes skin shirt wind
    expression="calm|determined|smile|shock|sad|tears|angry|closed"/> (dramatic close-up face).
- EXPLAINER PIECES: <CountUp to from at dur x y size prefix suffix label/>; <MapRoute x y w h route={[[x, y] 0-1]} at dur labels/>;
  <Timeline items={[{label, sub, at}]} y x w/>; <LowerThird title sub at/>; <Calendar x y size day month header(text) color(header colour) nextDay flipAt/>;
  <Icon name="fire|bolt|wing|map|home|heart|star|eye|cloud|hand|check|x|muscle|moon|sun|person|clock" x y size color bg at/>;
  <Phone x y h tilt screen>children</Phone>; <Donut pct x y size color at label/>.
- <Card title text bg/>: a plain title card.
From "remotion" you may use AbsoluteFill, Sequence, Img, staticFile, interpolate, interpolateColors, spring, random, useCurrentFrame, useVideoConfig."""

SCENE_RULES = """You write ONE scene of a video as a Remotion React component in TypeScript (TSX).
Output only the file content. Rules:
- `export default function Scene() { ... }`. No props. Deterministic: no Math.random (use random("seed") from remotion), no Date.
- interpolate() input ranges must be strictly increasing; for keyframed values use kf(t, [[t0, v0], [t1, v1], ...]).
  interpolate() takes ONLY numbers (input and output ranges, never strings or undefined): for colours use
  interpolateColors(value, [a, b], ["#hex1", "#hex2"]) from "remotion"; build CSS strings after interpolating numbers.
- Imports allowed ONLY from "react", "remotion", "../../kit", "@remotion/three", "@react-three/fiber", "three".
  No network, no fetch, no browser storage, no external URLs, no fonts from the web.
- The frame is {W}x{H} at 30 fps and the scene lasts as long as the message says; use the whole frame, keep text inside the middle 90%
  (for vertical video keep text away from the bottom 15% too). Text must be large and readable on a phone.
- Animate everything: something must move at all times; big moments get a pop, flash or shake. No static slides.
- NEVER draw captions, subtitles or the narration text: captions are added over the whole finished video afterwards,
  timed to the real voice (the kinetic-typography style is the only exception: its big words ARE the visuals).
  Keep the lower 30% of a 9:16 frame (lower 15% of 16:9) free of important detail: captions go there.
  The narration is spoken at the times the message gives: time the action to it.
- Faces, not backs: characters face the camera (or three-quarter) unless the shot is deliberately from behind.
- Use the kit (documented below) as building blocks; add your own SVG/divs/three.js for anything else.
- Images: only the user's files listed under IMAGES (use them where they fit), via <Still src="..."/> or
  <Img src={staticFile("...")}/>. Never invent image files: draw everything else with SVG, divs or three.js.
"""


class SceneCode(BaseModel):
    code: str


class SceneCheck(BaseModel):
    ok: bool
    problems: str


LOOK_CHECK = """You check one rendered scene of a video, from three frames (start, middle, end), against what it was
supposed to show. Fail it (ok=false) only for real problems a viewer would notice:
- the camera is inside or pressed against a wall/block/object, so most of the frame is one flat surface or colour
- the frame is mostly empty, black or washed out, or the subject is tiny/off-screen
- the main thing the brief asks for is not visible at all
- text is cut off, overlapping or unreadable; something looks visibly broken
Style choices are fine. If it fails, write `problems` as concrete instructions for the code author: what is wrong in
which frame and how to fix it (e.g. "camera at z=3 is inside the house: move it to z=20, y=8, look at the door")."""


def check_look(shot, video: Path, cfg):
    """Claude looks at 3 frames of a rendered scene; returns (ok, problems). Errors count as ok (never block)."""
    from .judge import _img
    from .media import frame, probe
    try:
        dur = probe(video)["duration"]
        frames = [frame(video, dur * k, video.with_name(f"{video.stem}_qa{n}.jpg"), 768) for n, k in enumerate((0.15, 0.55, 0.9))]
        text = (f"SCENE BRIEF: {shot['scene']}\nON-SCREEN TEXT: {shot.get('card') or '(any)'}\n"
                f"NARRATION (captions): {shot.get('narration') or '(none)'}")
        r = ask(LOOK_CHECK, [_img(Path(f)) for f in frames] + [{"type": "text", "text": text}], SceneCheck, cfg).parsed_output
        for f in frames:
            Path(f).unlink(missing_ok=True)
        return r.ok, r.problems
    except Exception as e:
        log(f"editor: scene look-check skipped: {str(e)[:150]}", "warn")
        return True, ""


# Real failures from production renders and the frame check, with the fix. Part of the (cached) system prompt:
# every scene avoids them up front instead of paying for a repair round.
SCENE_PITFALLS = """
MISTAKES THAT BROKE SCENES OR GOT THEM REJECTED IN PRODUCTION (avoid every one):
1. "R3F: Div is not part of the THREE namespace": an HTML element (div, span, p, img, svg), AbsoluteFill, Caption,
   Title, Bubble, Sky, Stickman, Kid or a <Sequence> without layout="none" was put INSIDE <World>. Inside <World> only
   3D kit parts and three.js elements; everything 2D goes after </World> as a sibling inside a fragment.
2. "Minified React error #130 ... undefined": a name imported from "../../kit" that does not exist (an invented
   component like Dragon, Car, Tree3D). Import only names listed in the kit docs; draw anything else yourself.
3. "Non-numeric strings can only be interpolated using Easing.step": interpolate() was given colour strings or
   undefined. interpolate() takes numbers only; for colours use interpolateColors(); build CSS strings after.
4. "inputRange must be strictly monotonically increasing" / "inputRange must contain only numbers": two keyframes
   with the same time, times out of order, or a time computed as NaN/undefined. Use kf(t, [[t0, v0], ...]) with
   increasing times, all of them numbers, and clamp any computed time inside the scene's length.
5. The camera inside a wall, a building, the ground or another character, so the frame is one flat colour. Use
   shot(kind, {at, face, target}) for 3D cameras; keep cameras on streets/open ground, never at a building's
   position, and keep at least 3 units between the camera and any character it is not filming.
6. A character seen from behind or as a tiny figure in a corner when the scene is about them. The subject faces the
   camera (face/yaw toward it) and fills a good part of the frame; for crowds use shot("crowd", {size}).
7. Fog or darkness hiding the subject (washed-out grey or near-black frames). Keep fogDensity <= 0.6 unless the scene
   is literally about fog, put the subject close to the camera, and give night scenes a moon, lamps or windows.
8. Text that the brief asked for (a sign, a label, a calendar date) missing or too faint to read. Draw it big, high
   contrast, inside the middle 90%, and keep it on screen at least 1.5 s; never in the bottom caption zone.
9. A scene that ignores its brief: a different place, the wrong characters, or a key action that never happens.
   Every element named in THIS SCENE must be visible at some point, in that order, timed to the narration.
10. A frozen scene: nothing moves for seconds. Something always moves (camera push or orbit, characters acting,
    particles, a light change); change a character's pose every 0.5-2 s.
11. Syntax that breaks the bundle: a missing closing tag or brace, a JSX comment outside braces, TypeScript generics
    on arrow functions in .tsx (write function components instead), or an import after the code starts.
12. Anything that reaches outside the renderer (fetch, timers, random() from Math instead of remotion's random, Date)
    makes frames differ between renders: use remotion's random(seed) and the current frame only.
"""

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
    for m in re.finditer(r"import\s*\{([^}]*)\}\s*from\s*['\"]\.\./\.\./kit['\"]", code):   # a missing name renders as
        names = [n.split(" as ")[0].strip() for n in m.group(1).split(",") if n.strip()]   # undefined: React error #130
        missing = [n for n in names if n not in kit_names()]
        if missing:
            raise ValueError(f"not in the kit: {', '.join(missing)}. Use only kit parts from the docs (or draw it yourself)")
    for blk in re.findall(r"<World\b.*?</World>", code, re.S):     # HTML inside the 3D canvas crashes the render (R3F)
        m = _HTML_IN_3D.search(blk)
        if m:
            raise ValueError(f"<{m.group(1)}> is inside <World>: only 3D kit parts and three.js elements may go inside "
                             "<World>; put HTML, text, Caption, Title and 2D kit parts after </World> as siblings")


_HTML_IN_3D = re.compile(r"<(div|span|p|h[1-6]|img|svg|AbsoluteFill|Caption|Title|Bubble|Sky|Stickman|Kid|Sequence(?![^>]*layout=\"none\"))\b")


_KIT: set = set()


def kit_names() -> set:
    """Every name the kit exports (read once from motion/src/kit)."""
    if not _KIT:
        for f in (MOTION_DIR / "src" / "kit").glob("*.tsx"):
            t = f.read_text(encoding="utf8")
            _KIT.update(re.findall(r"^export\s+(?:const|function|class|type|interface)\s+(\w+)", t, re.M))
            for grp in re.findall(r"^export\s*\{([^}]*)\}", t, re.M):
                _KIT.update(n.split(" as ")[-1].strip() for n in grp.split(",") if n.strip())
    return _KIT


def is_3d(code: str) -> bool:
    """Scenes drawn with three.js need a GPU to render fast; flat 2D scenes render fine on any CPU."""
    return bool(re.search(r"<World\b|<ThreeCanvas\b|@react-three/fiber|from\s*[\"']three[\"']", code or ""))


def _strip(code: str) -> str:
    m = re.search(r"```(?:tsx|ts|jsx|typescript)?\s*\n(.*?)```", code, re.S)
    return (m.group(1) if m else code).strip() + "\n"


def scene_system(look, size):
    """The scene writer's system prompt: the same for every scene of an edit (rules + kit + pitfalls + style,
    4.1k+ tokens, over Opus 4.5's 4096-token caching minimum), so later scenes, repairs and redos read it from the
    cache at a tenth of the price. Per-scene facts go in the message."""
    label, guide = STYLES.get(look, STYLES["kinetic"])
    skill = STYLE_DIR / f"{look}.md"
    if skill.exists():                       # the style's full skill: look, camera, text, recipes, don'ts
        guide = skill.read_text(encoding="utf8")
    return cached(SCENE_RULES.replace("{W}", str(size[0])).replace("{H}", str(size[1])) + "\n" + KIT_DOC +
                  "\n" + SCENE_PITFALLS + f"\nVISUAL STYLE: {label}\n{guide}")


def warm_cache(look, size, cfg):
    """One tiny call that writes the scene prompt to the cache, so scenes written in parallel all read it
    (parallel first calls would each pay to write it)."""
    from .judge import AI_PROVIDER, AWS_REGION, CLAUDE_MODEL
    try:
        import anthropic
        if AI_PROVIDER == "bedrock" and ":" in CLAUDE_MODEL:
            c = anthropic.AnthropicBedrock(aws_region=AWS_REGION)
            r = c.messages.create(model=CLAUDE_MODEL, max_tokens=1, system=scene_system(look, size),
                                  extra_body={"anthropic_version": "bedrock-2023-05-31"},
                                  messages=[{"role": "user", "content": "ready"}])
            from . import costs
            costs.claude(r.usage, SceneCode)
    except Exception as e:
        log(f"editor: scene cache warm-up failed (scenes still render): {str(e)[:160]}", "warn")


def write_scene(shot, look, ctx, size, cfg, error=None, prev=None):
    """Claude writes the code of one scene. shot: {scene, narration, card, seconds, images, vo: (start, end)}."""
    vo = shot.get("vo") or (0, 0)
    sys = scene_system(look, size)
    text = (f"VIDEO: {ctx['prompt']}\nGUIDELINES: {ctx.get('guide') or '(none)'}\n\n"
            f"THIS SCENE ({shot['index'] + 1} of {ctx['count']}, {shot['seconds']:.1f} s):\n{shot['scene']}\n\n"
            f"NARRATION (spoken {vo[0]:.2f}-{vo[1]:.2f} s): {shot.get('narration') or '(none: music only)'}\n"
            f"ON-SCREEN TEXT: {shot.get('card') or '(your call)'}\n"
            f"IMAGES: {', '.join(shot.get('images') or []) or '(none)'}\n"
            f"PREVIOUS SCENE: {ctx.get('prev_scene') or '(this is the first)'}")
    if error:
        text += f"\n\nYOUR PREVIOUS CODE FAILED. Fix it (keep the idea, simplify if needed).\nERROR:\n{error}\n\nCODE:\n{prev}"
    code = _strip(ask(sys, [{"type": "text", "text": text}], SceneCode, cfg).parsed_output.code)
    try:
        check(code)
    except ValueError as e:                   # one quick rewrite before the scene is given up as a title card
        fix = f"\n\nYOUR CODE BREAKS A RULE. Fix it (keep the idea).\nERROR:\n{e}\n\nCODE:\n{code}"
        code = _strip(ask(sys, [{"type": "text", "text": text + fix}], SceneCode, cfg).parsed_output.code)
        check(code)
    return code


def _render_batch(job_dir: Path, public: Path, size, batch, codes, work: Path, progress):
    """Render scenes split by what they need: 3D scenes on this server's GPU, flat 2D scenes on the worker server
    (when one is alive) at the same time. Without a worker (or a GPU here) it is one render, as before."""
    from . import media, offload
    here = lambda b: _node_render(job_dir, public, size, b, work, progress)
    if offload.REMOTION_OFF or not media.has_gpu():
        away = list(batch)
    elif offload.worker():
        away = [s for s in batch if not is_3d(codes[int(s["id"][1:])])]
    else:
        away = []
    local = [s for s in batch if s not in away]
    if not away:
        return here(local)

    def remote():
        inputs = [job_dir / f"{s['id']}.tsx" for s in away] + [public]
        return offload.run("scenes", (job_dir, public, size, away, work), {}, inputs, [s["out"] for s in away],
                           lambda: here(away), progress=progress)
    if not local:
        return remote()
    with ThreadPoolExecutor(1) as ex:
        fut = ex.submit(contextvars.copy_context().run, remote)
        a = here(local)
        b = fut.result()
    return {"done": a.get("done", []) + b.get("done", []), "failed": a.get("failed", []) + b.get("failed", [])}


def _node_render(job_dir: Path, public: Path, size, scenes, work: Path, progress=lambda m: None, stall=480):
    job = work / f"gen_job_{uuid.uuid4().hex[:6]}.json"     # own file: two renders of one edit can run at once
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
    seen, final = [time.time()], None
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
    job.unlink(missing_ok=True)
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
        warm_cache(look, size, cfg)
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
                    codes[i] = _card_code(shots[i], look)
                (job_dir / f"S{i}.tsx").write_text(codes[i], encoding="utf8")
            progress(["Rendering the scenes", "Fixing scenes that failed", "Rendering simple versions of failed scenes"][rnd])
            res = _render_batch(job_dir, public, size, [shots[i] for i in todo], {i: codes[i] for i in todo}, work, progress)
            errs = {f["id"]: f["error"] for f in res.get("failed", [])}
            if errs:
                log(f"editor: {len(errs)} scene(s) failed (round {rnd + 1}): {next(iter(errs.values()))[:200]}", "warn")
            for k, e in errs.items():
                if e.startswith("stopped:"):              # too slow, not broken: a title card, no repair round
                    fallback[int(k[1:])] = True
            if rnd in (0, 1):                              # look at what rendered; redo (or replace) scenes that look wrong
                done = [int(k[1:]) for k in res.get("done", [])]
                progress("Checking how the scenes look")
                with ThreadPoolExecutor(4) as ex:
                    looks = [f.result() for f in [ex.submit(contextvars.copy_context().run, check_look, shots[i], Path(shots[i]["out"]), cfg)
                                                  for i in done]]
                for i, (ok, problems) in zip(done, looks):
                    if not ok:
                        log(f"editor: scene {i + 1} looks wrong{', redoing' if rnd == 0 else ' after the redo, keeping it'}: {problems[:160]}")
                        if rnd == 1:                       # a redo is still better than a generic stand-in: keep it
                            continue
                        Path(shots[i]["out"]).unlink(missing_ok=True)
                        errs[f"S{i}"] = "IT RENDERED BUT LOOKS WRONG (from its frames): " + problems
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


def _card_code(shot, look="kinetic"):
    """A safe stand-in for a scene that couldn't be made, in the video's own style (tested kit parts only)."""
    vo = shot.get("vo") or (0, 0)
    film = look in ("minecraft", "roblox", "cinematic", "documentary", "anime")
    cap = (f'<Caption variant="{"subtitle" if film else "karaoke"}" text={json.dumps(shot["narration"])} start={{{vo[0]:.2f}}} '
           f'end={{{vo[1]:.2f}}} />' if shot.get("narration") else "")
    secs = float(shot.get("seconds") or 5)
    if look == "roblox":
        return ('import React from "react";\nimport { World, City, Avatar, Caption, Vignette, orbit } from "../../kit";\n'
                f'export default function Scene() {{ return <><World cam={{orbit([0, 2, 0], 9, 1.5, -20, 20, 0, {secs:.2f})}} '
                'look={[0, 2.2, 0]} fov={40}><City seed="town" /><Avatar path={[[0, -1.2, 0]]} face="smile" />'
                '<Avatar path={[[0, 1.2, -0.5]]} shirt="#c43b4a" hair="long" hairColor="#7a3b2a" face="grin" /></World>'
                f'<Vignette strength={{0.35}} />{cap}</>; }}\n')
    if look == "minecraft":
        return ('import React from "react";\nimport { World, Village, Grade, Vignette, Caption, orbit } from "../../kit";\n'
                f'export default function Scene() {{ return <><World cam={{orbit([0, 0, -3], 30, 14, -25, 15, 0, {secs:.2f})}} '
                'look={[0, 2, -3]} time="dusk" fov={40}><Village houses={8} seed="fallback" /></World>'
                f'<Grade from="cold" /><Vignette />{cap}</>; }}\n')
    if look == "stickman":
        return ('import React from "react";\nimport { AbsoluteFill } from "remotion";\nimport { Stickman, Ground, Camera, Caption } from "../../kit";\n'
                'export default function Scene() { return <AbsoluteFill style={{ background: "#fdf6e3" }}><Camera zoom={[1, 1.06]}><Ground y={1500} />'
                '<Stickman beats={[{ t: 0, x: 380, y: 1500, pose: "walk" }, { t: 2, x: 540, y: 1500, pose: "stand", mood: "happy" }]} scale={2} accessory="cap" />'
                f'</Camera>{cap}</AbsoluteFill>; }}\n')
    if look == "cartoon":
        return ('import React from "react";\nimport { Sky, Hills, House2D, Kid, Caption } from "../../kit";\n'
                'export default function Scene() { return <Sky top="#7cc2ff" bottom="#e2f3ff" clouds={3}><Hills y={0.62} />'
                '<House2D x={260} y={1300} w={340} /><House2D x={830} y={1310} w={360} wall="#cfe6c9" roof="#3b6ec4" />'
                '<Kid beats={[{ t: 0, x: 380, y: 1700, pose: "walk" }, { t: 2, x: 540, y: 1700, pose: "stand", mood: "happy" }]} />'
                f'{cap}</Sky>; }}\n')
    if look == "anime":
        return ('import React from "react";\nimport { AbsoluteFill } from "remotion";\nimport { AnimeFace, Push, Caption } from "../../kit";\n'
                'export default function Scene() { return <AbsoluteFill style={{ background: "linear-gradient(160deg,#ff9a3c,#c2185b 60%,#311b92)" }}>'
                f'<Push><AnimeFace x={{540}} y={{900}} size={{950}} expression="calm" /></Push>{cap}</AbsoluteFill>; }}\n')
    if look == "cinematic":
        return ('import React from "react";\nimport { Sky, Skyline, LightRays, Fog2D, Film, Vignette, Push, Caption } from "../../kit";\n'
                'export default function Scene() { return <><Push from={1} to={1.06}><Sky top="#1d2b53" bottom="#ff8e5c" sun={{ x: 0.5, y: 0.62, r: 0.12, color: "#ffb07a" }}>'
                f'<LightRays x={{0.5}} y={{0.62}} /><Skyline top={{0.55}} color="#151b2e" /><Fog2D density={{0.25}} /></Sky></Push><Film /><Vignette />{cap}</>; }}\n')
    title = json.dumps((shot.get("card") or ("" if film or shot.get("narration") else shot.get("scene")) or "")[:80])
    return (f'import React from "react";\nimport {{ Card, Caption }} from "../../kit";\n'
            f'export default function Scene() {{ return <>{"<Card title={" + title + "} />" if title != chr(34) * 2 else "<Card title=" + chr(34) + chr(34) + " />"}{cap}</>; }}\n')
