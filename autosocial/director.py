"""Director: turns GTA 6 streams and gameplay (not live) into one planned long video per YouTube channel per
day, plus extra Shorts.

  1. collect  - footage library from: our own good live clips, the most-viewed Twitch GTA 6 clips, your
                YouTube creators' past streams, long gameplay found by YouTube search, and links you paste.
  2. scan     - long videos/VODs: audio -> transcript -> an AI scout picks the moments -> video is cut.
  3. analyze  - every piece: transcript + frames + timeline -> AI analyst: what happens, score, tight
                in/out, topics. Strong standalone pieces also go to the Shorts pipeline.
  4. plan     - once a day a showrunner plans one video per YouTube channel from the library + what's
                trending (different angle per channel, no shared footage); a critic scores the plan and
                rewrites it.
  5. make     - English AI voiceover (AWS Polly), 16:9 render with chapters + creator credits, thumbnail.
  6. post     - at the posting time: YouTube upload with chapters and credits in the description.

Edited YouTube videos (news, reviews) are trend signals only, never footage: Content ID would claim them.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel

from . import costs, db, longform, publisher
from .config import CLIPS_DIR, DATA, FFMPEG, PYTHON, yt_cookie_args
from .events import log, on_loop, publish, spawn
from .judge import COPY_RULES, _img, ask
from .media import frame, probe, run, timeline, timeline_text
from .transcribe import speech_language, transcribe
from .music import credit as music_credit
from .references import text as references_text
from .analytics import text as analytics_text

DIR = DATA / "director"
SEG_DIR, VID_DIR, SRC_DIR = DIR / "segments", DIR / "videos", DIR / "sources"
for _d in (SEG_DIR, VID_DIR, SRC_DIR):
    _d.mkdir(parents=True, exist_ok=True)

GAME = "Grand Theft Auto VI"
GTA6 = re.compile(r"gta\s*(6|vi)\b|grand theft auto\s*(6|vi)\b", re.I)
GAMEPLAY = re.compile(r"gameplay|walkthrough|playthrough|full game|\blive\b|stream|part \d|let'?s play", re.I)
NEWSY = re.compile(r"\b(ign|gamespot|gameranx|kotaku|polygon|news|review|trailer|explained|reaction to)\b", re.I)
CATEGORY = Literal["funny", "epic", "fail", "rage", "wholesome", "wtf", "skill", "story", "chaos", "discovery", "other"]

FIELDS = {
    "dsegments": dict(key=None, source=None, platform=None, login=None, channel=None, url=None, title=None, views=0,
                      path=None, thumb=None, duration=0, summary=None, category=None, score=0, in_t=0, out_t=0,
                      thumb_t=0, quote="", topics=[], language=None, status="new", error=None, used_by=None,
                      short_moment_id=None, link_id=None, words=None, facecam=None, created_at=None, updated_at=None),
    "dvideos": dict(day=None, account_id=None, account_name=None, status="planned", plan=None, review=None, score=0,
                    render_path=None, thumb_path=None, duration=0, chapters=[], url=None, external_id=None,
                    error=None, retry_at=0, created_at=None, updated_at=None, posted_at=None),
    "dlinks": dict(key=None, url=None, origin="manual", platform=None, title=None, channel=None, login=None, views=0,
                   duration=0, status="new", error=None, found=0, digest=None, stage=None, progress=0, eta=None,
                   thumb_url=None, started_at=None, took=None, created_at=None, updated_at=None),
}
db.FIELDS.update(FIELDS)


def _now():
    return time.time()


def _upd(name, i, **kw):
    db.update(name, {"id": i}, updated_at=_now(), **kw)


def _ytdlp(args, youtube=True, timeout=1800, tag="director"):
    cmd = [PYTHON, "-m", "yt_dlp", "--no-warnings", "--no-progress", *(yt_cookie_args(tag) if youtube else []), *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"yt-dlp: {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


def _is_yt(url):
    return "youtu" in str(url)


def _is_twitch_clip(url):
    return "clips.twitch.tv" in url or "/clip/" in url


def _link_file(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)                      # same disk: instant, no extra space
    except OSError:
        shutil.copy2(src, dst)
    return dst


def credit(seg):
    if seg.get("platform") == "twitch":
        return f"twitch.tv/{seg['login']}"
    return f"YouTube: {seg.get('channel') or seg.get('login')}"


# ---------------------------------------------------------------- AI: analyst, scout, showrunner, critic
class Analysis(BaseModel):
    is_gta6: bool
    summary: str
    category: CATEGORY
    score: int
    in_t: float
    out_t: float
    thumb_t: float
    quote: str
    topics: List[str]
    language: str
    short_worthy: bool
    payoff_complete: bool
    nudity: bool
    short_title: str


ANALYST = """You are the footage researcher for a network of GTA 6 YouTube channels that make long compilation
videos and Shorts from streamers' and players' gameplay. You get one piece of footage (a stream clip or a
section cut from a long stream/gameplay video): frames, the speech transcript and a per-second timeline.

Decide:
- is_gta6: true only if this is actually Grand Theft Auto VI gameplay (Vice City / Leonida, Lucia and Jason, the
  GTA 6 HUD). False for GTA 5/Online, menus, loading screens, other games, or just a webcam with no gameplay.
- summary: 1-2 plain, specific sentences: who does what, where, and how it pays off. A stranger must be able to
  picture it. No hype words.
- score 0-100: how strong this is as a beat in a top-tier GTA 6 compilation. 90+: everyone will share it
  (huge surprise, hilarious, jaw-dropping spectacle or physics, legendary reaction). 70-89: clearly good. 50-69:
  decent filler. Below 45: boring, unclear, needs too much context, or mostly talking with nothing happening.
  Judge the payoff, the surprise, the visuals and the streamer's reaction. Hindi/Hinglish speech is normal for this
  audience: never score down for it.
- in_t / out_t (seconds in this file): the tightest cut that keeps the setup a viewer needs and the full payoff
  + reaction, with no dead air at the start or end. Usually 15-75 s.
- thumb_t: the single most striking frame (peak action or the best face/reaction), for a thumbnail.
- quote: the best spoken line (exact words) if there is one, else "".
- topics: 2-5 short lowercase tags a showrunner can group by (e.g. "police chase", "npc ai", "physics",
  "boat", "strip club", "glitch", "heist", "first impressions", "map", "graphics", "wildlife", "car crash").
- language: two-letter code of the speech ("en", "hi", ...), "none" if no speech.
- short_worthy: works ALONE as a 20-55 s vertical Short: instantly clear, payoff fast, no setup needed.
- nudity: true if any frame shows nudity (bare breasts/genitals, e.g. strip clubs) or sexual acts. YouTube
  age-restricts and demonetizes that, so such footage is never used.
- payoff_complete: false if the footage ENDS before the payoff is shown (e.g. someone says "here he comes" or
  "swing first" and the clip stops before we see what happens, or the reaction is cut off). Check the last
  frame and the last seconds of the transcript. A moment we can't see the end of is useless.
- short_title: a Shorts title for it (under 60 chars).

Copy rules:
""" + COPY_RULES


class ScoutMoment(BaseModel):
    start: float
    end: float
    why: str
    guess: int


class Arc(BaseModel):
    start: float
    end: float
    title: str
    beats: str
    guess: int


class Scout(BaseModel):
    digest: str
    moments: List[ScoutMoment]
    arcs: List[Arc]


SCOUT = """You watch (via its transcript) a long GTA 6 stream or gameplay video that already happened, for a
YouTube channel network that makes long videos about GTA 6.

1. digest (180-300 words): what actually happened in this stream/video, so a showrunner who never saw it can
   build video ideas from it: the story/missions reached, places visited, discoveries and secrets, surprising
   game systems (NPCs, police, physics, economy, wildlife), running jokes, the creator's strongest opinions and
   reactions, and the best lines (quote them). Specific facts with rough timestamps, no fluff.
2. moments: up to {n} moments worth using as footage, best first: big reactions, funny or chaotic events,
   surprising game behaviour, spectacle, discoveries, fails, clutch plays, memorable lines, and clear visual
   examples of things the digest mentions (they work as b-roll for narration). Each is a [start, end] window of
   45-120 s in the video's own seconds that fully contains the setup and the payoff (the editor trims later).
   Skip menus, loading, sponsor reads and anything not GTA 6. guess = your 0-100 estimate.
3. arcs: up to 3 CONTINUOUS stretches of 3-8 minutes that work on their own as a story chapter: a full mission
   or heist, a long police chase, the first visit to a new place, a running bit that builds and pays off, a
   tense escape. Something with a beginning, middle and end that viewers would watch uncut. title = what it is
   ("xQc's first bank heist"), beats = 1-2 sentences on how it unfolds. start/end in the video's own seconds.
   Return none if nothing in the transcript is a real story.
You see the speech transcript with timestamps and the loudest stretches. Return fewer (or no) moments if the
video has nothing good."""


class Item(BaseModel):
    segment_id: int
    in_t: float
    out_t: float
    chapter: str
    mode: Literal["moment", "voiceover"]
    card: str
    narration: str


class Flash(BaseModel):
    segment_id: int
    t: float


class Plan(BaseModel):
    account_id: int
    format: Literal["compilation", "stream_story", "countdown", "explainer", "versus", "guide"]
    angle: str
    title: str
    thumb_text: str
    thumb_segment_id: int
    thumb_t: float
    hook: str
    hook_flashes: List[Flash]
    items: List[Item]
    outro: str
    description: str
    tags: List[str]
    comment: str


class Plans(BaseModel):
    plans: List[Plan]


SHOWRUNNER = """You are the showrunner of a network of GTA 6 YouTube channels. Every day each channel posts ONE
long video (target {mins} minutes, never under 7 or over 14). Your raw material: what happened in the streams
and videos we watched (digests), a library of analysed footage from them and from top clips, and what is
trending. The narrator is an English-speaking AI voice; the audience is English-speaking gamers plus a big
Indian audience.

First think like a creator: what video would people most want to watch about GTA 6 TODAY, that this material
can actually deliver? Then pick the format that serves that idea best:
- compilation: the best moments around one sharp theme ("Streamers vs GTA 6 police on day one").
- stream_story: the story of one creator's stream (or one creator over several), told start to finish with
  narration bridging the gaps ("xQc's first 8 hours in GTA 6 went exactly how you'd think"). Use that creator's
  footage, in the order it happened.
- countdown: a ranked top-N list, number in each chapter name, best last ("10 things GTA 6 NPCs do that...").
- explainer: narration-led, teaches or reveals something (secrets found so far, how the police/wanted system
  works, what streamers discovered about the map), with footage as matching visual proof.
- versus: two creators, approaches or things compared.
- guide: useful tips/what to know, narration-led, every tip shown on screen.
Each channel gets a DIFFERENT idea (and ideally a different format), and must not repeat its own recent titles.

For each channel you are given, plan one video:
- angle: the idea in one sentence.
- items: 8-18 library pieces in viewing order. Every segment_id may be used ONCE across ALL plans. Open strong,
  keep escalating, save the best for last, avoid two similar pieces in a row. in_t/out_t are seconds inside that
  segment's file (stay inside the analysed in/out unless a few seconds more setup helps). 15-80 s per moment;
  STORY ARC pieces run 2-7 minutes (use most of the arc: they ARE the story) and are the backbone of stream
  stories.
- VARIETY (hard rules): every channel today gets a DIFFERENT format; at most ONE compilation across all
  channels; if the library has STORY ARC pieces, at least one channel makes a stream_story built on 1-3 arcs
  (plus a few moments from the same creator/session to bridge). Viewers want missions, heists, chases and real
  sessions, not only random clips.
- mode per item: "moment" = the footage is the star: short narration, then the moment plays with its own sound.
  "voiceover" = the narration is the star (explaining, telling the story, a list entry) and the footage is
  matching b-roll with its sound kept low. Compilations and countdowns are mostly moments; explainers and
  guides mostly voiceover; stream stories mix both.
- chapter: 2-5 word chapter name (shown on screen and as a YouTube chapter).
- card: the on-screen title card at the start of every item (max 8 words, like a meme caption or a punchy
  setup: "xQc vs the one cop who never gives up", "Lucia's first day out went great"). This, not a voice, is
  how viewers get context. Funny, specific, never a spoiler.
- narration: SPOKEN voiceover by an AI voice. Use it ONLY when the video is impossible to follow without it
  (explaining a game system in an explainer/guide, bridging a time jump in a stream story). For compilations,
  countdowns and versus videos it should be "" for every item. When used: 1-3 short sentences (max 45 words),
  specific facts from the digests/summaries (never invented), conversational. Never say "in this clip".
  Most items in most videos: "".
- hook: the cold open over 3-4 quick flashes (hook_flashes: segment_id + second of the most striking frames,
  taken from items that come LATER in the video). Max 8 words, shown as big text (spoken only if the video has
  narration elsewhere). Promise the payoff of the whole video. No "welcome back", no "in this video".
- outro: max 8 words, shown on the end card (spoken only if the video has narration elsewhere).
- title: under 60 characters, specific, curiosity without lying. Say what actually happens. NO clickbait
  cliches: "losing it", "streamers react", "insane", "you won't believe", "gone wrong", "broke the internet",
  "built different", "no chill", "zero filter". thumb_text: 2-4 punchy words for the
  thumbnail that ADD to the title (never repeat it). thumb_segment_id + thumb_t: the frame for the thumbnail.
- description: 2-3 sentences for YouTube (no chapters, no links; they are added automatically).
- tags: 8-15 YouTube tags.
- comment: the channel's own first comment under the video: one specific question that makes viewers reply
  (about a moment in the video or what they'd do), max 25 words, no "let me know in the comments".

Copy rules:
""" + COPY_RULES


class Beat(BaseModel):
    name: str
    purpose: str
    must_show: str
    seconds: int


class Concept(BaseModel):
    account_id: int
    format: Literal["compilation", "stream_story", "countdown", "explainer", "versus", "guide"]
    angle: str
    objective: str
    audience: str
    why_now: str
    unique_vs_competitors: str
    structure: List[Beat]
    title_options: List[str]
    thumbnail_idea: str


class Concepts(BaseModel):
    concepts: List[Concept]


CONCEPT = """You are the creative director of a network of GTA 6 YouTube channels. Before any footage is picked,
you decide WHAT each channel's video today is about, like a real creator does in pre-production.

For each channel, write a concept:
- angle: the video in one sentence, a specific idea worth 10 minutes of someone's time.
- objective: what the viewer should feel or learn by the end.
- audience: who it's for (e.g. people who haven't played yet, xQc fans, players stuck on missions).
- why_now: which trend / stream / moment from this week makes it timely.
- unique_vs_competitors: what this gives that this week's top GTA 6 videos (playbook) don't.
- structure: 4-8 beats in order, like acts of a story: name, purpose (hook, setup, escalation, twist, climax,
  payoff, outro...), must_show (the concrete footage the beat needs: "a full police chase ending in a crash",
  "xQc's first reaction to the map") and seconds. Total about {mins} minutes. Every beat must be deliverable
  from the library and digests below; don't invent footage that doesn't exist.
- title_options: 3 titles (under 60 chars, specific, no clickbait cliches like "losing it", "streamers react",
  "insane", "built different", "no chill"). thumbnail_idea: the frame + 2-4 words.
Hard rules: every channel a DIFFERENT format and idea; max ONE compilation; if STORY ARC pieces exist, at least
one stream_story built on them; channels must not repeat their recent titles. Never build a video around sexual
content (strip clubs, sex scenes, nudity, explicit lyrics): YouTube age-restricts and demonetizes it."""

CAST = """You are the editor who casts footage for a concept that's already decided. Turn the concept into the
final plan: walk through its beats in order and, for each beat, pick the library piece(s) that actually show
what the beat needs (read the summaries), with tight in/out. Several pieces per beat are fine; a beat the library
can't deliver is dropped, never filled with an unrelated clip. Pick the best of the concept's title options (or
improve it) and its thumbnail idea. chapter = the beat name (or a sharper chapter title).
Plan rules (same as the showrunner's):
""" + "{brief}"


class PlanScores(BaseModel):
    hook: int
    title_thumbnail: int
    pacing: int
    story: int
    narration: int
    variety: int


class Review(BaseModel):
    scores: PlanScores
    overall: int
    issues: List[str]
    plan: Plan


CRITIC = """You are the toughest YouTube retention strategist in gaming. You review a planned long GTA 6 video
BEFORE it is made: its packaging (title + thumbnail text), the cold open, the order of the moments, the
narration lines, and how it will hold viewers to the end. Score each 0-100 (hook, title_thumbnail, pacing,
story, narration, variety) and give an overall 0-100 predicted performance versus other GTA 6 videos this week.
List the concrete problems (max 8). Then return the IMPROVED plan: fix every problem you listed. You may reorder,
drop weak items, swap in better library moments that are not used by other plans, tighten in/out, rewrite the
narration, hook, title and thumbnail text. Keep the same account_id. Keep the rules of the original brief:
""" + "{brief}"


class Zoom(BaseModel):
    t: float
    dur: float
    target: Literal["face", "center"]
    scale: float


class Popup(BaseModel):
    t: float
    dur: float
    text: str


class Hit(BaseModel):
    t: float
    kind: Literal["boom", "impact", "ding", "whoosh", "riser", "scratch", "bass", "buzzer"]


class ItemEdit(BaseModel):
    segment_id: int
    captions: bool
    zooms: List[Zoom]
    popups: List[Popup]
    sfx: List[Hit]
    music: Literal["none", "hype", "chill"]


class Box(BaseModel):
    x: float
    y: float
    w: float
    h: float


class Overlays(BaseModel):
    has_facecam: bool
    facecam: Box
    stream_overlays: List[Box]


OVERLAYS = """You look at frames from a Twitch/YouTube stream of GTA 6 for a video editor. Return, as boxes in
0-1 coordinates of the frame (x, y = top-left corner, w, h = size):
- facecam: the streamer's webcam (the real camera image of the person). has_facecam false if there is none
  (then return any box).
- stream_overlays: everything the STREAMER added on top of the game that a clean edit should hide: chat boxes,
  alert/notification popups, follower/sub goal bars, donation tickers, social handles, sponsor logos, emote
  walls, music widgets. Pad each box a little. Do NOT include the facecam itself, and NEVER the game's own UI
  (minimap, wanted stars, money, health, mission text, game subtitles). Empty list if there are none.
The frames are from the same clip; overlays usually stay in the same place."""


class QAIssue(BaseModel):
    t: float
    problem: str
    severity: Literal["blocker", "minor"]
    remove_moment: bool


class QAReport(BaseModel):
    score: int
    summary: str
    issues: List[QAIssue]


QA = """You are the final quality check of a GTA 6 YouTube channel before a long video is published. You see
frames sampled through the FINISHED video (timestamp under each) and audio measurements. Check:
- nudity or sexual content (YouTube age-restriction): blocker, remove that moment
- NOT a problem (never flag): the streamer's chat, alerts, donation or goal widgets, social handles and other
  stream overlays (they stay on purpose), our credit label, lower-thirds and title cards, the facecam, game HUD
  and game subtitles
- black, frozen, corrupted, letterboxed or very low quality frames; menus, loading screens, desktop: blocker
- text that is cut off, overlaps other text, covers faces or the action, or is too big: minor (blocker if bad)
- a moment that doesn't look like GTA 6 gameplay, or that is visually identical to another moment: blocker
- audio: long silences, clipping, very quiet or very loud parts (from the measurements): minor
Then score the whole video 0-100 as a viewer would (clear, varied, good-looking, worth watching).
For every blocker inside a moment set remove_moment = true (the editor will cut that moment and re-render).
Only report real problems you can see; t = the frame's timestamp in SECONDS (the number after "t=")."""


class EditPlan(BaseModel):
    cold_open_music: Literal["hype", "chill", "none"]
    items: List[ItemEdit]


DOCTOR = """You are the head writer of a top GTA 6 YouTube channel. The showrunner planned today's video; your job
is to make every word sound like a real, funny, sharp creator, never like AI or a corporate narrator. Viewers
get context from the on-screen title cards ("card") and the streamers' own voices. Spoken narration (an AI voice)
is the LAST resort: remove it ("") wherever the card and the footage already work; keep it only where the
video can't be followed without it (explaining a system, bridging a time jump). In a compilation every item's
narration should be "". The cards are your main weapon: short (max 8 words), funny, specific, never spoilers.

What great narration does (study the playbook below, it comes from this week's top GTA 6 videos):
- The cold open is 2-3 short punchy lines that drop us INTO the best thing and promise more. No "welcome back",
  no "in today's video", no "let's dive in", no rhetorical "Have you ever...".
- Each lead-in is short and has attitude: a joke, an opinion, a setup that makes the payoff land harder. Use the
  streamer's name, specific details from the moment summary, callbacks to earlier moments, and re-hooks
  ("and somehow that's not even the dumbest thing he did today").
- Let moments breathe: if a moment is funnier with no setup, set its narration to "" (empty). Same for the hook
  and outro: keep them as short card text (max 8 words).
- Spoken rhythm: contractions, short sentences, fragments are fine, vary length. Write numbers as words when
  spoken. No lists, no colons, no em dashes, no hype adjectives (insane, crazy, epic, wild), no "absolutely".
- Voiceover items explain or tell the story with specific facts from the summaries; never invent game facts.
- Outro: one line that lands the video (a callback or a joke) + a quick, human subscribe ask.
You may also sharpen the title (under 60 chars, specific, curiosity without lying) and thumbnail text (2-4
words). Keep everything else (items, order, in/out, segment ids, account_id, format) exactly the same.

Copy rules:
""" + COPY_RULES

EDITOR = """You are the video editor of a top GTA 6 streamer-compilation YouTube channel. For each item of the
video you get the moment's summary, the exact words spoken with timestamps (seconds in the source file), the
loudest seconds and whether there's a facecam. Decide the edit so it feels hand-made and high-energy without
being spammy:
- captions: GTA 6 shows its OWN subtitles for game dialogue (cutscenes, NPCs, phone calls). Only caption the
  STREAMER's own words (reactions, jokes) and only when they carry the moment. false when the words are mostly
  game dialogue, cutscene lines, mumbling, or not English/Hinglish. When in doubt: false.
- zooms: target "face" = the streamer's facecam pops out bigger for their best reaction (only if there is a
  facecam; 0-2 per item, at the exact second the reaction starts, dur 1-3 s). target "center" = a punch-in on
  the action, only for a big visual reveal (0-1 per item, most items 0). Never during the setup.
- popups: 0-2 big meme texts (max 5 words) at the payoff that ADD a joke or the punchline, never repeat the
  captions. Most items need 0 or 1.
- sfx: 0-3 hits timed to the frame (real sound effects): "impact" or "boom" on a big payoff/crash/shock,
  "bass" on a punchline, "scratch" (record scratch) right when something goes wrong or awkward, "buzzer" on a
  fail, "ding" on a clever/correct thing, "riser" 1-2 s before a reveal, "whoosh" on a fast move. Less is more.
- music: "none" for moments (the streamer's audio is the star), "chill" or "hype" under voiceover items.
- cold_open_music: the bed under the cold open (usually "hype").
All times are seconds in the SOURCE FILE and must lie inside the item's in/out window."""


# ---------------------------------------------------------------- the Director
class Director:
    def __init__(self, mgr):
        self.mgr = mgr
        self.busy = None              # what the worker is doing right now (panel)
        self._wake = asyncio.Event()

    def cfg(self):
        return db.settings()

    def on(self):
        # also off while an Editor job runs (it gets the machine); picks up again right after
        return bool(self.cfg().get("dir_enabled", True)) and not db.editor_busy()

    def poke(self):
        on_loop(self._wake.set)     # routes call this from worker threads

    async def run(self):
        # anything cut off by a restart goes back in the queue
        db.update("dsegments", {"status": {"$in": ["analyzing"]}}, status="new")
        db.update("dsegments", {"status": "cutting"}, status="failed", error="interrupted by a restart")
        db.update("dlinks", {"status": "scanning"}, status="new")
        db.update("dvideos", {"status": {"$in": ["voicing", "rendering"]}}, status="planned")
        db.update("dvideos", {"status": "posting"}, status="ready")
        await asyncio.sleep(20)
        from .render import fetch_openverse_sfx
        spawn(asyncio.to_thread(fetch_openverse_sfx))     # grow the SFX pack once at start
        await asyncio.gather(self._collect_loop(), self._work_loop(), self._daily_loop())

    # ------------------------------------------------------------ collect
    async def _collect_loop(self):
        last_yt = 0
        while True:
            if self.on():
                for fn in (self.collect_live, self.collect_twitch):
                    try:
                        await fn()
                    except Exception as e:
                        log(f"director: {fn.__name__} failed: {e}", "warn")
                if _now() - last_yt > 2 * 3600:
                    last_yt = _now()
                    try:
                        await asyncio.to_thread(self.collect_youtube)
                    except Exception as e:
                        log(f"director: YouTube discovery failed: {e}", "warn")
                try:
                    await asyncio.to_thread(self.cleanup)
                except Exception as e:
                    log(f"director: cleanup failed: {e}", "warn")
                self.poke()
            await asyncio.sleep(15 * 60)

    async def collect_live(self):
        """Our own live clips that scored well: already transcribed, judged and scored."""
        cfg = self.cfg()
        rows = db.find("moments", {"status": {"$in": ["review", "approved", "scheduled", "posted"]},
                                   "created_at": {"$gt": _now() - 72 * 3600}, "clip_path": {"$ne": None}},
                       fields=["channel", "title", "judge", "virality", "clip_path", "stream_title", "game",
                               "category_guess", "created_at", "trigger"])
        n = 0
        for m in rows:
            key = f"live:{m['id']}"
            if m.get("trigger") == "director" or db.exists("dsegments", {"key": key}):
                continue
            raw = Path(m["clip_path"] or "")
            j = db.jl(m.get("judge"), {}) or {}
            v = db.jl(m.get("virality"), {}) or {}
            gta = GTA6.search(f"{m.get('game') or ''} {m.get('stream_title') or ''} {m.get('title') or ''}")
            score = int(v.get("virality_score") or round(float(j.get("confidence") or 0) * 60))
            if not raw.exists() or not gta or score < int(cfg.get("dir_min_segment_score", 45)):
                continue
            login = m["channel"]
            sid = db.insert("dsegments", dict(FIELDS["dsegments"], key=key, source="live",
                                              platform="youtube" if login.startswith("yt-") else "twitch",
                                              login=login.removeprefix("yt-"), channel=login.removeprefix("yt-"),
                                              url=self._channel_url(login), title=m.get("title"),
                                              status="new", short_moment_id=m["id"],
                                              created_at=m["created_at"], updated_at=_now()))
            _upd("dsegments", sid, path=str(_link_file(raw, SEG_DIR / f"{sid}.mp4")))
            n += 1
        if n:
            log(f"director: {n} good live clips added to the library")

    def _channel_url(self, login):
        ch = db.find_one("channels", {"login": login}) or {}
        return ch.get("url") or (f"https://twitch.tv/{login}" if not login.startswith("yt-") else None)

    async def collect_twitch(self):
        """Most-viewed GTA 6 clips on Twitch (48 h): viewers already picked the moments."""
        helix = self.mgr.helix
        if not helix.enabled:
            return
        cfg = self.cfg()
        gid = await helix.game_id(GAME)
        if not gid:
            return
        since = datetime.fromtimestamp(_now() - 48 * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        clips = await helix.get("clips", {"game_id": gid, "started_at": since, "first": 100})
        langs = [l[:2] for l in (cfg.get("auto_languages") or [])]
        watched = {c["login"] for c in db.find("channels", fields=["login"])}
        n = 0
        for c in clips:
            login = re.sub(r"[^a-z0-9_]", "", c["broadcaster_name"].lower()) or c["broadcaster_id"]
            if c["view_count"] < int(cfg.get("dir_twitch_min_views", 1500)) and login not in watched:
                continue
            if langs and (c.get("language") or "")[:2] not in langs and login not in watched:
                continue
            key = f"twclip:{c['id']}"
            if db.exists("dsegments", {"key": key}):
                continue
            db.insert("dsegments", dict(FIELDS["dsegments"], key=key, source="twitch_clip", platform="twitch",
                                        login=login, channel=c["broadcaster_name"], url=c["url"], title=c["title"],
                                        views=c["view_count"], vod_id=c.get("vod_id") or None,
                                        vod_offset=c.get("vod_offset"), clip_dur=c.get("duration"),
                                        broadcaster_id=c.get("broadcaster_id"), clip_at=c.get("created_at"),
                                        created_at=_now(), updated_at=_now()))
            n += 1
            if n >= 30:
                break
        self._save_trends("twitch", [(c["view_count"], c["title"], c["broadcaster_name"]) for c in clips[:40]])
        # past broadcasts of your watched Twitch streamers who played GTA 6: watched (scanned) like YouTube streams
        gta_logins = {m["channel"] for m in db.find("moments", {"created_at": {"$gt": _now() - 72 * 3600},
                                                                "game": {"$regex": "Grand Theft Auto VI|GTA 6"}},
                                                    fields=["channel"]) if not m["channel"].startswith("yt-")}
        for lg in sorted(gta_logins & watched):
            try:
                uid = await helix.user_id(lg)
                vods = await helix.get("videos", {"user_id": uid, "type": "archive", "first": 2}) if uid else []
            except Exception as e:
                log(f"director: {lg} VOD list failed: {e}", "warn")
                continue
            for v in vods:
                dur = sum(int(x) * {"h": 3600, "m": 60, "s": 1}[u] for x, u in re.findall(r"(\d+)([hms])", v.get("duration") or ""))
                made = datetime.fromisoformat(v["created_at"].replace("Z", "+00:00")).timestamp()
                if dur < 3600 or made < _now() - 72 * 3600 or (lg in self.mgr.live and made + dur > _now() - 600):
                    continue                     # too short/old, or still live (the live recorder has that)
                self._add_link(v["url"], "creator", {"id": f"tw{v['id']}", "title": v["title"], "channel": v["user_name"],
                                                     "view_count": v.get("view_count"), "duration": dur}, lg)
        if n:
            log(f"director: {n} top Twitch GTA 6 clips queued for analysis")

    def collect_youtube(self):
        """Your YouTube creators' past streams + long GTA 6 gameplay from search (to scan) + trend titles."""
        found = 0
        for ch in db.find("channels", {"login": {"$regex": "^yt-"}, "enabled": 1}, fields=["login", "url"]):
            if not ch.get("url"):
                continue
            try:
                out = _ytdlp(["--flat-playlist", "--playlist-end", "4", "-j", "--extractor-args",
                              "youtubetab:approximate_date", ch["url"].rstrip("/") + "/streams"], timeout=120)
            except Exception as e:
                log(f"director: {ch['login']} streams list failed: {e}", "warn")
                continue
            for line in out.splitlines():
                e = json.loads(line)
                ts = e.get("timestamp") or 0
                if e.get("live_status") in ("is_live", "is_upcoming") or (e.get("duration") or 0) < 900:
                    continue
                if ts and ts < _now() - 72 * 3600:
                    continue
                found += self._add_link(f"https://www.youtube.com/watch?v={e['id']}", "creator", e, ch["login"])
        # search: trends (titles + views) and long gameplay to scan
        try:
            out = _ytdlp(["--flat-playlist", "--playlist-end", "40", "-j",
                          "https://www.youtube.com/results?search_query=GTA+6&sp=EgQIAxAB"], timeout=120)
            es = [json.loads(l) for l in out.splitlines() if l.strip()]
        except Exception as e:
            log(f"director: YouTube search failed: {e}", "warn")
            es = []
        es.sort(key=lambda e: -(e.get("view_count") or 0))
        self._save_trends("youtube", [(e.get("view_count") or 0, e.get("title"), e.get("channel")) for e in es[:30]])
        for e in es:
            t = e.get("title") or ""
            if ((e.get("duration") or 0) >= 2400 and GTA6.search(t) and GAMEPLAY.search(t)
                    and not NEWSY.search(f"{t} {e.get('channel') or ''}")):
                found += self._add_link(f"https://www.youtube.com/watch?v={e['id']}", "search", e)
        if found:
            log(f"director: {found} YouTube streams/gameplay videos queued to scan")

    def _add_link(self, url, origin, e=None, login=None):
        e = e or {}
        key = f"yt:{e['id']}" if e.get("id") else f"url:{url}"
        if db.exists("dlinks", {"key": key}):
            return 0
        db.insert("dlinks", dict(FIELDS["dlinks"], key=key, url=url, origin=origin,
                                 platform="youtube" if _is_yt(url) else "twitch", title=e.get("title"),
                                 channel=e.get("channel") or (login or "").removeprefix("yt-"), login=login,
                                 views=e.get("view_count") or 0, duration=e.get("duration") or 0,
                                 created_at=_now(), updated_at=_now()))
        return 1

    def add_manual(self, url):
        url = url.strip()
        if not re.match(r"https?://", url):
            raise ValueError("paste a full link (https://...)")
        if _is_twitch_clip(url):
            key = f"url:{url}"
            if db.exists("dsegments", {"key": key}):
                raise ValueError("already in the library")
            m = re.search(r"(?:clips\.twitch\.tv/|twitch\.tv/([^/]+)/clip/)", url)
            login = (m.group(1) if m and m.group(1) else "") or "twitch"
            sid = db.insert("dsegments", dict(FIELDS["dsegments"], key=key, source="manual", platform="twitch",
                                              login=login.lower(), channel=login, url=url, created_at=_now(),
                                              updated_at=_now()))
            self.poke()
            return {"segment": sid}
        if not self._add_link(url, "manual"):
            raise ValueError("this link was already added")
        self.poke()
        return {"ok": True}

    def _save_trends(self, src, rows):
        db.col("dtrends").replace_one({"_id": src}, {"_id": src, "ts": _now(), "rows": rows}, upsert=True)

    def trends_text(self):
        out = []
        for d in db.col("dtrends").find():
            out.append(f"Top {'Twitch clips' if d['_id'] == 'twitch' else 'YouTube videos this week'} for GTA 6:")
            out += [f"  {int(v or 0):>9,} views  {t}  ({c})" for v, t, c in d.get("rows", [])[:25]]
        return "\n".join(out) or "(no trend data yet)"

    # ------------------------------------------------------------ worker
    async def _work_loop(self):
        while True:
            did = False
            if self.on():
                try:
                    did = await self._next_job()
                except Exception as e:
                    log(f"director: job failed: {e}", "error")
                finally:
                    self.busy = None
            if not did:
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), 30)
                except asyncio.TimeoutError:
                    pass

    async def _next_job(self):
        v = db.find_one("dvideos", {"status": "planned"}, sort=[("id", 1)])
        if v:
            with costs.ref("dvideo", v["id"]):
                await self.make(v["id"])
            return True
        link = (db.find_one("dlinks", {"status": "new", "priority": 1}, sort=[("id", 1)])
                or db.find_one("dlinks", {"status": "new", "origin": "manual"}, sort=[("id", 1)]))
        if not link and self._scans_today() < int(self.cfg().get("dir_youtube_scans_per_day", 4)):
            for origin in ("creator", "search"):
                link = db.find_one("dlinks", {"status": "new", "origin": origin},
                                   sort=[("views", -1)] if origin == "search" else [("id", -1)])
                if link:
                    break
        seg = db.find_one("dsegments", {"status": "new"}, sort=[("views", -1), ("id", -1)])
        # "Watch now" first, then new library pieces (cheap), then long scans
        if link and link.get("priority"):
            await self.scan(link["id"])
            return True
        if seg:
            await self.analyze(seg["id"])
            return True
        if link:
            await self.scan(link["id"])
            return True
        return False

    def _scans_today(self):
        day0 = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        return db.count("dlinks", {"origin": {"$ne": "manual"}, "status": {"$in": ["done", "scanning", "failed"]},
                                   "updated_at": {"$gt": day0}})

    async def _transcribe(self, path, channel=None):
        """Shares the live pipeline's GPU slot. Your YouTube creators ("yt-..." in Channels) get their speech
        language from Settings; everything else is auto-detected."""
        async with self.mgr.pipeline.gpu:
            return await asyncio.to_thread(transcribe, path, self.cfg(), speech_language(channel or "", self.cfg()))

    @staticmethod
    def _creator(seg):
        login = f"yt-{seg.get('login')}"
        return login if seg.get("platform") == "youtube" and db.exists("channels", {"login": login}) else None

    # ------------------------------------------------------------ scan (long video / VOD -> segments)
    async def scan(self, lid):
        link = db.find_one("dlinks", {"id": lid})
        _upd("dlinks", lid, status="scanning", error=None, started_at=_now(), stage="Reading video info", progress=0, priority=0)
        self.busy = f"Watching {link.get('title') or link['url']}"
        work = SRC_DIR / str(lid)
        work.mkdir(parents=True, exist_ok=True)
        try:
            n = await self._scan(link, work)
            started = (db.find_one("dlinks", {"id": lid}) or {}).get("started_at") or _now()
            _upd("dlinks", lid, status="done", found=n, stage=f"Done: {n} moments", progress=100, eta=0,
                 took=round(_now() - started))
            log(f"director: watched {link.get('title') or link['url']}: {n} moments")
        except Exception as e:
            _upd("dlinks", lid, status="failed", error=str(e)[-500:], eta=0)
            log(f"director: scan failed ({link['url']}): {e}", "warn")
        finally:
            shutil.rmtree(work, ignore_errors=True)
            publish("director", None)

    def _stage(self, lid, stage, progress, eta=None):
        _upd("dlinks", lid, stage=stage, progress=int(progress), eta=int(eta) if eta is not None else None)
        publish("director", None)

    async def _scan(self, link, work):
        lid, yt, cfg = link["id"], _is_yt(link["url"]), self.cfg()
        meta = json.loads(await asyncio.to_thread(_ytdlp, ["-J", link["url"]], yt, 180))
        if meta.get("is_live") or meta.get("live_status") == "is_live":
            raise RuntimeError("still live: the live recorder handles it; it's watched after the stream ends")
        title, chan = meta.get("title") or "", meta.get("channel") or meta.get("uploader") or ""
        if link["origin"] == "search" and not GTA6.search(f"{title} {meta.get('description') or ''}"[:3000]):
            raise RuntimeError("not GTA 6")
        dur = float(meta.get("duration") or 0)
        budget = int(float(cfg.get("dir_scan_hours", 4)) * 6)          # 10-minute chunks we transcribe
        _upd("dlinks", lid, title=title, channel=chan, duration=dur, views=meta.get("view_count") or 0,
             thumb_url=meta.get("thumbnail"))
        # 1) audio only (parallel fragments: fast even for 20 h VODs)
        self._stage(lid, "Downloading audio", 3)
        await asyncio.to_thread(_ytdlp, ["-N", "8", "-f", "ba[ext=m4a]/ba/b", "-o", str(work / "audio.%(ext)s"),
                                         link["url"]], yt, 3600)
        audio = next(work.glob("audio.*"))
        # 2) loudness of the whole thing -> transcribe the most active stretches (not just the first hours,
        #    which on launch day are often waiting / pre-show)
        self._stage(lid, "Finding the active parts", 8)
        loud = await asyncio.to_thread(self._loudness, audio)
        n_chunks = max(1, int((dur or len(loud) * 10) // 600) + 1)
        if n_chunks <= budget:
            chunks = list(range(n_chunks))
        else:
            score = {}
            for c in range(n_chunks):
                vals = sorted((v for t, v in loud if c * 600 <= t < (c + 1) * 600), reverse=True)[:15]
                score[c] = sum(vals) / len(vals) if vals else -99
            chunks = sorted(sorted(score, key=lambda c: -score[c])[:budget])
        lines, t0 = [], _now()
        for i, c in enumerate(chunks):
            left = (_now() - t0) / i * (len(chunks) - i) if i else len(chunks) * 25
            self._stage(lid, f"Transcribing {i + 1}/{len(chunks)} (at {longform.ts(c * 600)})",
                        10 + 60 * i / len(chunks), left + 120)
            chunk = work / f"c{c}.wav"
            await asyncio.to_thread(run, [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", str(c * 600), "-t", "600",
                                          "-i", str(audio), "-ac", "1", "-ar", "16000", str(chunk)])
            tx = await self._transcribe(chunk, link.get("login"))
            lines.append(f"--- {longform.ts(c * 600)} to {longform.ts(c * 600 + 600)} ---")
            lines += [f"[{longform.ts(c * 600 + s['s'])}] {s['text']}" for s in tx["segments"]]
            chunk.unlink(missing_ok=True)
        top = sorted(loud, key=lambda x: -x[1])[:30]
        n_want = max(4, min(14, len(chunks) // 2 + 3))
        self._stage(lid, "AI is watching the transcript", 72, 90)
        text = (f"Video: {title}\nChannel: {chan}\nLength: {longform.ts(dur)} (only the most active parts are "
                f"transcribed below)\n\nLOUDEST 10-second stretches (start, dBFS): "
                f"{', '.join(f'{longform.ts(t)} {v:.0f}' for t, v in sorted(top))}\n\nTRANSCRIPT:\n"
                + "\n".join(lines)[:180000])
        resp = await asyncio.to_thread(ask, SCOUT.format(n=n_want), [{"type": "text", "text": text}], Scout, cfg)
        _upd("dlinks", lid, digest=resp.parsed_output.digest)
        moments = [m for m in resp.parsed_output.moments if 0 <= m.start < m.end <= (dur or 1e9) + 5][:n_want]
        arcs = [x for x in resp.parsed_output.arcs if 0 <= x.start < x.end <= (dur or 1e9) + 5 and 150 <= x.end - x.start <= 600][:3]
        pieces = [("moment", m.start, m.end, m.why) for m in moments] + \
                 [("arc", x.start, x.end, f"STORY ARC: {x.title}. {x.beats}") for x in arcs]
        if not pieces:
            return 0
        # 3) video for just those moments
        login = (link.get("login") or re.sub(r"[^a-z0-9_]", "", chan.lower())).removeprefix("yt-")
        src, full = None, None
        if not yt:
            self._stage(lid, "Opening the stream", 78)
            src = (await asyncio.to_thread(_ytdlp, ["-g", "-f", "best[height<=1080]/best", link["url"]], False, 120)).split()[0]
        elif dur and dur <= 6 * 3600:
            self._stage(lid, "Downloading video", 78, 120)
            await asyncio.to_thread(_ytdlp, ["-N", "8", "-f", "bv*[height<=1080][vcodec^=avc1]+ba/bv*[height<=1080]+ba/b[height<=1080]/b",
                                             "--merge-output-format", "mp4", "-o", str(work / "full.%(ext)s"), link["url"]],
                                    True, 7200)
            full = next(p for p in work.glob("full.*") if p.suffix in (".mp4", ".mkv", ".webm"))
        n = 0
        for i, (kind, m_start, m_end, why) in enumerate(pieces):
            self._stage(lid, f"Cutting {'story arc' if kind == 'arc' else 'moment'} {i + 1}/{len(pieces)}",
                        82 + 17 * i / len(pieces), (len(pieces) - i) * 20)
            pad = 3 if kind == "arc" else 8
            a, b = max(0.0, m_start - pad), m_end + pad
            key = f"{link['key']}@{int(m_start)}" + ("-arc" if kind == "arc" else "")
            if db.exists("dsegments", {"key": key}):
                continue
            sid = db.insert("dsegments", dict(FIELDS["dsegments"], key=key, kind=kind,
                                              source="youtube" if yt else "twitch_vod",
                                              platform="youtube" if yt else "twitch", login=login, channel=chan,
                                              url=link["url"] + (f"&t={int(m_start)}" if yt else f"?t={int(m_start)}s"),
                                              title=title, views=link.get("views") or meta.get("view_count") or 0,
                                              summary=why, link_id=lid, status="cutting",
                                              created_at=_now(), updated_at=_now()))
            out = SEG_DIR / f"{sid}.mp4"
            try:
                if full or src:          # local file, or seek straight into the Twitch HLS (only those segments load)
                    await asyncio.to_thread(run, [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{a:.2f}",
                                                  "-i", str(full or src), "-t", f"{b - a:.2f}", "-map", "0:v:0", "-map", "0:a:0?",
                                                  "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart",
                                                  str(out)], None, 900)
                else:                    # very long YouTube video: just this section
                    await asyncio.to_thread(_ytdlp, ["-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "--download-sections",
                                                     f"*{a:.0f}-{b:.0f}", "--merge-output-format", "mp4", "--force-overwrites",
                                                     "-o", str(out), link["url"]], True, 1800)
                _upd("dsegments", sid, path=str(out), status="new")
                n += 1
            except Exception as e:
                _upd("dsegments", sid, status="failed", error=str(e)[-300:])
        self.poke()
        return n

    @staticmethod
    def _loudness(path):
        """(second, dBFS) every 10 s over the whole file, streamed (constant memory even for 20 h)."""
        import numpy as np
        rate, win = 4000, 40000
        p = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", str(rate),
                              "-f", "s16le", "pipe:1"], stdout=subprocess.PIPE)
        out, t = [], 0
        while True:
            buf = p.stdout.read(win * 2)
            if not buf:
                break
            a = np.frombuffer(buf, dtype=np.int16).astype(np.float32) / 32768.0
            out.append((t, float(20 * np.log10(np.sqrt(np.mean(a * a)) + 1e-9))))
            t += 10
        p.wait()
        return out

    # ------------------------------------------------------------ analyze one library piece
    async def analyze(self, sid):
        seg = db.find_one("dsegments", {"id": sid})
        cfg = self.cfg()
        self.busy = f"Analysing {seg.get('channel')}: {seg.get('title') or seg.get('url')}"
        _upd("dsegments", sid, status="analyzing")
        try:
            path = Path(seg["path"]) if seg.get("path") else None
            if not path or not path.exists():
                path = SEG_DIR / f"{sid}.mp4"
                await asyncio.to_thread(_ytdlp, ["-f", "best[height<=1080]/best", "--force-overwrites", "-o", str(path),
                                                 seg["url"]], _is_yt(seg["url"]), 600)
                _upd("dsegments", sid, path=str(path))
            info = await asyncio.to_thread(probe, path)
            dur = info["duration"]
            if dur < 5:
                raise RuntimeError("too short")
            if seg["source"] == "twitch_clip" and dur < 25 and not seg.get("extended"):
                # viewer clips are often 10-20 s: take the moment again from the VOD with setup + aftermath
                longer = await self._extend_from_vod(seg, dur)
                if longer:
                    _upd("dsegments", sid, path=str(longer), extended=True)
                    seg = db.find_one("dsegments", {"id": sid})
                    path = longer
                    dur = (await asyncio.to_thread(probe, path))["duration"]
                    log(f"director: #{sid} {seg.get('channel')}: short viewer clip, took the full moment from the VOD ({dur:.0f}s)")
            tx = await self._transcribe(path, self._creator(seg))
            rows = await asyncio.to_thread(timeline, path, tx.get("words", []), [], 0)
            fr = []
            for i, f in enumerate((0.12, 0.4, 0.68, 0.9)):
                fr.append((f * dur, await asyncio.to_thread(frame, path, f * dur, SEG_DIR / f"{sid}_f{i}.jpg")))
            arc_note = ("THIS IS A STORY ARC (a whole mission/chase/sequence for a long video): in_t/out_t should keep the "
                        "whole story (just trim dead air at the very start and end), and score it as a story chapter "
                        "(is it gripping start to finish?), not as a single moment. short_worthy = false.\n"
                        if seg.get("kind") == "arc" else "")
            text = (arc_note + f"Creator: {seg.get('channel')} ({seg.get('platform')})\nSource title: {seg.get('title') or '?'}\n"
                    f"Views: {seg.get('views') or '?'}\nLength: {dur:.1f}s\n"
                    + (f"Scout note: {seg['summary']}\n" if seg.get("summary") else "")
                    + f"\nTRANSCRIPT ({tx.get('language')}):\n"
                    + ("\n".join(f"[{s['s']:6.1f}-{s['e']:6.1f}] {s['text']}" for s in tx["segments"]) or "(no speech)")
                    + "\n\nPER-SECOND TIMELINE (loudness dBFS, motion, scene cut, words):\n"
                    + timeline_text(rows, every=2)
                    + f"\n\nFrames above are at: {', '.join(f'{t:.0f}s' for t, _ in fr)}.")
            resp = await asyncio.to_thread(ask, ANALYST, [_img(p) for _, p in fr] + [{"type": "text", "text": text}],
                                           Analysis, cfg)
            for _, p in fr:
                p.unlink(missing_ok=True)
            a = resp.parsed_output.model_dump()
            a_in = max(0.0, min(a["in_t"], dur - 3))
            a_out = min(dur, max(a["out_t"], a_in + 5))
            thumb_t = min(max(a["thumb_t"], 0), dur - 0.2)
            thumb = await asyncio.to_thread(frame, path, thumb_t, SEG_DIR / f"{sid}.jpg", 480)
            langs = [l[:2] for l in (cfg.get("auto_languages") or [])]
            if not a["payoff_complete"] and a["is_gta6"] and seg["source"] == "twitch_clip" and not seg.get("extended"):
                longer = await self._extend_from_vod(seg, dur)
                if longer:                       # analyse again with the extra footage
                    _upd("dsegments", sid, status="new", path=str(longer), extended=True)
                    log(f"director: #{sid} {seg.get('channel')}: clip ended before the payoff, took 25 s more from the VOD")
                    return
            why = (None if a["is_gta6"] else "not GTA 6 gameplay") or \
                  (None if a["payoff_complete"] else "the clip ends before the payoff") or \
                  ("nudity (YouTube would age-restrict it)" if a["nudity"] else None) or \
                  (f"speech is {a['language']}" if langs and a["language"] not in langs + ["none", ""] else None) or \
                  (f"score {a['score']} below {cfg.get('dir_min_segment_score', 45)}"
                   if a["score"] < int(cfg.get("dir_min_segment_score", 45)) else None)
            _upd("dsegments", sid, status="rejected" if why else "ready", error=why, duration=dur, summary=a["summary"],
                 category=a["category"], score=int(a["score"]), in_t=round(a_in, 2), out_t=round(a_out, 2),
                 thumb_t=round(thumb_t, 2), quote=a["quote"], topics=a["topics"][:6], language=a["language"],
                 thumb=str(thumb), words=[{"w": w["w"], "s": w["s"], "e": w["e"]} for w in tx.get("words", [])]
                 if a["language"] in ("en", "none", "") else None)
            log(f"director: #{sid} {seg.get('channel')}: {a['score']} {a['category']} - {a['summary'][:90]}"
                + (f" (dropped: {why})" if why else ""))
            if (not why and a["short_worthy"] and cfg.get("dir_make_shorts", True) and seg["source"] != "live"
                    and a["score"] >= int(cfg.get("dir_short_min_score", 62))):
                await self.to_shorts(sid, path, a, dur)
        except Exception as e:
            _upd("dsegments", sid, status="failed", error=str(e)[-400:])
            log(f"director: analysis #{sid} failed: {e}", "warn")
        publish("director", None)

    async def _extend_from_vod(self, seg, dur):
        """A viewer clip that stops too early: cut the same moment from the stream's VOD with 25 s more after it."""
        helix = self.mgr.helix
        vod_id, off = seg.get("vod_id"), seg.get("vod_offset")
        try:
            if not vod_id and helix and helix.enabled and seg.get("broadcaster_id") and seg.get("clip_at"):
                # the stream was still live when we found the clip; its VOD exists now
                vods = await helix.get("videos", {"user_id": seg["broadcaster_id"], "type": "archive", "first": 3})
                at = datetime.fromisoformat(seg["clip_at"].replace("Z", "+00:00")).timestamp()
                for v in vods:
                    st = datetime.fromisoformat(v["created_at"].replace("Z", "+00:00")).timestamp()
                    if st <= at:
                        vod_id, off = v["id"], at - st - float(seg.get("clip_dur") or dur)
                        break
            if not vod_id or off is None:
                return None
            src = (await asyncio.to_thread(_ytdlp, ["-g", "-f", "best[height<=1080]/best",
                                                    f"https://www.twitch.tv/videos/{vod_id}"], False, 120)).split()[0]
            out = SEG_DIR / f"{seg['id']}_long.mp4"
            a = max(0.0, float(off) - 6)
            await asyncio.to_thread(run, [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{a:.2f}", "-i", src,
                                          "-t", f"{dur + 6 + 25:.2f}", "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                                          "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(out)], None, 600)
            return out if out.exists() and out.stat().st_size > 100000 else None
        except Exception as e:
            log(f"director: VOD extension failed for #{seg['id']}: {e}", "warn")
            return None

    async def to_shorts(self, sid, path, a, dur):
        """A strong standalone moment also becomes a Short through the normal pipeline (judge, render, critic,
        autopilot), competing on score with the live clips."""
        seg = db.find_one("dsegments", {"id": sid})
        login = seg["login"] if seg["platform"] == "twitch" else f"yt-{seg['login']}"
        now = _now()
        mid = db.insert("moments", dict(db.FIELDS["moments"], channel=login, peak_ts=now - dur + (a["in_t"] + a["out_t"]) / 2,
                                        start_ts=now - dur, end_ts=now, score=round(a["score"] / 10, 2),
                                        category_guess=a["category"] if a["category"] in ("funny", "epic", "fail", "rage",
                                                                                          "wholesome", "wtf", "skill") else "other",
                                        signals={"clip_start_ts": now - dur, "director_segment": sid,
                                                 "source_url": seg["url"]},
                                        trigger="director", status="transcribing", stream_title=seg.get("title"),
                                        game="GTA 6", created_at=now, updated_at=now))
        raw = _link_file(path, CLIPS_DIR / str(mid) / "raw.mp4")
        db.update_moment(mid, clip_path=str(raw))
        _upd("dsegments", sid, short_moment_id=mid)
        await self.mgr.pipeline.enqueue(mid)
        log(f"director: #{sid} sent to Shorts as clip #{mid}")

    # ------------------------------------------------------------ daily: plan + post
    def post_time(self, day: str):
        hh, mm = (str(self.cfg().get("dir_post_time") or "14:30").split(":") + ["0"])[:2]
        return datetime.strptime(day, "%Y-%m-%d").replace(hour=int(hh), minute=int(mm), tzinfo=timezone.utc).timestamp()

    async def _daily_loop(self):
        last_stats = 0
        while True:
            try:
                if self.on() and _now() - last_stats > 6 * 3600:
                    last_stats = _now()
                    from . import analytics
                    try:
                        await asyncio.to_thread(analytics.refresh)
                    except Exception as e:
                        log(f"analytics refresh failed: {e}", "warn")
                if self.on():
                    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                    if _now() >= self.post_time(day) - 5 * 3600 and self._needs_plan(day):
                        from . import music, references
                        try:
                            await asyncio.to_thread(references.refresh, self.cfg())
                            await asyncio.to_thread(music.ensure, 24)
                            from .render import fetch_openverse_sfx
                            await asyncio.to_thread(fetch_openverse_sfx)
                            from . import analytics
                            await asyncio.to_thread(analytics.learn, self.cfg())
                        except Exception as e:
                            log(f"director: reference study / music failed: {e}", "warn")
                        await self.plan_day(day)
                    await self.post_due()
            except Exception as e:
                log(f"director: daily step failed: {e}", "error")
            await asyncio.sleep(60)

    def long_accounts(self):
        return [a for a in publisher.accounts(enabled_only=True) if a["platform"] == "youtube"]

    def _needs_plan(self, day):
        have = {v["account_id"] for v in db.find("dvideos", {"day": day}, fields=["account_id"])}
        return any(a["id"] not in have for a in self.long_accounts())

    def library(self):
        return db.find("dsegments", {"status": "ready", "used_by": None, "created_at": {"$gt": _now() - 96 * 3600}},
                       sort=[("score", -1)], limit=140)

    async def plan_day(self, day, replace=False):
        cfg = self.cfg()
        existing = {v["account_id"]: v for v in db.find("dvideos", {"day": day})}
        accs = [a for a in self.long_accounts()
                if a["id"] not in existing or (replace and existing[a["id"]]["status"] not in ("posted", "posting"))]
        if not accs:
            return 0
        if replace:
            for a in accs:
                if a["id"] in existing:
                    self._drop_video(existing[a["id"]]["id"])
        lib = self.library()
        if len(lib) < 8:
            log(f"director: only {len(lib)} ready library moments, need 8+ to plan long videos; trying again later", "warn")
            return 0
        self.busy = "Planning today's long videos"
        mins = int(cfg.get("dir_video_minutes", 10))
        brief = SHOWRUNNER.format(mins=mins)
        segs = {s["id"]: s for s in lib}
        text = ("CHANNELS TO PLAN FOR:\n" + "\n".join(
                    f"- account_id {a['id']}: \"{a['name']}\". Recent titles: "
                    + ("; ".join(v["plan"]["title"] for v in db.find("dvideos", {"account_id": a["id"], "plan": {"$ne": None}},
                                                                     sort=[("id", -1)], limit=12)) or "none")
                for a in accs)
                + f"\n\nWHAT IS TRENDING:\n{self.trends_text()}"
                + f"\n\nPLAYBOOK FROM THIS WEEK'S TOP GTA 6 VIDEOS (copy what works):\n{references_text()}"
                + f"\n\nLEARNINGS FROM OUR OWN POSTED VIDEOS (real views and retention; follow them):\n{analytics_text()}"
                + "\n\nSTREAMS AND VIDEOS WE WATCHED (digests):\n"
                + self.digests_text()
                + f"\n\nLIBRARY ({len(lib)} pieces, best first; 'from source N' = cut from digest N):\n"
                + "\n".join(self._seg_line(s) for s in lib))
        # 1) pre-production: one concept per channel (angle, objective, story beats), all together for variety
        self.busy = "Pre-production: concepts and story structure"
        try:
            cr = await asyncio.to_thread(ask, CONCEPT.replace("{mins}", str(mins)), [{"type": "text", "text": text}],
                                         Concepts, cfg)
            concepts = {c.account_id: c.model_dump() for c in cr.parsed_output.concepts}
        except Exception as e:
            log(f"director: concept stage failed: {e}", "error")
            return 0
        used, made = set(), 0
        for acc in accs:
            concept = concepts.get(acc["id"])
            if not concept or db.exists("dvideos", {"day": day, "account_id": acc["id"]}):
                continue
            # 2) casting: footage picked per beat to deliver the concept
            self.busy = f"Casting footage for {acc['name']}: {concept['angle'][:60]}"
            try:
                pr = await asyncio.to_thread(
                    ask, CAST.replace("{brief}", brief),
                    [{"type": "text", "text": f"CONCEPT (account_id {acc['id']}):\n{json.dumps(concept, ensure_ascii=False)}\n\n"
                                              f"Already used by other channels today (do not use): "
                                              f"{', '.join(map(str, sorted(used))) or 'none'}\n\n{text}"}], Plan, cfg)
                p = pr.parsed_output
            except Exception as e:
                log(f"director: casting failed for {acc['name']}: {e}", "warn")
                continue
            plan = self._clean(p.model_dump(), segs, used)
            plan["account_id"], plan["concept"] = acc["id"], concept
            if len(plan["items"]) < 5:
                log(f"director: {acc['name']}: not enough footage for \"{concept['angle'][:60]}\"", "warn")
                continue
            others = used - {i["segment_id"] for i in plan["items"]}
            review = None
            try:
                crit = brief + "\n\nSegments used by the other channels' plans (do not use): " + \
                       (", ".join(map(str, sorted(others))) or "none")
                rv = await asyncio.to_thread(ask, CRITIC.replace("{brief}", crit) + "\nAlso judge whether the cut delivers "
                                             "its CONCEPT (objective, beats): a plan that drifts into random clips scores low.",
                                             [{"type": "text", "text": f"PLAN:\n{json.dumps(plan, ensure_ascii=False)}\n\n"
                                                                       f"LIBRARY:\n{text.split('LIBRARY', 1)[1]}"}], Review, cfg)
                review = rv.parsed_output.model_dump()
                fixed = self._clean(review.pop("plan"), segs, others)
                if len(fixed["items"]) >= 5:
                    fixed["concept"] = plan.get("concept")
                    plan = fixed
            except Exception as e:
                log(f"director: critic failed, keeping the first plan: {e}", "warn")
            score = int((review or {}).get("overall") or 0)
            if review is not None and score < int(cfg.get("dir_min_video_score", 55)):
                # pre-production revision: the editor re-cuts with the critic's notes, the better version wins
                self.busy = f"Revising {acc['name']} after the critic's notes"
                try:
                    pr = await asyncio.to_thread(
                        ask, CAST.replace("{brief}", brief),
                        [{"type": "text", "text": f"CONCEPT (account_id {acc['id']}):\n{json.dumps(concept, ensure_ascii=False)}\n\n"
                                                  f"YOUR PREVIOUS CUT scored {score}/100. The critic said:\n- "
                                                  + "\n- ".join(review.get("issues") or [])
                                                  + "\nFix every point (you may change the concept's beats if the footage "
                                                    "can't deliver them).\n\nAlready used by other channels today (do not use): "
                                                  + (', '.join(map(str, sorted(used))) or 'none') + f"\n\n{text}"}], Plan, cfg)
                    p2 = self._clean(pr.parsed_output.model_dump(), segs, used)
                    p2["account_id"], p2["concept"] = acc["id"], concept
                    if len(p2["items"]) >= 5:
                        rv2 = await asyncio.to_thread(ask, CRITIC.replace("{brief}", crit),
                                                      [{"type": "text", "text": f"PLAN:\n{json.dumps(p2, ensure_ascii=False)}\n\n"
                                                                                f"LIBRARY:\n{text.split('LIBRARY', 1)[1]}"}], Review, cfg)
                        r2 = rv2.parsed_output.model_dump()
                        s2 = int(r2.get("overall") or 0)
                        log(f"director: {acc['name']} revision: {score} -> {s2}")
                        if s2 > score:
                            fixed = self._clean(r2.pop("plan"), segs, used)
                            plan = fixed if len(fixed["items"]) >= 5 else p2
                            plan["account_id"], plan["concept"] = acc["id"], concept
                            review, score = r2, s2
                except Exception as e:
                    log(f"director: revision failed for {acc['name']}: {e}", "warn")
            used |= {i["segment_id"] for i in plan["items"]}
            bad = review is not None and score < int(cfg.get("dir_min_video_score", 55))
            vid = db.insert("dvideos", dict(FIELDS["dvideos"], day=day, account_id=acc["id"], account_name=acc["name"],
                                            status="rejected" if bad else "planned", plan=plan, review=review, score=score,
                                            error=f"critic predicted {score}, below {cfg.get('dir_min_video_score', 55)}" if bad else None,
                                            created_at=_now(), updated_at=_now()))
            if not bad:
                db.update("dsegments", {"id": {"$in": [i["segment_id"] for i in plan["items"]]}}, used_by=vid)
            made += 1
            log(f"director: planned for {acc['name']}: \"{plan['title']}\" ({len(plan['items'])} moments, critic {score})"
                + (" - below the bar, not made" if bad else ""))
        publish("director", None)
        self.poke()
        return made

    def digests_text(self):
        rows = db.find("dlinks", {"digest": {"$ne": None}, "updated_at": {"$gt": _now() - 96 * 3600}},
                       sort=[("id", -1)], limit=15)
        return "\n\n".join(f"[source {l['id']}] {l.get('channel')}: \"{l.get('title')}\" "
                           f"({longform.ts(l.get('duration') or 0)})\n{l['digest']}" for l in rows) or "(none yet)"

    @staticmethod
    def _seg_line(s):
        return (f"[{s['id']}]" + (f" STORY ARC {s['out_t'] - s['in_t']:.0f}s" if s.get("kind") == "arc" else "")
                + f" {s.get('channel')} ({s.get('platform')})"
                + (f" from source {s['link_id']}" if s.get("link_id") else "")
                + f" score {s['score']} {s.get('category')} "
                f"| in {s['in_t']:.0f}s out {s['out_t']:.0f}s of {s['duration']:.0f}s | views {s.get('views') or '-'} "
                f"| topics: {', '.join(s.get('topics') or [])} | {s.get('summary')}"
                + (f' | quote: "{s["quote"]}"' if s.get("quote") else ""))

    @staticmethod
    def _clean(plan, segs, taken):
        """Keep only library moments that exist and aren't used elsewhere; clamp cuts to the file."""
        items, seen = [], set()
        for it in plan.get("items", []):
            s = segs.get(it["segment_id"])
            if not s or it["segment_id"] in taken or it["segment_id"] in seen:
                continue
            a = max(0.0, min(float(it["in_t"]), s["duration"] - 4))
            b = min(s["duration"], max(float(it["out_t"]), a + 6))
            if b - a < 6:
                continue
            seen.add(it["segment_id"])
            items.append({**it, "in_t": round(a, 2), "out_t": round(b, 2), "mode": it.get("mode") or "moment",
                          "chapter": longform.clean_chapter(it["chapter"]), "narration": str(it["narration"]).strip()})
        plan["items"] = items
        ids = {i["segment_id"] for i in items}
        fl = [f for f in plan.get("hook_flashes", []) if f["segment_id"] in ids][:4]
        if len(fl) < 3:
            fl = [{"segment_id": i["segment_id"], "t": (i["in_t"] + i["out_t"]) / 2} for i in items[-3:]]
        plan["hook_flashes"] = fl
        if plan.get("thumb_segment_id") not in ids:
            best = max(items, key=lambda i: segs[i["segment_id"]]["score"]) if items else None
            if best:
                plan["thumb_segment_id"], plan["thumb_t"] = best["segment_id"], segs[best["segment_id"]]["thumb_t"]
        return plan

    def _drop_video(self, vid):
        db.update("dsegments", {"used_by": vid}, used_by=None)
        v = db.find_one("dvideos", {"id": vid})
        if v:
            shutil.rmtree(VID_DIR / str(vid), ignore_errors=True)
        db.delete("dvideos", {"id": vid})

    # ------------------------------------------------------------ make (voice + render)
    def _vstage(self, vid, stage, progress, eta=None, **kw):
        _upd("dvideos", vid, stage=stage, progress=int(progress), eta=int(eta) if eta is not None else None, **kw)
        publish("director", None)

    async def _prepare_segments(self, vid, segs):
        """Words (timed) + facecam for every segment the video uses (older library pieces don't have them)."""
        from .media import detect_facecam
        from .transcribe import DEVANAGARI, hinglish
        for i, (sid, s) in enumerate(segs.items()):
            upd = {}
            if s.get("words") is None:
                self._vstage(vid, f"Listening to footage {i + 1}/{len(segs)}", 2 + 4 * i / len(segs))
                tx = await self._transcribe(Path(s["path"]), self._creator(s))
                if tx.get("language") == "hi" or any(DEVANAGARI.search(w["w"]) for w in tx.get("words", [])[:100]):
                    tx = await asyncio.to_thread(hinglish, tx, self.cfg(), f"Streamer: {s.get('channel')}. Game: GTA 6.")
                upd["words"] = [{"w": w["w"], "s": w["s"], "e": w["e"]} for w in tx.get("words", [])]
            if s.get("facecam") is None:
                box, kind = await asyncio.to_thread(detect_facecam, Path(s["path"]))
                upd["facecam"] = box if kind == "stacked" and box and "fcx" in box else {}
            if s.get("overlays") is None:
                self._vstage(vid, f"Finding chat boxes and facecam {i + 1}/{len(segs)}", 6)
                upd["overlays"] = await self._find_overlays(Path(s["path"]), s.get("duration") or 30)
            if s.get("rows") is None:
                from .media import timeline
                rows = await asyncio.to_thread(timeline, Path(s["path"]), s.get("words") or upd.get("words") or [], [], 0)
                upd["rows"] = [{"loud": r["loud"], "motion": r["motion"]} for r in rows]
            if upd:
                _upd("dsegments", sid, **upd)
                s.update(upd)

    async def _qa(self, final, dur, bounds, work, context=""):
        """Frames every ~15 s through the finished video + audio levels -> AI reviewer."""
        step = max(10.0, dur / 36)
        imgs, labels = [], []
        tq = 2.0
        while tq < dur - 1 and len(imgs) < 40:
            f = work / f"qa_{int(tq)}.jpg"
            try:
                await asyncio.to_thread(frame, final, tq, f, 640)
                imgs.append(f)
                k = next((kk for a0, a1, kk in bounds if a0 <= tq < a1), None)
                labels.append(f"t={int(tq)} seconds ({longform.ts(tq)})" + (f", moment {k + 1}" if k is not None else ", intro/outro"))
            except Exception:
                pass
            tq += step
        audio = ""
        try:
            r = await asyncio.to_thread(subprocess.run, [FFMPEG, "-hide_banner", "-i", str(final), "-af",
                                                         "ebur128=framelog=quiet,silencedetect=n=-45dB:d=2.5", "-f", "null", "-"],
                                        capture_output=True, text=True, timeout=900)
            lines = [l for l in r.stderr.splitlines() if "silence_start" in l or " I:" in l or "LRA:" in l or "Peak:" in l]
            audio = "\n".join(l.strip() for l in lines[-20:])
        except Exception as e:
            audio = f"(audio check failed: {e})"
        content = []
        for f, lab in zip(imgs, labels):
            content += [_img(f), {"type": "text", "text": lab}]
        content.append({"type": "text", "text": (f"CONTEXT: {context}\n" if context else "")
                        + f"Video length {longform.ts(dur)}. AUDIO MEASUREMENTS:\n{audio or '(none)'}"})
        try:
            r = await asyncio.to_thread(ask, QA, content, QAReport, self.cfg())
            return r.parsed_output.model_dump()
        except Exception as e:
            log(f"director: QA failed to run: {e}", "warn")
            return {"score": 0, "summary": f"QA did not run: {e}", "issues": []}
        finally:
            for f in imgs:
                Path(f).unlink(missing_ok=True)

    async def _find_overlays(self, path, dur):
        frames = []
        for i, f in enumerate((0.3, 0.7)):
            frames.append(await asyncio.to_thread(frame, path, f * dur, path.with_name(f"{path.stem}_ov{i}.jpg"), 1280))
        try:
            r = await asyncio.to_thread(ask, OVERLAYS, [_img(p) for p in frames] + [{"type": "text", "text": "Find the boxes."}],
                                        Overlays, self.cfg())
            o = r.parsed_output.model_dump()
            ok = lambda b: 0 <= b["x"] < 1 and 0 <= b["y"] < 1 and 0.02 < b["w"] <= 1 and 0.02 < b["h"] <= 1
            return {"face": o["facecam"] if o["has_facecam"] and ok(o["facecam"]) else None,
                    "blur": []}                  # stream overlays are kept, not blurred
        except Exception as e:
            log(f"director: overlay finder failed: {e}", "warn")
            return {"face": None, "blur": []}
        finally:
            for p in frames:
                Path(p).unlink(missing_ok=True)

    async def _doctor_and_edit(self, vid, plan, segs):
        cfg = self.cfg()
        from . import references
        pb = references.text()
        ctx = "\n".join(self._seg_line(segs[i["segment_id"]]) for i in plan["items"] if i["segment_id"] in segs)
        self._vstage(vid, "Script doctor is rewriting the narration", 7)
        try:
            r = await asyncio.to_thread(ask, DOCTOR + "\n\nPLAYBOOK FROM THIS WEEK'S TOP GTA 6 VIDEOS:\n" + pb,
                                        [{"type": "text", "text": f"PLAN:\n{json.dumps(plan, ensure_ascii=False)}\n\n"
                                                                  f"THE MOMENTS:\n{ctx}"}], Plan, cfg)
            new = r.parsed_output.model_dump()
            keep = {i["segment_id"]: i for i in plan["items"]}
            if [i["segment_id"] for i in new["items"]] == [i["segment_id"] for i in plan["items"]]:
                for it in new["items"]:
                    it.update({k: keep[it["segment_id"]][k] for k in ("in_t", "out_t", "mode")})
                plan = {**plan, **{k: new[k] for k in ("title", "thumb_text", "hook", "items", "outro", "description")}}
        except Exception as e:
            log(f"director: script doctor failed, keeping the script: {e}", "warn")
        self._vstage(vid, "Editor is planning zooms, captions, sound effects and music", 10)
        lines = []
        for it in plan["items"]:
            s = segs[it["segment_id"]]
            ws = [w for w in (s.get("words") or []) if it["in_t"] - 1 <= w["s"] <= it["out_t"] + 1]
            lines.append(f"ITEM segment {s['id']} ({it['mode']}) in {it['in_t']:.1f}s out {it['out_t']:.1f}s | "
                         f"{s.get('channel')} | facecam: {'yes' if s.get('facecam') else 'no'} | language: {s.get('language')}\n"
                         f"summary: {s.get('summary')}\nnarration before it: {it.get('narration') or '(none)'}\n"
                         f"words: " + " ".join(f"{w['w']}@{w['s']:.1f}" for w in ws)[:2500])
        edit = None
        try:
            r = await asyncio.to_thread(ask, EDITOR, [{"type": "text", "text": "\n\n".join(lines)}], EditPlan, cfg)
            edit = r.parsed_output.model_dump()
        except Exception as e:
            log(f"director: editor failed, plain edit: {e}", "warn")
        return plan, edit

    def _fx(self, it, ed, s, a, b, work, k, music_state):
        """Turn the editor's decisions (source-file seconds) into part effects (part seconds)."""
        from . import music as music_mod
        fx, ed = {}, ed or {}
        # GTA 6 burns in its own subtitles and our transcript can't tell NPC lines from the streamer, so long
        # videos have no word captions unless turned on in Settings
        if self.cfg().get("dir_captions", False) and ed.get("captions") and s.get("words"):
            fx["ass"] = longform.captions_ass(s["words"], a, b, work / f"cap{k}.ass")
        ov = dict(s.get("overlays") or {})
        fc_box = s.get("facecam") or {}
        if fc_box.get("w"):                  # the face detector's webcam box is tighter than the AI's
            ov["face"] = {k: fc_box[k] for k in ("x", "y", "w", "h")}
        ov["blur"] = []                      # chat and stream overlays stay as they are: never blurred
        fx["overlays"] = ov
        # "face" moments: the facecam pops out bigger (the signature move); "center": a rare punch-in
        fx["pip"] = [(z["t"] - a, z["t"] - a + max(1.5, min(3.5, z["dur"] + 0.8)))
                     for z in ed.get("zooms", []) if z["target"] == "face" and a <= z["t"] < b and ov.get("face")]
        fx["zooms"] = [(z["t"] - a, z["t"] - a + z["dur"], 0.5, 0.5, min(1.35, z["scale"]))
                       for z in ed.get("zooms", []) if z["target"] == "center" and a <= z["t"] < b][:1]
        if it.get("mode") != "voiceover" and s.get("rows"):
            from .media import dead_air
            cut = dead_air(s["rows"], s.get("words") or [], a, b, min_sec=1.1)
            fx["cuts"] = [(c0 - a, c1 - a) for c0, c1 in cut]
        fx["popups"] = [(p["t"] - a, p["t"] - a + max(0.8, p["dur"]), p["text"]) for p in ed.get("popups", []) if a <= p["t"] < b]
        fx["sfx"] = [(h["t"] - a, h["kind"], 0.55) for h in ed.get("sfx", []) if a <= h["t"] < b]
        mood = ed.get("music") or ("chill" if it.get("mode") == "voiceover" else "none")
        if mood != "none":
            tr = music_state.get(mood) or music_mod.pick(mood, exclude=[t["id"] for t in music_state.get("used", [])])
            if tr:
                music_state[mood] = tr
                if tr not in music_state["used"]:
                    music_state["used"].append(tr)
                off = music_state.setdefault(f"pos_{tr['id']}", 20.0)
                fx["music"] = (tr["path"], off, 0.32 if mood == "chill" else 0.4)
                music_state[f"pos_{tr['id']}"] = (off + (b - a) + 5) % max(60, (tr.get("duration") or 180) - 40)
        return fx

    async def make(self, vid):
        v = db.find_one("dvideos", {"id": vid})
        plan, cfg = v["plan"], self.cfg()
        work = VID_DIR / str(vid)
        work.mkdir(parents=True, exist_ok=True)
        segs = {s["id"]: s for s in db.find("dsegments", {"id": {"$in": [i["segment_id"] for i in plan["items"]]
                                                                     + [plan["thumb_segment_id"]]}})}
        n_items = len(plan["items"])
        try:
            ts_ = segs[plan["thumb_segment_id"]]
            thumb = await asyncio.to_thread(longform.thumbnail, Path(ts_["path"]), plan["thumb_t"], plan["thumb_text"],
                                            work / "thumb.jpg")
            self.busy = f"Writing and editing: {plan['title']}"
            _upd("dvideos", vid, status="voicing", error=None, thumb_path=str(thumb), parts=[], voice_lines={})
            await self._prepare_segments(vid, segs)
            thumb = await asyncio.to_thread(longform.thumbnail, Path(ts_["path"]), plan["thumb_t"], plan["thumb_text"],
                                            work / "thumb.jpg", (ts_.get("facecam") or (ts_.get("overlays") or {}).get("face")))
            _upd("dvideos", vid, thumb_path=str(thumb))
            if not plan.get("doctored"):
                plan, edit = await self._doctor_and_edit(vid, plan, segs)
                plan["doctored"], plan["edit"] = True, edit
                thumb = await asyncio.to_thread(longform.thumbnail, Path(ts_["path"]), plan["thumb_t"], plan["thumb_text"],
                                                work / "thumb.jpg", (ts_.get("facecam") or (ts_.get("overlays") or {}).get("face")))
                _upd("dvideos", vid, plan=plan)
            edits = {e["segment_id"]: e for e in ((plan.get("edit") or {}).get("items") or [])}
            # voiceover: every line in one go on the GPU (model loads once)
            # spoken only where the plan really needs a voice; hook/outro are spoken only in videos that have one
            spoken = any(str(it.get("narration") or "").strip() for it in plan["items"])
            lines = ([("hook", plan["hook"])] if spoken else []) + \
                    [(f"i{k}", it["narration"]) for k, it in enumerate(plan["items"])] + \
                    ([("outro", plan["outro"])] if spoken else [])
            todo = [(n, t) for n, t in lines if str(t).strip()]
            durs = []
            if todo:
                self._vstage(vid, f"Voiceover: {len(todo)} lines", 14, len(todo) * 8 + n_items * 30)
                async with self.mgr.pipeline.gpu:
                    durs = await asyncio.to_thread(longform.speak_many, [(t, work / f"vo_{n}.wav") for n, t in todo], cfg,
                                                   v.get("account_name"))
            vo = {n: (work / f"vo_{n}.wav" if (work / f"vo_{n}.wav").exists() else work / f"vo_{n}.mp3", d)
                  for (n, _), d in zip(todo, durs)}
            self.busy = f"Rendering: {plan['title']}"
            _upd("dvideos", vid, status="rendering", voice_lines={n: str(p) for n, (p, _) in vo.items()})
            parts, chapters, t, t0, done, bounds = [], [], 0.0, _now(), [], []
            mstate = {"used": []}
            # motion design (Remotion): title reveal, a lower-third or countdown number per moment, end card
            self._vstage(vid, "Motion graphics: titles, lower-thirds, end card", 17, n_items * 30 + 300)
            brand = v.get("account_name")
            mjobs, mo = [], {}
            mjobs.append(("TitleReveal", {"title": plan["title"], "channel": brand, "seconds": 3.5}, work / "mg_title.mov"))
            for k, it in enumerate(plan["items"]):
                s_ = segs[it["segment_id"]]
                num = re.match(r"\s*#?\s*(\d{1,2})\b", it.get("chapter") or "")
                if plan.get("format") == "countdown" and num:
                    mjobs.append(("NumberReveal", {"number": num.group(1), "title": it.get("card") or it["chapter"],
                                                   "channel": brand, "seconds": 3}, work / f"mg_{k}.mov"))
                else:
                    mjobs.append(("LowerThird", {"who": s_.get("channel") or "", "text": it.get("card") or it["chapter"],
                                                 "channel": brand, "seconds": 4}, work / f"mg_{k}.mov"))
            mjobs.append(("EndCard", {"line": (plan.get("outro") or "New GTA 6 videos every day")[:60],
                                      "channelName": brand or "", "channel": brand, "seconds": 6}, work / "mg_end.mov"))
            done_mg = await asyncio.to_thread(longform.motion_batch, mjobs, work)
            mo = {Path(o).name: Path(o) for o in done_mg}
            self._vstage(vid, "Rendering the cold open", 18, n_items * 30 + 30)
            # cold open: ONE ~6 s teaser of the video's best moment (quick cuts between unrelated clips confuse),
            # with the hook as a small card, then straight into the first moment
            f0 = plan["hook_flashes"][0]
            tseg = segs[f0["segment_id"]]
            ta = max(0.0, f0["t"] - 4.0)
            tb = min(tseg["duration"], ta + 6.5)
            mont = Path(tseg["path"])
            mood = ((plan.get("edit") or {}).get("cold_open_music") or "hype")
            hfx = self._fx({"mode": "voiceover"}, {"music": mood, "captions": False}, tseg, ta, tb, work, 0, mstate) \
                if mood != "none" else {"overlays": {**(tseg.get("overlays") or {}), "blur": []}}
            hfx["nofade"] = True
            hfx["who"] = tseg.get("channel")
            if "mg_title.mov" in mo:
                hfx["overlay"] = (mo["mg_title.mov"], max(0.0, (tb - ta) - 3.6))
            hp = work / "p000.mp4"
            hook_card = None if vo.get("hook") else (plan.get("hook") or "")[:70] or None
            # every part's settings first (in order: music picks depend on the ones before), then render them all
            # at once, spread over the worker server's free slots and this server
            jobs = [(hp, (mont, ta, tb, hp, *(vo.get("hook") or (None, 0)), 0.15, hook_card, credit(tseg), False, 0.22, hfx))]
            for k, it in enumerate(plan["items"]):
                s = segs[it["segment_id"]]
                narr, nl = vo.get(f"i{k}") or (None, 0.0)
                b = it["out_t"]
                if it.get("mode") == "voiceover":
                    a, need = it["in_t"], nl + 1.2
                    if b - a < need:
                        b = min(s["duration"], a + need)
                        a = max(0.0, b - need)
                    duck = 0.08
                else:
                    a = max(0.0, it["in_t"] - (nl * 0.6 if nl else 0))
                    duck = 0.16
                fx = self._fx(it, edits.get(it["segment_id"]), s, a, b, work, k + 1, mstate)
                if "music" not in fx:                # a short music sting under the title card
                    from . import music as music_mod
                    st = mstate.get("sting") or music_mod.pick("hype", exclude=[x["id"] for x in mstate["used"]])
                    if st:
                        mstate["sting"] = st
                        if st not in mstate["used"]:
                            mstate["used"].append(st)
                        pos = mstate.setdefault("sting_pos", 30.0)
                        fx["sting"] = (st["path"], pos)
                        mstate["sting_pos"] = (pos + 3.0) % max(60, (st.get("duration") or 180) - 40)
                fx["nofade"], fx["who"] = True, s.get("channel")
                if f"mg_{k}.mov" in mo:
                    fx["overlay"] = (mo[f"mg_{k}.mov"], 0.1)
                p = work / f"p{k + 1:03d}.mp4"
                jobs.append((p, (Path(s["path"]), a, b, p, narr, nl, 0.3, it.get("card") or it["chapter"], credit(s), True,
                                 duck, fx)))
            from . import offload
            w = await asyncio.to_thread(lambda: db.col("workers").find_one({"_id": offload.worker()}) or {})
            gate = asyncio.Semaphore((w.get("slots") or 0) + 2)      # worker slots + 2 here (GPU decode/encode)
            finished = [0]

            async def render_part(args):
                async with gate:
                    d = await asyncio.to_thread(longform.part_any, *args)
                finished[0] += 1
                el = _now() - t0
                self._vstage(vid, f"Rendered {finished[0]}/{len(jobs)} parts", 20 + 73 * finished[0] / len(jobs),
                             el / finished[0] * (len(jobs) - finished[0]) + 30)
                return d
            self._vstage(vid, f"Rendering {len(jobs)} parts", 20, n_items * 30 + 30)
            durs = await asyncio.gather(*[render_part(args) for _, args in jobs])
            hd = durs[0]
            parts.append(hp)
            done.append({"name": "Cold open", "path": str(hp), "dur": round(hd, 1)})
            chapters.append((0.0, "Intro"))
            t += hd
            for k, (it, d) in enumerate(zip(plan["items"], durs[1:])):
                p = jobs[k + 1][0]
                parts.append(p)
                done.append({"name": it["chapter"], "path": str(p), "dur": round(d, 1), "item": k})
                bounds.append((t, t + d, k))
                chapters.append((t, it["chapter"]))
                t += d
            self._vstage(vid, "Outro and final cut", 95, 20, parts=done)
            still = await asyncio.to_thread(frame, Path(ts_["path"]), plan["thumb_t"], work / "still.jpg", 1920)
            op = work / "p999.mp4"
            t += await asyncio.to_thread(longform.still, still, op, *(vo.get("outro") or (None, 0)),
                                         (None if vo.get("outro") else plan.get("outro")) or "NEW GTA 6 VIDEOS EVERY DAY",
                                         mo.get("mg_end.mov"))
            parts.append(op)
            self._vstage(vid, "Joining with transitions", 96, 120, parts=done)
            starts = await asyncio.to_thread(longform.concat_xfade, parts, work / "final.mp4")
            final = work / "final.mp4"
            # timeline after the overlapping transitions: chapters and moment bounds move to the real starts
            pd = [x["duration"] for x in await asyncio.to_thread(lambda: [probe(p_) for p_ in parts])]
            t = starts[-1] + pd[-1]
            chapters = [(0.0, "Intro")] + [(starts[i + 1], it["chapter"]) for i, it in enumerate(plan["items"])]
            bounds = [(starts[i + 1], starts[i + 1] + pd[i + 1] - 0.35, i) for i in range(len(plan["items"]))]
            self._vstage(vid, "Making the preview for the panel", 98, 30)
            try:
                await asyncio.to_thread(longform.preview, final, work / "preview.mp4")
            except Exception as e:
                log(f"director: preview failed (the full video still works): {e}", "warn")
            for p in parts + [still] + list(work.glob("cap*.ass")) + list(work.glob("mg_*.mov")):
                Path(p).unlink(missing_ok=True)
            for p, _ in vo.values():
                p.unlink(missing_ok=True)
            chapters = [c for i, c in enumerate(chapters) if i == 0 or c[0] - chapters[i - 1][0] >= 10]
            self._vstage(vid, "Quality check: AI is watching the finished video", 99, 90)
            qa = await self._qa(final, t, bounds, work)
            bad = sorted({k for i in qa.get("issues", []) if i["remove_moment"] and i["severity"] == "blocker"
                          for a0, a1, k in bounds if a0 <= i["t"] < a1})
            if bad and not plan.get("qa_round") and len(plan["items"]) - len(bad) >= 5:
                # cut the failing moments, never use their footage again, render once more
                for k in bad:
                    why = "; ".join(i["problem"] for i in qa["issues"] if bounds[k][0] <= i["t"] < bounds[k][1])[:200]
                    db.update("dsegments", {"id": plan["items"][k]["segment_id"]}, status="rejected", used_by=None,
                              error=f"QA: {why}")
                plan["items"] = [it for k, it in enumerate(plan["items"]) if k not in bad]
                plan["hook_flashes"] = [f for f in plan["hook_flashes"] if any(f["segment_id"] == it["segment_id"] for it in plan["items"])] \
                    or [{"segment_id": plan["items"][-1]["segment_id"], "t": (plan["items"][-1]["in_t"] + plan["items"][-1]["out_t"]) / 2}]
                if plan["thumb_segment_id"] not in {it["segment_id"] for it in plan["items"]}:
                    plan["thumb_segment_id"], plan["thumb_t"] = plan["items"][-1]["segment_id"], plan["hook_flashes"][0]["t"]
                plan["qa_round"] = 1
                _upd("dvideos", vid, plan=plan, status="planned", qa=qa, stage=f"QA removed {len(bad)} moments, re-rendering")
                log(f"director: QA removed {len(bad)} moments from #{vid}, re-rendering")
                for p in [final, work / "preview.mp4"]:
                    Path(p).unlink(missing_ok=True)
                self.poke()
                return
            blockers = [i for i in qa.get("issues", []) if i["severity"] == "blocker"]
            _upd("dvideos", vid, status="ready" if not blockers else "rejected",
                 error=("QA: " + "; ".join(f"{longform.ts(i['t'])} {i['problem']}" for i in blockers[:4])) if blockers else None,
                 qa=qa)
            if blockers:
                log(f"director: QA failed #{vid}: {blockers[0]['problem']}", "warn")
            _upd("dvideos", vid, status="ready" if not blockers else "rejected", render_path=str(final), thumb_path=str(thumb), duration=round(t, 1),
                 chapters=[[round(a, 1), b] for a, b in chapters], stage="Ready", progress=100, eta=0, parts=[],
                 voice_lines={}, music=[{"title": m["title"], "url": m["url"]} for m in mstate["used"]])
            log(f"director: made \"{plan['title']}\" for {v['account_name']} ({longform.ts(t)})")
        except Exception as e:
            _upd("dvideos", vid, status="failed", error=str(e)[-600:], eta=0)
            log(f"director: making video #{vid} failed: {e}", "error")
        publish("director", None)

    # ------------------------------------------------------------ post
    async def post_due(self, vid=None, force=False):
        q = {"id": vid} if vid else {"status": "ready"}
        for v in db.find("dvideos", q):
            if v["status"] != "ready" or (not force and (_now() < self.post_time(v["day"]) or _now() < (v.get("retry_at") or 0))):
                continue
            if not force and not v.get("approved") and not self.cfg().get("dir_auto_post", False):
                continue                     # long videos are drafts: they post only after you approve them
            acc = db.find_one("accounts", {"id": v["account_id"]})
            if not acc:
                _upd("dvideos", v["id"], status="failed", error="account removed")
                continue
            _upd("dvideos", v["id"], status="posting")
            publish("director", None)
            try:
                ext, url = await asyncio.to_thread(self._upload, acc, v)
                _upd("dvideos", v["id"], status="posted", url=url, external_id=ext, posted_at=_now(), error=None)
                db.update("dsegments", {"used_by": v["id"]}, status="used")
                Path(v["render_path"]).unlink(missing_ok=True)          # video files are deleted after upload
                Path(v["render_path"]).with_name("preview.mp4").unlink(missing_ok=True)
                log(f"director: posted \"{v['plan']['title']}\" to {acc['name']}: {url}")
            except Exception as e:
                msg = str(e)
                limit = "uploadLimitExceeded" in msg or "exceeded the number of videos" in msg
                _upd("dvideos", v["id"], status="ready", error=msg[-500:], retry_at=_now() + (3 if limit else 1) * 3600)
                log(f"director: upload to {acc['name']} failed, retrying later: {msg[-200:]}", "error")
            publish("director", None)

    def _upload(self, acc, v):
        from googleapiclient.http import MediaFileUpload
        plan = v["plan"]
        segs = {s["id"]: s for s in db.find("dsegments", {"id": {"$in": [i["segment_id"] for i in plan["items"]]}})}
        chap = "\n".join(f"{longform.ts(a)} {b}" for a, b in v["chapters"]) if len(v["chapters"]) >= 3 else ""
        creds, seen = [], set()
        for it in plan["items"]:
            s = segs.get(it["segment_id"])
            if s and s["url"] and (s["login"], s["platform"]) not in seen:
                seen.add((s["login"], s["platform"]))
                creds.append(f"{s['channel']}: {self._channel_url(s['login']) if s['source'] == 'live' and s['platform'] == 'twitch' else s['url']}")
        desc = (f"{plan['description']}\n\n{chap}\n\nFeatured creators (go follow them):\n" + "\n".join(creds)
                + ("\n\n" + music_credit(v.get("music") or []) if v.get("music") else "")
                + "\n\n#GTA6 #GTAVI #GrandTheftAuto6")
        tags, total = [], 0
        for tg in plan.get("tags", []) + ["GTA 6", "GTA VI", "Grand Theft Auto 6"]:
            tg = tg.strip().lstrip("#")[:60]
            if tg and tg not in tags and total + len(tg) + 2 < 480:
                tags.append(tg)
                total += len(tg) + 2
        yt = publisher._yt_client(acc)
        body = {"snippet": {"title": plan["title"][:100], "description": desc[:4900], "tags": tags, "categoryId": "20",
                            "defaultLanguage": "en", "defaultAudioLanguage": "en"},
                "status": {"privacyStatus": acc.get("privacy") or "public", "selfDeclaredMadeForKids": False}}
        req = yt.videos().insert(part="snippet,status", body=body,
                                 media_body=MediaFileUpload(v["render_path"], chunksize=16 * 1024 * 1024, resumable=True,
                                                            mimetype="video/mp4"))
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        try:
            yt.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(v["thumb_path"], mimetype="image/jpeg")).execute()
        except Exception as e:
            log(f"director: custom thumbnail not set on {acc['name']} (channel may need phone verification): {str(e)[-160:]}", "warn")
        if publisher.has_scope(acc, "https://www.googleapis.com/auth/youtube.force-ssl"):
            self._playlist_and_comment(yt, acc, resp["id"], plan)
        return resp["id"], f"https://youtu.be/{resp['id']}"

    PLAYLISTS = {"compilation": "GTA 6 Streamer Moments", "stream_story": "GTA 6 Stream Stories",
                 "countdown": "GTA 6 Top Lists", "explainer": "GTA 6 Explained", "versus": "GTA 6 Versus",
                 "guide": "GTA 6 Guides & Tips"}

    def _playlist_and_comment(self, yt, acc, video_id, plan):
        """Packaging after upload: the video joins its format's playlist (created once per channel) and the
        channel posts the first comment. (The API can't pin comments or set end screens: those stay manual.)"""
        try:
            name = self.PLAYLISTS.get(plan.get("format"), "GTA 6 Videos")
            pls = dict(db.find_one("accounts", {"id": acc["id"]}).get("playlists") or {})
            pid = pls.get(name)
            if not pid:
                r = yt.playlists().insert(part="snippet,status", body={
                    "snippet": {"title": name, "description": f"{name}: new GTA 6 videos every day."},
                    "status": {"privacyStatus": "public"}}).execute()
                pid = pls[name] = r["id"]
                db.update("accounts", {"id": acc["id"]}, playlists=pls)
            yt.playlistItems().insert(part="snippet", body={"snippet": {
                "playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()
        except Exception as e:
            log(f"director: playlist step failed on {acc['name']}: {str(e)[-200:]}", "warn")
        try:
            if plan.get("comment"):
                yt.commentThreads().insert(part="snippet", body={"snippet": {
                    "videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": plan["comment"][:500]}}}}).execute()
        except Exception as e:
            log(f"director: first comment failed on {acc['name']}: {str(e)[-200:]}", "warn")

    # ------------------------------------------------------------ cleanup
    def cleanup(self):
        """Library footage older than 4 days (unused) and failed scans are deleted."""
        old = _now() - 96 * 3600
        for s in db.find("dsegments", {"created_at": {"$lt": old}, "path": {"$ne": None},
                                       "status": {"$nin": ["used"]}, "used_by": None}, fields=["path", "thumb"]):
            Path(s["path"]).unlink(missing_ok=True)
            _upd("dsegments", s["id"], path=None, status="expired")


# ---------------------------------------------------------------- panel data
def panel(director):
    from .pipeline import media_url
    segs = db.find("dsegments", {"created_at": {"$gt": _now() - 96 * 3600}}, sort=[("id", -1)], limit=400,
                   fields=["status", "score", "channel", "platform", "summary", "topics", "thumb", "url", "title",
                           "category", "error", "used_by", "short_moment_id", "source", "created_at", "views",
                           "path", "link_id", "duration", "kind"])
    for s in segs:
        s["thumb_url"] = media_url(s["thumb"]) if s.get("thumb") else None
        s["video_url"] = media_url(s["path"]) if s.get("path") and Path(s["path"]).exists() else None
        s.pop("path", None)
    vids = db.find("dvideos", {}, sort=[("id", -1)], limit=30)
    for v in vids:
        rp = Path(v["render_path"]) if v.get("render_path") else None
        pv = rp.with_name("preview.mp4") if rp else None
        v["video_url"] = media_url(pv) if pv and pv.exists() else media_url(rp) if rp and rp.exists() else None
        v["full_url"] = media_url(rp) if rp and rp.exists() else None
        v["thumb_url"] = media_url(v["thumb_path"]) if v.get("thumb_path") else None
        v["post_at"] = director.post_time(v["day"]) if v.get("day") else None
        v["parts_view"] = [{**p, "url": media_url(p["path"])} for p in (v.get("parts") or []) if Path(p["path"]).exists()]
        v["voice_view"] = {k: media_url(x) for k, x in (v.get("voice_lines") or {}).items() if Path(x).exists()}
        ids = [i["segment_id"] for i in ((v.get("plan") or {}).get("items") or [])]
        vsegs = {s["id"]: s for s in db.find("dsegments", {"id": {"$in": ids}},
                                             fields=["thumb", "path", "channel", "platform", "summary", "duration", "url"])}
        v["items_view"] = [{"channel": (vsegs.get(i) or {}).get("channel"),
                            "summary": (vsegs.get(i) or {}).get("summary"),
                            "url": (vsegs.get(i) or {}).get("url"),
                            "thumb_url": media_url(vsegs[i]["thumb"]) if vsegs.get(i, {}).get("thumb") else None,
                            "video_url": media_url(vsegs[i]["path"]) if vsegs.get(i, {}).get("path") and Path(vsegs[i]["path"]).exists() else None}
                           for i in ids]
    stats = {}
    for s in segs:
        stats[s["status"]] = stats.get(s["status"], 0) + 1
    ld = db.col("dtrends").find_one({"_id": "learnings"}) or {}
    return {"on": director.on(), "busy": director.busy, "videos": vids,
            "learnings": ld.get("learnings"), "learnings_ts": ld.get("ts"),
            "links": sorted(db.find("dlinks", {}, sort=[("id", -1)], limit=60),
                            key=lambda l: ({"scanning": 0, "new": 1}.get(l["status"], 2), -(l.get("priority") or 0), -l["id"])),
            "scans_today": director._scans_today(), "scans_cap": int(director.cfg().get("dir_youtube_scans_per_day", 24)),
            "segments": sorted([s for s in segs if s["status"] in ("ready", "used", "new", "analyzing", "cutting")],
                               key=lambda s: (s["status"] != "ready", -(s.get("score") or 0)))[:150],
            "rejected": [s for s in segs if s["status"] in ("rejected", "failed")][:40],
            "stats": stats, "library_ready": len(director.library()),
            "next_post": director.post_time(datetime.now(timezone.utc).strftime("%Y-%m-%d"))}
