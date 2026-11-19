"""Editor: your own footage + references + guidelines + assets -> an AI-planned, fully rendered edit.

A project holds uploaded files (footage, reference videos, images, music, fonts), reference links, written
guidelines and a prompt ("60 s hype edit", "10 min story", "vertical short"...). The worker:
  1. ingest  - footage: transcript + frames + loudness -> AI notes (what happens, best moments with times);
               images become short animated shots; reference videos/links -> AI style notes.
  2. plan    - an AI editor turns prompt + guidelines + style notes + footage notes into a shot list with cards,
               facecam-free zooms, pop-ups, sound effects, music and transitions.
  3. render  - the Director's engine: graded shots, motion graphics (Remotion), transitions, SFX, music, end
               card, then 16:9 / 9:16 / 1:1 and a quick AI quality check.
  4. revise  - your feedback ("faster", "drop the second clip") re-plans from the previous cut and re-renders.
"""
import asyncio
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel

from . import costs, db, longform, scenes, storage
from . import finish as finish_mod
from .config import DATA, FFMPEG, PYTHON, yt_cookie_args
from .events import log, on_loop, publish, spawn
from .judge import _img, ask
from .media import frame, probe, run

EDIT_DIR = DATA / "editor"
EDIT_DIR.mkdir(parents=True, exist_ok=True)

VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
FONT = {".ttf", ".otf"}

FIELDS = dict(name=None, files=[], links=[], guide="", prompt="", aspect="16:9", length=60, status="draft", stage=None,
              progress=0, error=None, notes={}, style=None, plan=None, render_path=None, preview_path=None,
              thumb_path=None, qa=None, history=[], feedback=None, look="auto", voiceover=True, in_s3=False, music_credit=None, created_at=None,
              updated_at=None)
db.FIELDS["eprojects"] = FIELDS


def pdir(pid):
    d = EDIT_DIR / str(pid)
    (d / "files").mkdir(parents=True, exist_ok=True)
    return d


def kind_of(name):
    ext = Path(name).suffix.lower()
    return "footage" if ext in VIDEO else "image" if ext in IMAGE else "music" if ext in AUDIO else \
        "font" if ext in FONT else "other"


def _upd(pid, **kw):
    db.update("eprojects", {"id": pid}, updated_at=time.time(), **kw)
    publish("editor", {"id": pid})


def _stage(pid, stage, progress):
    _upd(pid, stage=stage, progress=int(progress))


# ---------------------------------------------------------------- AI models
class Moment(BaseModel):
    start: float
    end: float
    what: str
    score: int


class FootageNotes(BaseModel):
    summary: str
    has_facecam: bool
    moments: List[Moment]


NOTES = """You are an assistant editor logging footage for an edit. From the frames (timestamps given), the
transcript and the loudest seconds, write: summary (what this file is, 1-3 sentences), has_facecam, and the
usable moments [start, end] in seconds with what happens and a 0-100 score for how strong it is. Cover the whole
file; prefer complete beats (setup + payoff)."""


class StyleNotes(BaseModel):
    pacing: str
    cuts_and_transitions: str
    text_and_graphics: str
    sound_and_music: str
    structure: str
    must_copy: List[str]


STYLE = """You study reference edits so another editor can copy their style. From frames sampled through each
reference (timestamps given), its transcript and its cut rate, describe concretely: pacing (shot lengths,
energy), cuts and transitions, on-screen text and graphics (size, placement, style), sound design and music,
structure (how it opens, builds, ends), and a short must_copy list of the signature moves."""


class EPopup(BaseModel):
    t: float
    text: str


class EHit(BaseModel):
    t: float
    kind: Literal["boom", "impact", "ding", "whoosh", "riser", "scratch", "bass", "buzzer"]


class EShot(BaseModel):
    file: str
    scene: str
    narration: str
    images: List[str]
    in_t: float
    out_t: float
    card: str
    zoom_at: List[float]
    popups: List[EPopup]
    sfx: List[EHit]
    keep_audio: bool


class EPlan(BaseModel):
    look: str
    title: str
    summary: str
    music: str
    music_mood: Literal["emotional", "inspiring", "mysterious", "epic", "hype", "chill", "none"]
    intro_title: bool
    end_card: bool
    end_line: str
    shots: List[EShot]
    notes_for_user: str


PLANNER = """You are a top video editor. Make the edit the user asked for, from THEIR footage only, following their
guidelines and the style of their references (style notes). Output a shot list in viewing order:
- file: exact file name from the footage list (images can be used as short shots too).
- in_t/out_t: seconds inside that file (images: 0 to the seconds you want on screen, 2-5 s). Respect the
  requested total length (sum of shots, roughly; transitions overlap 0.35 s each).
- card: on-screen text for that shot (lower-third style, max 8 words) or "" for none. Use text like the
  references do; don't caption everything.
- zoom_at: seconds (inside the shot's file) for quick punch-in zooms on key beats, usually 0-1 per shot.
- popups: big meme/emphasis text at a second (inside the file), only if the style calls for it.
- sfx: sound hits at seconds inside the file: boom/impact (payoff), whoosh (fast move), riser (before a reveal),
  scratch (awkward), bass (punchline), buzzer (fail), ding (clever). Less is more.
- keep_audio: keep the shot's own sound (speech, game audio) or mute it under music.
- music: an uploaded music file name, "auto" for a royalty-free track picked by mood, or "" for none.
- intro_title: animated title at the start; end_card: animated end card with end_line.
- notes_for_user: 1-3 sentences on the choices you made (and anything you couldn't do).
Make it feel hand-edited: strong opening in the first 3 seconds, rhythm that matches the references, no filler.

GENERATED SCENES (no footage needed): a shot with file "" is a scene made from scratch, drawn as animation (no
image generation: the user's uploaded images can appear in scenes). For it:
- scene: a full visual description: setting, characters, what each does second by second, camera, mood, on-screen
  text. Another artist draws it from this alone, so be concrete and visual. Keep each scene to one clear idea.
- narration: the voiceover line spoken over it ("" for none). About 2.5 words per second of the scene.
- images: names of the user's uploaded images to show in this scene, or [].
- in_t 0, out_t = seconds on screen (2-12). card: big on-screen words if any.
For footage shots leave scene, narration "" and images [].
With no footage every shot is a scene: open with a hook scene, build the story, end on a payoff. Use scenes with
footage too when the edit needs something the footage can't show (intro, explanation, map, chart, recap).
look: the visual style of the scenes, one of: LOOKS. Use the user's choice when given; otherwise pick what fits.
Variety: every shot must look different from the one before (different framing, place or subject); never repeat a
shot. No shot longer than ~6 s without narration. Follow the user's script beat by beat, in order, and keep its words.
music_mood: emotional (heartfelt, sad-to-hopeful stories), inspiring (uplifting, victory), mysterious (secrets, tension,
fog), epic (big action, trailers), hype (fast fun, memes), chill (calm explainers), none."""


class EditIssue(BaseModel):
    shot: int                  # shot number (1-based); 0 = the whole video
    severity: Literal["minor", "major"]
    problem: str
    fix: str


class EditReview(BaseModel):
    score: int                 # 0-100: would the user be happy to post this?
    follows_script: bool
    missing_from_script: str   # beats/lines of the script that the video doesn't show or say ("" if none)
    issues: List[EditIssue]
    summary: str


REVIEW = """You are the final reviewer of an edit, before the user sees it. You get the user's request/script and
guidelines, the shot list (what each shot was meant to show and say), what is actually said in the video (from its
audio), and two frames from every shot at its real place in the video. Be strict and concrete, like a senior editor.
Check:
- SCRIPT: does the video tell the user's script in order, with every beat present? Name missing or wrong beats.
- VISUALS per shot: does the frame actually show what the shot was meant to show? Too dark, washed out, camera inside
  or against a wall/object, the subject's back instead of their face, characters cut off, empty frames, broken or
  overlapping text, two shots that look the same, style that doesn't match the requested look.
- CAPTIONS: readable, not covering faces, not doubled.
- PACING/STORY: does it hook in the first seconds, does the emotional arc land, is anything confusing or dragging?
Severity "major" = the user would reject the video for it. Write each fix as an instruction for the editor that
remakes that shot (what to show, where the camera goes, what to change). Score 0-100 (75+ = good to post)."""


# ---------------------------------------------------------------- the worker
class Editor:
    def __init__(self, mgr, director):
        self.mgr, self.director = mgr, director
        self._wake = asyncio.Event()

    def poke(self):
        on_loop(self._wake.set)     # routes call this from worker threads

    async def run(self):
        db.update("eprojects", {"status": {"$in": ["ingesting", "planning", "rendering"]}}, status="queued")
        from . import music as music_mod
        spawn(asyncio.to_thread(music_mod.ensure_cinematic))      # story/emotional score, once
        while True:
            p = db.find_one("eprojects", {"status": "queued"}, sort=[("updated_at", 1)])
            if p:
                try:
                    with costs.ref("edit", p["id"]):
                        await self.process(p["id"])
                except Exception as e:
                    _upd(p["id"], status="failed", error=str(e)[-600:])
                    log(f"editor: project #{p['id']} failed: {e}", "error")
                continue
            try:
                await asyncio.to_thread(offload_idle)
            except Exception as e:
                log(f"editor: S3 offload failed: {str(e)[:200]}", "warn")
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), 20)
            except asyncio.TimeoutError:
                pass

    async def _transcribe(self, path):
        from .transcribe import transcribe
        async with self.mgr.pipeline.gpu:
            return await asyncio.to_thread(transcribe, path, db.settings(), None)

    # ---- 1) ingest
    async def ingest(self, pid):
        p = db.find_one("eprojects", {"id": pid})
        d = pdir(pid)
        notes = dict(p.get("notes") or {})
        foot = [f for f in p["files"] if f["kind"] == "footage" and f["name"] not in notes]
        for i, f in enumerate(foot):
            _stage(pid, f"Watching your footage {i + 1}/{len(foot)}: {f['name']}", 5 + 25 * i / max(1, len(foot)))
            path = d / "files" / f["name"]
            info = await asyncio.to_thread(probe, path)
            dur = info["duration"]
            tx = await self._transcribe(path) if info["audio"] else {"segments": []}
            n = 6 if dur < 120 else 12
            frames = []
            for k in range(n):
                t = dur * (k + 0.5) / n
                frames.append((t, await asyncio.to_thread(frame, path, t, d / f"_n{k}.jpg", 640)))
            loud = await asyncio.to_thread(self.director._loudness, path) if info["audio"] else []
            top = sorted(loud, key=lambda x: -x[1])[:15]
            content = []
            for t, fp in frames:
                content += [_img(fp), {"type": "text", "text": f"t={t:.1f}s"}]
            content.append({"type": "text", "text": f"File {f['name']}, {dur:.1f}s.\nLOUDEST (start s, dB): "
                            + ", ".join(f"{t} {v:.0f}" for t, v in sorted(top)) + "\nTRANSCRIPT:\n"
                            + "\n".join(f"[{s['s']:.1f}-{s['e']:.1f}] {s['text']}" for s in tx["segments"])[:30000]})
            r = await asyncio.to_thread(ask, NOTES, content, FootageNotes, db.settings())
            notes[f["name"]] = {**r.parsed_output.model_dump(), "duration": dur, "words": [
                {"w": w["w"], "s": w["s"], "e": w["e"]} for w in (tx.get("words") or [])][:4000]}
            for _, fp in frames:
                Path(fp).unlink(missing_ok=True)
            _upd(pid, notes=notes)
        for f in p["files"]:
            if f["kind"] == "image" and f["name"] not in notes:
                notes[f["name"]] = {"summary": "image", "duration": 4.0, "moments": []}
        # references: uploaded reference videos + links -> style notes
        refs = [d / "files" / f["name"] for f in p["files"] if f["kind"] == "reference"]
        if (refs or p.get("links")) and not p.get("style"):
            _stage(pid, "Studying your references", 32)
            style = await self._study(pid, refs, p.get("links") or [])
            _upd(pid, style=style)
        _upd(pid, notes=notes)

    async def _study(self, pid, files, links):
        d = pdir(pid) / "refs"
        d.mkdir(exist_ok=True)
        for i, u in enumerate(links[:4]):
            try:
                args = [PYTHON, "-m", "yt_dlp", "--no-warnings", *(yt_cookie_args("editor") if "youtu" in u else []),
                        "-f", "b[height<=480]/bv*[height<=480]+ba/b", "--download-sections", "*0-240",
                        "--merge-output-format", "mp4", "-o", str(d / f"link{i}.%(ext)s"), u]
                await asyncio.to_thread(subprocess.run, args, capture_output=True, timeout=900)
                files += [x for x in d.glob(f"link{i}.*") if x.suffix in VIDEO]
            except Exception as e:
                log(f"editor: reference {u} failed: {e}", "warn")
        content = []
        for fpath in files[:4]:
            info = await asyncio.to_thread(probe, fpath)
            dur = min(info["duration"], 240)
            cuts = await asyncio.to_thread(_cut_rate, fpath, dur)
            for k in range(8):
                t = dur * (k + 0.5) / 8
                fp = await asyncio.to_thread(frame, fpath, t, d / f"_s{k}.jpg", 640)
                content += [_img(fp), {"type": "text", "text": f"{fpath.name} t={t:.0f}s"}]
            tx = await self._transcribe(fpath) if info["audio"] else {"segments": []}
            content.append({"type": "text", "text": f"{fpath.name}: {cuts:.1f} cuts/min. TRANSCRIPT (first minutes):\n"
                            + "\n".join(f"[{s['s']:.0f}] {s['text']}" for s in tx["segments"])[:6000]})
        if not content:
            return None
        r = await asyncio.to_thread(ask, STYLE, content, StyleNotes, db.settings())
        return r.parsed_output.model_dump()

    # ---- 2) plan
    async def plan(self, pid):
        p = db.find_one("eprojects", {"id": pid})
        _stage(pid, "Planning the edit", 38)
        foot = []
        for f in p["files"]:
            n = (p.get("notes") or {}).get(f["name"])
            if f["kind"] in ("footage", "image") and n:
                foot.append(f"- {f['name']} ({f['kind']}, {n['duration']:.1f}s): {n['summary']}\n" + "\n".join(
                    f"    [{m['start']:.1f}-{m['end']:.1f}] {m['score']} {m['what']}" for m in n.get("moments", [])))
        music = [f["name"] for f in p["files"] if f["kind"] == "music"]
        text = (f"WHAT THE USER WANTS:\n{p['prompt']}\n\nFormat: {p['aspect']}, about {p['length']} seconds.\n\n"
                f"GUIDELINES:\n{p.get('guide') or '(none)'}\n\nSTYLE NOTES FROM THE REFERENCES:\n"
                f"{json.dumps(p.get('style'), ensure_ascii=False) if p.get('style') else '(no references)'}\n\n"
                f"UPLOADED MUSIC: {', '.join(music) or 'none'}\n\n"
                f"SCENE STYLE: {p.get('look') if p.get('look') not in (None, '', 'auto') else 'your choice'}\n"
                f"VOICEOVER: {'yes, narrate the scenes' if p.get('voiceover', True) else 'no voiceover, music and on-screen text only'}\n\n"
                f"FOOTAGE:\n" + ("\n".join(foot) or "(none: make the whole video from generated scenes)"))
        if p.get("feedback") and p.get("plan"):
            text += (f"\n\nPREVIOUS CUT (shot list):\n{json.dumps(p['plan']['shots'], ensure_ascii=False)}"
                     f"\n\nTHE USER'S FEEDBACK ON IT (do exactly this):\n{p['feedback']}")
        system = PLANNER.replace("LOOKS", ", ".join(f"{k} ({v[0]})" for k, v in scenes.STYLES.items()))
        r = await asyncio.to_thread(ask, system, [{"type": "text", "text": text}], EPlan, db.settings())
        plan = r.parsed_output.model_dump()
        names = {f["name"]: f for f in p["files"]}
        shots = []
        for s in plan["shots"]:
            if not s.get("file"):                         # generated scene
                if (s.get("scene") or "").strip():
                    secs = max(1.5, min(20.0, (s["out_t"] - s["in_t"]) or 4.0))
                    shots.append({**s, "file": "", "in_t": 0.0, "out_t": round(secs, 2)})
                continue
            n = (p.get("notes") or {}).get(s["file"])
            if s["file"] not in names or not n:
                continue
            a = max(0.0, min(s["in_t"], n["duration"] - 0.5))
            b = min(n["duration"], max(s["out_t"], a + 0.8)) if names[s["file"]]["kind"] == "footage" else max(1.5, s["out_t"] - s["in_t"])
            shots.append({**s, "in_t": round(a, 2), "out_t": round(b, 2)})
        if not shots:
            raise RuntimeError("the AI editor couldn't build a shot list")
        plan["shots"] = shots
        chosen = p.get("look") or "auto"
        plan["look"] = chosen if chosen in scenes.STYLES else plan.get("look") if plan.get("look") in scenes.STYLES else "kinetic"
        _upd(pid, plan=plan)
        return plan

    # ---- 3) render
    async def render(self, pid, plan):
        p = db.find_one("eprojects", {"id": pid})
        d = pdir(pid)
        work = d / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        names = {f["name"]: f for f in p["files"]}
        cfg = db.settings()
        scene_ix = [k for k, s in enumerate(plan["shots"]) if not s.get("file")]
        has_foot = len(scene_ix) < len(plan["shots"])
        # all scenes and a vertical/square format: draw them natively in that shape (no blurred-bars reframe)
        native = not has_foot and p.get("aspect") in ("9:16", "1:1")
        size = {"9:16": (1080, 1920), "1:1": (1080, 1080)}[p["aspect"]] if native else (1920, 1080)
        # motion graphics in one batch
        _stage(pid, "Motion graphics", 45)
        jobs = []
        if plan.get("intro_title") and has_foot and plan["shots"][0].get("file"):
            jobs.append(("TitleReveal", {"title": plan["title"], "seconds": 3.5}, work / "mg_title.mov"))
        for k, s in enumerate(plan["shots"]):
            if s.get("card") and s.get("file"):
                jobs.append(("LowerThird", {"who": p.get("name") or "", "text": s["card"], "seconds": 3.5}, work / f"mg_{k}.mov"))
        if plan.get("end_card") and has_foot:
            jobs.append(("EndCard", {"line": plan.get("end_line") or plan["title"], "channelName": p.get("name") or "",
                                     "seconds": 6}, work / "mg_end.mov"))
        mo = {Path(o).name: Path(o) for o in await asyncio.to_thread(longform.motion_batch, jobs, work)}
        # music
        from . import music as music_mod
        track = None
        if plan.get("music") and plan["music"] in names and names[plan["music"]]["kind"] == "music":
            track = {"path": str(d / "files" / plan["music"]), "id": "upload", "duration": (await asyncio.to_thread(probe, d / "files" / plan["music"]))["duration"]}
        elif plan.get("music") == "auto" and plan.get("music_mood") != "none":
            track = music_mod.pick(plan.get("music_mood") or "inspiring")
        made = await self._scenes(pid, p, plan, scene_ix, size, work, cfg) if scene_ix else {}
        # every shot is independent: render them all at once (footage parts spill over to the worker server)
        n_shots = len(plan["shots"])
        parts = [work / f"p{k:03d}.mp4" for k in range(n_shots)]
        gate = asyncio.Semaphore(4)
        finished = [0]

        async def shot_part(k, s):
            async with gate:
                out = parts[k]
                if not s.get("file"):                          # generated scene: its video + voiceover
                    video, voice = made[k]
                    await asyncio.to_thread(_scene_part, video, voice, None, out)
                else:
                    src = d / "files" / s["file"]
                    a, b = s["in_t"], s["out_t"]
                    if names[s["file"]]["kind"] == "image":           # still image -> slow push-in clip
                        src = work / f"img{k}.mp4"
                        await asyncio.to_thread(_image_clip, d / "files" / s["file"], src, b - a)
                        a, b = 0.0, b - a
                    fx = {"nofade": True, "grade": True,
                          "zooms": [(z - a, z - a + 1.2, 0.5, 0.5, 1.3) for z in s.get("zoom_at", []) if a <= z < b][:2],
                          "popups": [(q["t"] - a, q["t"] - a + 1.8, q["text"]) for q in s.get("popups", []) if a <= q["t"] < b],
                          "sfx": [(h["t"] - a, h["kind"], 0.55) for h in s.get("sfx", []) if a <= h["t"] < b]}
                    if f"mg_{k}.mov" in mo:
                        fx["overlay"] = (mo[f"mg_{k}.mov"], 0.1)
                    if k == 0 and "mg_title.mov" in mo:
                        fx["overlay"] = (mo["mg_title.mov"], 0.2)
                    if not s.get("keep_audio", True):
                        fx["mute"] = True
                    await asyncio.to_thread(longform.part_any, src, a, b, out, None, 0, 0.3, None, None, False, 0.16, fx)
            finished[0] += 1
            _stage(pid, f"Rendered shot {finished[0]}/{n_shots}", 70 + 18 * finished[0] / n_shots)
        _stage(pid, f"Rendering {n_shots} shots", 70)
        await asyncio.gather(*[shot_part(k, s) for k, s in enumerate(plan["shots"])])
        if plan.get("end_card") and "mg_end.mov" in mo and plan["shots"][-1].get("file"):
            still = await asyncio.to_thread(frame, parts[-1], max(0, (await asyncio.to_thread(probe, parts[-1]))["duration"] - 0.5), work / "still.jpg", 1920)
            op = work / "p999.mp4"
            await asyncio.to_thread(longform.still, still, op, None, 0, "", mo["mg_end.mov"])
            parts.append(op)
        _stage(pid, "Joining with transitions", 90)
        final16 = work / "final16.mp4"
        starts = await asyncio.to_thread(longform.concat_xfade, parts, final16)
        durs = [p_["duration"] for p_ in await asyncio.to_thread(lambda: [probe(x) for x in parts])]
        self._timeline = {"shots": [(k, starts[k], durs[k]) for k in range(min(len(starts), len(plan["shots"])))]}
        final = d / f"edit_v{len(p.get('history') or []) + 1}.mp4"
        if p.get("aspect") in ("9:16", "1:1") and not native:
            _stage(pid, f"Reframing to {p['aspect']}", 94)
            await asyncio.to_thread(_reframe, final16, final, p["aspect"])
        else:
            shutil.move(str(final16), final)
        _stage(pid, "Captions and music", 93)
        raw = final.with_name(final.stem + "_raw.mp4")
        shutil.move(str(final), raw)
        try:
            words = (await self._transcribe(raw)).get("words") or []
        except Exception as e:
            log(f"editor: caption timing failed, no captions: {e}", "warn")
            words = []
        cap_look = plan.get("look") if scene_ix else "footage"
        self._timeline.update(words=words, music=(track or {}).get("title") or (track or {}).get("id"))
        _upd(pid, music_credit=music_mod.credit([track]) if track and track.get("id") != "upload" else None)
        await asyncio.to_thread(finish_mod.finish, raw, final, words, cap_look, track,
                                0.32 if any(s.get("narration") for s in plan["shots"]) else 0.75)
        raw.unlink(missing_ok=True)
        _stage(pid, "Preview + thumbnail", 96)
        prev = final.with_name(final.stem + "_preview.mp4")
        await asyncio.to_thread(longform.preview, final, prev)
        thumb = await asyncio.to_thread(frame, final, min(2.0, (await asyncio.to_thread(probe, final))["duration"] / 3), d / "thumb.jpg", 960)
        shutil.rmtree(work, ignore_errors=True)
        return final, prev, thumb

    async def _scenes(self, pid, p, plan, idx, size, work, cfg):
        """Voiceover and the drawn scenes for the generated shots. Returns {shot index: (video, voice)}."""
        look = plan.get("look") or "kinetic"
        shots = [dict(plan["shots"][k], index=n, seconds=plan["shots"][k]["out_t"]) for n, k in enumerate(idx)]
        voices = {}
        lines = [(n, s["narration"].strip()) for n, s in enumerate(shots) if p.get("voiceover", True) and (s.get("narration") or "").strip()]
        if lines:
            _stage(pid, "Recording the voiceover", 50)
            try:
                durs = await asyncio.to_thread(longform.speak_many, [(t, work / f"vo{n}.wav") for n, t in lines], cfg)
                for (n, _), dur in zip(lines, durs):
                    voices[n] = (work / f"vo{n}.wav", dur)
            except Exception as e:
                log(f"editor: voiceover failed, continuing with captions only: {str(e)[:200]}", "warn")
        for n, s in enumerate(shots):
            v = voices.get(n)
            if v:
                s["seconds"] = max(s["seconds"], v[1] + 0.7)        # the scene lasts as long as its line
                s["vo"] = (0.25, 0.25 + v[1])
            elif s.get("narration"):
                s["vo"] = (0.2, s["seconds"] - 0.3)                 # captions only
        (work / "public").mkdir(exist_ok=True)
        # the user's own images can appear in scenes (copied next to the scene code as static files)
        mine = {f["name"] for f in p["files"] if f["kind"] == "image"}
        for name in mine:
            shutil.copy(pdir(pid) / "files" / name, work / "public" / name)
        for s in shots:
            s["images"] = [i for i in (s.get("images") or []) if i in mine] or sorted(mine)
        ctx = {"prompt": p.get("prompt") or "", "guide": p.get("guide") or ""}
        vids = await asyncio.to_thread(scenes.render, shots, look, ctx, size, work, cfg, lambda m: _stage(pid, m, 62))
        return {k: (vids[n], voices[n][0] if n in voices else None) for n, k in enumerate(idx)}

    async def review(self, pid, plan, final, work: Path):
        """The final reviewer: script fidelity + per-shot visual problems, from frames of every shot in place."""
        p = db.find_one("eprojects", {"id": pid})
        tl = getattr(self, "_timeline", {}) or {}
        content = []
        for k, st, du in tl.get("shots", [])[:24]:
            s = plan["shots"][k]
            brief = s.get("scene") or f"footage {s.get('file')} {s.get('in_t')}-{s.get('out_t')} s"
            content.append({"type": "text", "text": f"SHOT {k + 1} ({st:.1f}-{st + du:.1f} s). Meant to show: {brief[:400]}. "
                                                    f"Narration: {s.get('narration') or '(none)'}"})
            for j, frac in enumerate((0.3, 0.75)):
                try:
                    f = await asyncio.to_thread(frame, final, st + du * frac, work / f"rv_{k}_{j}.jpg", 540)
                    content.append(_img(Path(f)))
                except Exception:
                    pass
        said = " ".join(w["w"] for w in tl.get("words") or [])
        content.append({"type": "text", "text": f"USER'S REQUEST / SCRIPT:\n{p.get('prompt')}\n\nGUIDELINES:\n{p.get('guide') or '(none)'}\n\n"
                                                f"LOOK: {plan.get('look')}  FORMAT: {p.get('aspect')}  MUSIC: {tl.get('music') or 'none'}\n\n"
                                                f"WHAT IS ACTUALLY SAID IN THE VIDEO:\n{said or '(nothing)'}"})
        r = await asyncio.to_thread(ask, REVIEW, content, EditReview, db.settings())
        return r.parsed_output.model_dump()

    async def process(self, pid):
        _upd(pid, status="ingesting", error=None)
        if db.find_one("eprojects", {"id": pid}).get("in_s3"):
            _stage(pid, "Bringing your files back from storage", 2)
            await asyncio.to_thread(storage.get_dir, pdir(pid))
            _upd(pid, in_s3=False)
        await self.ingest(pid)
        _upd(pid, status="planning")
        plan = await self.plan(pid)
        _upd(pid, status="rendering")
        final, prev, thumb = await self.render(pid, plan)
        cfg = db.settings()
        rounds = int(cfg.get("editor_review_rounds", 1))
        bar = int(cfg.get("editor_review_min", 75))
        best = None
        for rnd in range(rounds + 1):
            _stage(pid, "Reviewing the edit" if rnd == 0 else f"Reviewing the remake ({rnd})", 97)
            try:
                qa = await self.review(pid, plan, final, pdir(pid) / "work_review")
            except Exception as e:
                log(f"editor: review skipped: {e}", "warn")
                qa = None
            finally:
                shutil.rmtree(pdir(pid) / "work_review", ignore_errors=True)
            cur = {"final": final, "prev": prev, "thumb": thumb, "qa": qa, "plan": plan, "score": (qa or {}).get("score", 0)}
            if best is None or cur["score"] > best["score"]:
                best = cur
            if qa is None:
                break
            majors = [i for i in qa["issues"] if i["severity"] == "major"]
            log(f"editor: project #{pid} review {qa['score']}/100, {len(majors)} major issue(s)"
                + ("" if qa["follows_script"] else ", does not follow the script"))
            if rnd == rounds or (qa["score"] >= bar and not majors and qa["follows_script"]):
                break
            # keep this version (it may still be the best), then remake with the reviewer's notes as feedback
            p0 = db.find_one("eprojects", {"id": pid})
            _upd(pid, history=list(p0.get("history") or []) + [{"render_path": str(final), "preview_path": str(prev), "ts": time.time(),
                                                                "feedback": p0.get("feedback"), "title": plan["title"], "qa": qa}])
            notes = [f"Shot {i['shot']}: {i['problem']} -> {i['fix']}" if i["shot"] else f"Whole video: {i['problem']} -> {i['fix']}"
                     for i in qa["issues"]]
            if qa.get("missing_from_script"):
                notes.insert(0, f"Missing from the script: {qa['missing_from_script']}")
            _upd(pid, feedback="The final reviewer found these problems; fix all of them:\n" + "\n".join(notes), plan=plan,
                 stage="Remaking with the reviewer's notes")
            plan = await self.plan(pid)
            _upd(pid, status="rendering")
            final, prev, thumb = await self.render(pid, plan)
        final, prev, thumb, qa, plan = best["final"], best["prev"], best["thumb"], best["qa"], best["plan"]
        dur = (await asyncio.to_thread(probe, final))["duration"]
        p = db.find_one("eprojects", {"id": pid})
        hist = [h for h in (p.get("history") or []) if h.get("render_path") != str(final)] + [
            {"render_path": str(final), "preview_path": str(prev), "ts": time.time(), "feedback": p.get("feedback"), "title": plan["title"], "qa": qa}]
        _upd(pid, status="done", render_path=str(final), preview_path=str(prev), thumb_path=str(thumb), qa=qa, plan=plan,
             history=hist, stage="Done", progress=100, feedback=None)
        log(f"editor: project #{pid} rendered ({longform.ts(dur)}){(', review %s/100' % qa['score']) if qa else ''}")


def offload_idle():
    """Move finished projects nobody touched for a day to S3 (sooner when the disk is over 80% full). The
    thumbnail stays on disk for the list; videos play from S3 links; a new run brings the files back."""
    if not storage.enabled():
        return
    idle = 3600 if storage.disk_used() > 0.8 else 86400
    for p in db.find("eprojects", {"in_s3": {"$ne": True}, "status": {"$in": ["done", "failed", "draft"]},
                                   "updated_at": {"$lt": time.time() - idle}}, fields=["id", "name"]):
        d = pdir(p["id"])
        shutil.rmtree(d / "work", ignore_errors=True)
        n = storage.put_dir(d, keep=lambda f: f.name == "thumb.jpg")
        db.update("eprojects", {"id": p["id"]}, in_s3=True)       # not _upd: keeps updated_at
        if n:
            log(f"editor: moved project #{p['id']} to S3 ({n / 1e9:.2f} GB)")


def _scene_part(video, voice, music, out):
    """A generated scene as a finished part: its video + the voiceover (from 0.25 s) + music under it, in the
    same format as the footage parts (H.264, AAC 48 kHz stereo) so the transitions can join them."""
    dur = probe(video)["duration"]
    # auto exposure: drawn night/cave/fog scenes often come out too dark to read on a phone
    try:
        from .media import tiny_frames
        px = tiny_frames(video, fps=1)
        mean = sum(px) / max(1, len(px))
    except Exception:
        mean = 128
    lift = f",eq=gamma={min(1.8, 1 + (78 - mean) / 70):.2f}:brightness=0.03" if mean < 70 else ""
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video)]
    chains, mix, n = [], [], 1
    if voice:
        cmd += ["-i", str(voice)]
        chains.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,adelay=250:all=1[vo]")
        mix.append("[vo]")
        n += 1
    if music:
        path, start, vol = music
        cmd += ["-ss", f"{start:.2f}", "-i", str(path)]
        chains.append(f"[{n}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol}[mu]")
        mix.append("[mu]")
        n += 1
    if not mix:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        chains.append(f"[{n}:a]anull[a]")
    elif len(mix) == 1:
        chains.append(f"{mix[0]}apad[a]")
    else:
        chains.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=longest:normalize=0,apad[a]")
    chains.append(f"[0:v]null{lift}[vv]")
    cmd += ["-filter_complex", ";".join(chains), "-map", "[vv]", "-map", "[a]", "-t", f"{dur:.3f}", "-r", "30",
            *longform._venc(), *longform.AUD, str(out)]
    run(cmd, timeout=1800)


def _cut_rate(path, dur):
    r = subprocess.run([FFMPEG, "-hide_banner", "-t", str(dur), "-i", str(path), "-vf", "select='gt(scene,0.32)',showinfo",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    return r.stderr.count("pts_time:") / max(1.0, dur / 60)


def _image_clip(img, out, seconds):
    W, H, F = 1920, 1080, 30
    n = int(seconds * F)
    run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-loop", "1", "-i", str(img), "-t", f"{seconds:.2f}",
         "-f", "lavfi", "-t", f"{seconds:.2f}", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex", f"[0:v]scale={W * 2}:{H * 2}:force_original_aspect_ratio=decrease,pad={W * 2}:{H * 2}:(ow-iw)/2:(oh-ih)/2:black,"
                            f"zoompan=z='min(1+0.10*on/{n},1.10)':d={n}:s={W}x{H}:fps={F},format=yuv420p[v]",
         "-map", "[v]", "-map", "1:a", *longform._venc(), "-c:a", "aac", "-shortest", str(out)])


def _reframe(src, out, aspect):
    """16:9 master -> 9:16 or 1:1: the picture fits the width, a blurred copy fills the rest."""
    w, h = (1080, 1920) if aspect == "9:16" else (1080, 1080)
    # blur a quarter-size copy and scale it up: looks the same, ~16x less CPU than blurring at full size
    fc = (f"[0:v]split=2[a][b];[a]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,crop={w // 4}:{h // 4},boxblur=8:2,"
          f"scale={w}:{h},eq=brightness=-0.12[bg];[b]scale={w}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]")
    run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-filter_complex", fc, "-map", "[v]",
         "-map", "0:a", *longform._venc(), *longform.AUD, "-movflags", "+faststart", str(out)], timeout=3600)


def safe_name(name):
    name = re.sub(r"[^\w.\- ]+", "_", Path(name).name).strip() or "file"
    return name[:120]
