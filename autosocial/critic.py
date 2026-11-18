"""Virality critic + editor agents.

Critic: watches the *rendered* short (frames + captions + copy) like a ruthless short-form viewer and
predicts how it will perform, scoring each retention factor and listing concrete problems.
Editor: takes the critic's notes and rewrites the edit plan (trim, hook, context, title, zooms, sfx,
layout). The pipeline re-renders and the critic scores again, keeping the best version.

Heuristic checks come from installed skills: hookscore.py (yt-script), title.py (yt-package) and the
no-ai-slop word list. They are signals for the critic, not the verdict.
"""
import importlib.util
import re
from pathlib import Path
from typing import List, Literal, Optional

from pydantic import BaseModel

from .config import ROOT
from .judge import AUDIENCE, CONTINUOUS_RULE, COPY_RULES, Segment, SfxCue, _img, ask, clean_segments, collapse, span

SKILLS = ROOT / ".claude" / "skills"


def _load(name, path):
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


_hookscore = _load("hookscore", SKILLS / "yt-script" / "hookscore.py")
_title = _load("title_lint", SKILLS / "yt-package" / "title.py")
SLOP = ["delve", "leverage", "elevate", "unleash", "game changer", "this changes everything", "you won't believe",
        "testament", "epic journey", "it's not just", "here's the thing", "the best part:", "plot twist", "—"]


def heuristics(plan):
    out = {}
    hook = " ".join(x for x in (plan.get("hook"), plan.get("context")) if x)
    if _hookscore and hook:
        parts, verdict, formula, _ = _hookscore.score(hook)
        out["hookscore"] = {"verdict": verdict, "band": _hookscore.band(verdict), "parts": parts, "formula": formula}
    if _title and plan.get("title"):
        try:
            res = _title.check(plan["title"], plan.get("hook"))
            out["title_score"] = res.get("score")
            out["title_issues"] = [f"{k}: {v}" for k, v in res.get("issues", [])][:6]
        except Exception:
            pass
    text = " ".join(str(plan.get(k) or "") for k in ("title", "hook", "context", "description")).lower()
    out["slop"] = [w for w in SLOP if w in text]
    return out


# ---------------------------------------------------------------- critic
class Scores(BaseModel):
    hook_2s: int            # does the first 2 seconds stop the scroll?
    clarity: int            # does a stranger understand what's happening with no context?
    payoff: int             # does the moment actually land (laugh / wow / shock)?
    pacing: int             # no dead air, no slow build, cut tight
    visual: int             # framing, facecam visible, captions readable, nothing important cropped
    loop: int               # does the ending make people rewatch / loop?
    shareability: int       # would someone send it to a friend / comment?
    packaging: int          # title + hook + context quality


class Issue(BaseModel):
    area: Literal["hook", "trim_start", "trim_end", "pacing", "clarity", "captions", "framing", "title",
                  "context", "audio", "zoom", "sfx", "other"]
    severity: Literal["high", "medium", "low"]
    at: Optional[float]     # seconds in the short, if it's about a moment
    problem: str
    fix: str


class Report(BaseModel):
    virality_score: int     # 0-100 overall prediction
    band: Literal["flop", "meh", "solid", "viral"]
    predicted_retention_pct: int
    scores: Scores
    strengths: List[str]
    issues: List[Issue]
    worth_another_edit: bool
    summary: str


CRITIC_SYSTEM = """You are the toughest short-form critic on the internet: a TikTok/YouTube Shorts growth
strategist who has watched a million gaming/streamer clips. You get a FINISHED vertical short (frames
sampled in order with timestamps, the burned-in captions, and the on-screen copy) plus heuristic lint
results. Predict how it will perform for a cold audience scrolling the feed, then list what to fix.

Score each factor 0-100 honestly. 50 is an average upload, 65 a good one, 80+ a clip you would bet on. Reaction clips go viral when:
the first second shows tension or a face mid-reaction, a stranger instantly gets the situation, the payoff
lands within ~15s, there is no dead air, the streamer's face is visible at the peak, captions are readable,
and the ending loops or provokes comments. Big streamer name + big game (GTA 6 launch) is a tailwind but
does not save a boring clip.

virality_score is your overall prediction (weight hook_2s, clarity and payoff most). band: <40 flop,
40-59 meh, 60-79 solid, 80+ viral. Issues must be concrete and fixable by an editor who can only change:
trim start/end (within the raw recording), hook text, context line, title, punch-in zoom times, sfx cues,
layout (stacked facecam / blur / center crop). Set worth_another_edit=false if the clip is already good or
if no edit could save it. Timestamps in issues are seconds in the SHORT (0 = first frame)."""
CRITIC_SYSTEM += AUDIENCE


FACTORS = ("hook_2s", "clarity", "payoff", "pacing", "visual", "loop", "shareability", "packaging")


def band(score):
    return "flop" if score < 40 else "meh" if score < 60 else "solid" if score < 80 else "viral"


def weighted_score(rep: dict, cfg, channel) -> dict:
    """Replace the critic's own overall number with a weighted average of its 8 factor scores, using this
    source's weights (Settings > How the score is made), plus the source's boost. The critic's own number
    is kept as ai_score. All weights 0 = keep the critic's number."""
    from .config import per_source
    s = rep.get("scores") or {}
    ws = {f: max(0.0, float(per_source(cfg, f"w_{f}", channel) or 0)) for f in FACTORS}
    tot = sum(ws.values())
    rep["ai_score"] = rep.get("ai_score", rep["virality_score"])
    if not s or tot <= 0:
        return rep
    boost = float(per_source(cfg, "critic_score_boost", channel) or 0)
    sc = int(round(min(100.0, max(0.0, sum(ws[f] * float(s.get(f, 0)) for f in FACTORS) / tot + boost))))
    rep.update(virality_score=sc, band=band(sc), weights={**ws, "boost": boost})
    return rep


def critic(short_path: Path, plan: dict, words: list, frames: list, cfg) -> dict:
    # Describe the short exactly as rendered: only the kept parts, in play order, on the SHORT's own clock.
    from .render import build_parts
    parts = build_parts(plan, words)
    offs, t = [], 0.0
    for p in parts:
        offs.append(t)
        t += p["b"] - p["a"]
    dur = t

    def M(tr):
        for i, p in enumerate(parts):
            if p["role"] != "teaser" and p["a"] <= tr < p["b"]:
                return round(offs[i] + tr - p["a"], 1)
        return None

    caps = " ".join(f"[{offs[i] + w['s'] - p['a']:.1f}]{w['w']}" for i, p in enumerate(parts)
                    for w in words if p["a"] <= w["s"] < p["b"])[:4000]
    edl = "; ".join(f"{offs[i]:.1f}-{offs[i] + p['b'] - p['a']:.1f}s {p['role']}"
                    f"{' [' + p['label'] + ']' if p['label'] else ''}" for i, p in enumerate(parts))
    h = heuristics(plan)
    text = (f"SHORT: {dur:.1f}s long ({len(parts)} cuts). Category: {plan.get('category')}. "
            f"Edit style: {plan.get('style')}.\nTimeline of the short: {edl}\n"
            f"Story: {plan.get('story')}\n"
            f"Hook (on screen 0-2.6s): {plan.get('hook')!r}\nContext line (0-5.5s): {plan.get('context')!r}\n"
            f"Title: {plan.get('title')!r}\nDescription: {plan.get('description')!r}\n"
            f"Zooms at (short time): {[z for z in (M(float(z)) for z in plan.get('zoom_at', [])) if z is not None]}\n"
            f"SFX at (short time): {[(c['kind'], M(float(c['t']))) for c in plan.get('sfx', [])]}\n"
            f"Layout: {plan.get('_layout')}. Silent gaps inside parts were already cut.\n"
            f"All times above are seconds in the SHORT; boring stretches between the cuts are NOT in the video.\n\n"
            f"CAPTIONS (short time):\n{caps or '(no speech)'}\n\n"
            f"HEURISTIC LINT (signals only): {h}\n\nFrames above are at: {', '.join(f'{t:.1f}s' for t, _ in frames)}.")
    content = [_img(p) for _, p in frames] + [{"type": "text", "text": text}]
    r = ask(CRITIC_SYSTEM, content, Report, cfg).parsed_output.model_dump()
    r["heuristics"] = h
    return r


# ---------------------------------------------------------------- editor
class Revision(BaseModel):
    style: Literal["story", "cold_open", "quick"]
    segments: List[Segment]  # raw-recording seconds, in play order
    hook: str
    context: str
    title: str
    description: str
    zoom_at: List[float]    # raw-recording seconds
    sfx: List[SfxCue]       # raw-recording seconds
    layout: Literal["keep", "stacked", "blur", "center"]
    changes: List[str]      # what you changed and why, one line each


EDITOR_SYSTEM = """You are the senior editor of a viral clip channel. A critic reviewed the current cut of
a short. Apply the fixes that will move retention and shares the most, and leave what works alone.
You can change: the story segments (raw-recording seconds, played in the order listed; roles teaser /
setup / buildup / payoff / reaction; total 25-55 s, quick style 12-30 s; each 3-25 s, cut on sentence
boundaries), the style (story, cold_open = a 1.5-3 s teaser of the payoff first, quick = one tight part),
chapter labels, hook, context, title, description, punch-in zoom times and sfx cues (raw seconds), and layout.
A stranger must understand the situation: keep or add a setup segment that explains it, cut the boring
middle, never cut the payoff short, end on the reaction. Don't invent events that aren't in the transcript.
If the critic says the opening is slow or boring, the strongest fix is usually style cold_open: put a 1.5-3 s
teaser of the loudest payoff/reaction FIRST (role teaser), then the story. Never open on menus, settings,
loading or warning screens. Make real changes: re-submitting nearly the same cut is a failure.

""" + COPY_RULES


def editor(plan: dict, report: dict, transcript: dict, raw_duration: float, cfg, timeline="") -> dict:
    tx = "\n".join(f"[{s['s']:6.1f}-{s['e']:6.1f}] {s['text']}" for s in transcript.get("segments", []))
    keep = {k: plan.get(k) for k in ("style", "segments", "hook", "context", "title", "description", "zoom_at", "sfx",
                                     "category")}
    text = (f"RAW recording length: {raw_duration:.1f}s.\nCURRENT PLAN (raw-recording seconds): {keep}\n"
            f"Current layout: {plan.get('_layout')}\n\nCRITIC REPORT: score {report['virality_score']} "
            f"({report['band']}), retention {report['predicted_retention_pct']}%.\nScores: {report['scores']}\n"
            f"Issues: {report['issues']}\nStrengths: {report['strengths']}\n\nFULL TRANSCRIPT (raw seconds):\n{tx}\n\n"
            f"PER-SECOND TIMELINE (raw seconds; silent+static gaps inside the cut are removed automatically):\n"
            f"{timeline or '(not available)'}")
    system = EDITOR_SYSTEM + (CONTINUOUS_RULE if cfg.get("continuous_clip", True) else "")
    rev = ask(system, [{"type": "text", "text": text}], Revision, cfg).parsed_output.model_dump()
    rev["segments"] = clean_segments(rev["segments"], raw_duration, rev["style"])
    if cfg.get("continuous_clip", True):
        rev["segments"], rev["style"] = collapse(rev["segments"]), "story"
    rev["start"], rev["end"] = span(rev["segments"])
    return rev
