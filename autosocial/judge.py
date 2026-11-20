"""AI judge + copywriter: decides if a moment is short-worthy and writes the edit plan."""
import base64
from typing import List, Literal

import anthropic
from pydantic import BaseModel

from .config import AI_PROVIDER, AWS_REGION, CLAUDE_MODEL
from .events import log

Category = Literal["funny", "epic", "fail", "rage", "wholesome", "wtf", "news", "reaction", "skill", "other"]


class SfxCue(BaseModel):
    t: float
    kind: Literal["boom", "whoosh", "riser", "ding"]


class Segment(BaseModel):
    start: float            # raw-clip seconds
    end: float
    role: Literal["teaser", "setup", "buildup", "payoff", "reaction"]
    label: str              # optional 1-3 word on-screen chapter card for this part ("" for none)


class Verdict(BaseModel):
    keep: bool
    confidence: float
    category: Category
    reason: str
    story: str              # 1-2 sentences: what happens, beginning to end
    style: Literal["story", "cold_open", "quick"]
    segments: List[Segment]
    hook: str
    context: str
    title: str
    description: str
    hashtags: List[str]
    emphasis_words: List[str]
    zoom_at: List[float]
    sfx: List[SfxCue]


SYSTEM = """You are the lead editor of a viral clip channel that turns live Twitch moments into YouTube Shorts,
TikToks and Reels. You get ~3 minutes of stream around a detected moment: a timestamped transcript (seconds
from the start of the raw recording), the live chat, a per-second timeline (loudness, motion, chat bursts) and
frames. The detected peak is near the end; the minutes before it are there so you understand WHY it happened.

1. FIND THE STORY. Read the whole transcript first. What was the streamer doing, what went wrong or right,
   what is the payoff, how did they and chat react? Write it in `story`. A clip with no story is a reject.

2. DECIDE. Keep only what a stranger would understand and enjoy: big reactions, real jokes, insane plays,
   fails, rage, wholesome moments, shocking news, first reactions to big reveals. Reject dead air, menus,
   loading screens, ads, unclear moments, or setups with no payoff. Confidence above 0.8 only for clips
   you'd bet on.

3. CUT IT LIKE A REAL EDITOR, from multiple `segments` (raw seconds, played in the order you list them):
   - setup: the line/moment that explains the situation (who, what, why it matters). Usually 4-12 s.
     It can be a minute or two before the payoff; skip the boring middle.
   - buildup: the tension rising (optional).
   - payoff: the moment itself. Never cut it short.
   - reaction: the streamer's and chat's reaction right after. End on a strong line, not a trail-off.
   - teaser (style cold_open only, listed FIRST): 1.5-3 s of the payoff/reaction shown before the story,
     then the setup plays. Use it when the payoff is visual/loud and the setup is slow.
   Styles: `story` = setup -> buildup -> payoff -> reaction (default). `cold_open` = teaser + story.
   `quick` = one tight segment for moments that need no context.
   Never open on menus, settings, loading or warning screens, or a quiet face: the first 2 seconds must
   already be interesting. If the setup is visually dull, use cold_open (teaser of the payoff first) or
   start the setup later; the context line already explains the situation.
   Total 25-55 s (quick: 12-30 s). Every segment starts and ends on a sentence boundary from the
   transcript (no half words), 3-25 s long, no overlaps, no dead air. Give a `label` only where a chapter
   card helps ("THE PLAN", "10 MINUTES LATER", "THEN THIS"); otherwise "".

4. PACKAGING:
   - hook: max 7 words, shown huge for the first 2.5 s. Create tension about the payoff without spoiling it.
   - context: one line (max 14 words) a newcomer needs, naming the streamer and situation.
   - title: max 80 chars, curiosity + streamer name, true to the clip. description: 1-2 lines + credit.
     hashtags: 4-8, no '#'.
   - emphasis_words: up to 6 punchline words from the transcript to highlight.
   - zoom_at: 1-3 raw-clip seconds for punch-in zooms (the payoff, the funniest line, the reaction face).
   - sfx: 0-3 cues (raw seconds) - boom on punchlines/fails, whoosh on a cut between segments, riser before
     an epic payoff, ding for wholesome. Fewer is better.
Write all on-screen text and copy in English; if the stream is Hindi, write natural Hinglish (Hindi in Latin letters). If keep is false, still fill every
field with your best guess.

""" + "COPY RULES (title, hook, context, description):\n" + "{COPY_RULES}"

COPY_RULES = """- Specific beats vague: name the streamer, the game, the thing that happened. Swap "insane/crazy/epic/
  huge/game changer" for the concrete event ("dies to his own sticky bomb").
- No AI-slop phrasing: no "this changes everything", no "you won't believe", no binary contrasts
  ("it's not X, it's Y"), no colon reveals ("The best part: ..."), no fake-profound endings, no em dashes,
  no emoji stacks (one emoji max in a title, none in hook/context). Never: delve, leverage, elevate,
  unleash, epic journey, testament.
- Title: under 60 characters if possible, subject in the first 40 (mobile cut), max two ALL-CAPS words,
  must not repeat the hook text word for word.
- Hook and context are different words: the hook is the tension, the context is who/where.
- Write like a fan who clips streams, not like a marketer."""
AUDIENCE = """

AUDIENCE: this channel serves BOTH English-speaking viewers and Indian viewers who watch in Hindi/Hinglish.
A clip in Hindi or Hinglish is judged for Hindi-speaking viewers, exactly as strictly or generously as an
English clip is judged for English viewers. Never lower a score, the clarity rating or the confidence
because the speech is Hindi or because the captions are Hinglish: for that audience that is native and normal.
Indian creators' reactions, slang and humour count fully."""

SYSTEM = SYSTEM.replace("{COPY_RULES}", COPY_RULES)
SYSTEM += AUDIENCE


def fallback_verdict(moment, peak, clip_duration, why):
    """Used when Claude is unavailable: keep the moment around the peak so a human can review it."""
    cat = moment.get("category_guess") if moment.get("category_guess") in Category.__args__ else "reaction"
    start, end = max(0.0, peak - 25), min(clip_duration, peak + 12)
    return {"keep": True, "confidence": 0.5, "category": cat, "reason": f"AI judge unavailable: {why}",
            "story": "", "style": "quick", "segments": [{"start": start, "end": end, "role": "payoff", "label": ""}],
            "start": start, "end": end, "hook": "", "context": f"{moment['channel']} live on Twitch",
            "title": f"{moment['channel']} {cat} moment", "description": f"Live on twitch.tv/{moment['channel']}",
            "hashtags": [moment["channel"], "twitch", "shorts"], "emphasis_words": [], "zoom_at": [peak],
            "sfx": [], "ai": False}


def chat_text(lines, t0, repeat=3):
    """Chat for a prompt. Spam (the same message from many viewers: "LUL", "W", "KEKW KEKW") becomes one line
    with a count at its first time; everything else stays as written, with its time and user."""
    def norm(x):
        words = x.lower().split()
        return " ".join(dict.fromkeys(words))[:80]      # "kekw kekw kekw" -> "kekw"
    seen = {}
    for ts, u, x in lines:
        k = norm(x)
        if k:
            seen.setdefault(k, []).append((ts, u, x))
    out = []
    for k, hits in seen.items():
        if len(hits) >= repeat:
            out.append((hits[0][0], f"{hits[0][2][:80]}  (x{len(hits)} from {len({u for _, u, _ in hits})} viewers, "
                                    f"{hits[0][0] - t0:.0f}-{hits[-1][0] - t0:.0f}s)"))
        else:
            out += [(ts, f"{u}: {x}") for ts, u, x in hits]
    return "\n".join(f"[{ts - t0:6.1f}] {line}" for ts, line in sorted(out, key=lambda o: o[0]))


def _img(path):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.standard_b64encode(path.read_bytes()).decode()}}


def judge(moment, transcript, chat_lines, frames, clip_start_ts, clip_duration, cfg, timeline=""):
    tx = "\n".join(f"[{s['s']:6.1f}-{s['e']:6.1f}] {s['text']}" for s in transcript["segments"]) or "(no speech)"
    chat = chat_text(chat_lines, clip_start_ts) or "(no chat captured)"
    peak = moment["peak_ts"] - clip_start_ts
    text = (
        f"Streamer: {moment['channel']}\nStream title: {moment.get('stream_title') or '?'}\n"
        f"Game/category: {moment.get('game') or '?'}\n"
        f"Raw clip length: {clip_duration:.1f}s. Detected peak at ~{peak:.1f}s. "
        f"Detector guess: {moment.get('category_guess')} (score {moment.get('score')}, trigger {moment.get('trigger')}).\n"
        f"Signals: {moment.get('signals')}\n\nTRANSCRIPT ({transcript.get('language')}):\n{tx}\n\n"
        f"LIVE CHAT (chat lags video by a few seconds):\n{chat}\n\n"
        f"PER-SECOND TIMELINE of the raw clip (loudness dBFS, on-screen motion, scene cut, spoken words, chat "
        f"messages, chat mood). Use it to find the real peak (loud + motion + chat burst a few seconds later) "
        f"and to avoid starting/ending on dead air:\n{timeline or '(not available)'}\n\n"
        f"Frames above are at: {', '.join(f'{t:.0f}s' for t, _ in frames)}."
    )
    content = [_img(p) for _, p in frames] + [{"type": "text", "text": text}]
    system = SYSTEM + (CONTINUOUS_RULE if cfg.get("continuous_clip", True) else "")
    resp = ask(system, content, Verdict, cfg)
    v = resp.parsed_output.model_dump()
    v["segments"] = clean_segments(v["segments"], clip_duration, v["style"])
    if cfg.get("continuous_clip", True):
        v["segments"], v["style"] = collapse(v["segments"]), "story"
    v["start"], v["end"] = span(v["segments"])
    v["usage"] = {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens}
    return v


CONTINUOUS_RULE = """

IMPORTANT - UNCUT MODE: this channel posts uncut clips so viewers keep the full context. Return exactly ONE
segment (role payoff, label "") that runs continuously from the start of the setup to the end of the reaction,
20-60 s, no teaser, no skipping. Pick start and end so the whole thing makes sense on its own."""


def collapse(segs, max_len=60.0):
    """Uncut mode: one continuous take from the first story part to the last (keeps the ending if too long)."""
    body = [s for s in segs if s.get("role") != "teaser"] or segs
    a, b = min(float(s["start"]) for s in body), max(float(s["end"]) for s in body)
    if b - a > max_len:
        a = b - max_len
    return [{"start": round(a, 2), "end": round(b, 2), "role": "payoff", "label": ""}]


def clean_segments(segs, raw_dur, style="story", max_total=60.0):
    """Clamp to the recording, drop tiny/overlapping parts (teaser may overlap: it repeats the payoff),
    cap the total length."""
    out, used = [], []
    for s in segs:
        s = dict(s)
        a, b = max(0.0, float(s["start"])), min(raw_dur, float(s["end"]))
        if b - a < 1.0:
            continue
        if s.get("role") != "teaser":
            if any(a < ub and b > ua for ua, ub in used):
                continue
            used.append((a, b))
        s["start"], s["end"] = round(a, 2), round(b, 2)
        s.setdefault("label", "")
        out.append(s)
    if style == "cold_open" and out and out[0].get("role") != "teaser":
        pass                                   # no teaser given: plays as a normal story
    total, capped = 0.0, []
    for s in out:
        room = max_total - total
        if room < 2:
            break
        if s["end"] - s["start"] > room:
            s["end"] = round(s["start"] + room, 2)
        capped.append(s)
        total += s["end"] - s["start"]
    if not capped:
        capped = [{"start": max(0.0, raw_dur - 30), "end": raw_dur, "role": "payoff", "label": ""}]
    return capped


def span(segs):
    body = [s for s in segs if s.get("role") != "teaser"] or segs
    return min(s["start"] for s in body), max(s["end"] for s in body)


def cached(system: str):
    """A system prompt marked for prompt caching: repeats within 5 min cost a tenth of normal input. Only worth it
    (and only works) for prompts of 4096+ tokens on Opus 4.5 - smaller ones are silently sent uncached."""
    return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]


def ask(system, content, output_model, cfg):
    """One structured Claude call (Bedrock or direct API). Returns the parsed response."""
    kwargs = dict(model=CLAUDE_MODEL, max_tokens=16000, system=system,
                  messages=[{"role": "user", "content": content}],
                  output_config={"effort": cfg["claude_effort"]}, output_format=output_model)
    if AI_PROVIDER == "bedrock" and ":" in CLAUDE_MODEL:
        # Versioned InvokeModel IDs (e.g. global.anthropic.claude-opus-4-5-20251101-v1:0): legacy Bedrock
        # endpoint, which only accepts the older API version and no `effort`.
        client = anthropic.AnthropicBedrock(aws_region=AWS_REGION)
        kwargs.pop("output_config")
        resp = client.messages.parse(extra_body={"anthropic_version": "bedrock-2023-05-31"}, **kwargs)
    elif AI_PROVIDER == "bedrock":
        # AWS creds: AWS_BEARER_TOKEN_BEDROCK (Bedrock API key) or AWS_ACCESS_KEY_ID/SECRET or AWS_PROFILE
        client = anthropic.AnthropicBedrockMantle(aws_region=AWS_REGION)
        resp = client.messages.parse(**kwargs)
    else:
        client = anthropic.Anthropic()
        try:
            # server-side fallback: if a safety classifier declines, the API retries on a fallback model
            resp = client.beta.messages.parse(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        except anthropic.BadRequestError as e:
            log(f"fallback request rejected ({e.message}); retrying without fallbacks", "warn")
            resp = client.messages.parse(**kwargs)
    from . import costs
    costs.claude(resp.usage, output_model)        # billed even when the answer is unusable
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude returned no structured output (stop_reason={resp.stop_reason})")
    return resp
