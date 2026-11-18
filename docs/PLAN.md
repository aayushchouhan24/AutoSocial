# AutoSocial — 24/7 Twitch Clip Farm

Watch many live Twitch streams around the clock, record them, find the best moments
(funny, epic, rage, wholesome, "breaking news"), turn them into edited vertical shorts
with context, and post them on a schedule. Everything is controlled from a web panel.

First big target: **GTA 6 launch (Nov 19, 2026 — tomorrow)** and the weeks after it.

---

## 0. The deadline problem (read first)

The full system takes weeks to build. Launch day footage is the most valuable footage
we will ever get. So:

- **Today:** a dumb recorder. A script that records 10–20 big GTA streamers with
  `streamlink` + chat logs to disk, nothing else. We'll clip it all later.
- **Days 1–7:** detection + a manual "approve & render" flow, posting by hand. Launch
  hype lasts 2–4 weeks, so shorts made from day-1 footage on day 5 still do numbers.
- **Weeks 2–4:** full automation, the panel, auto-posting.

Do not wait for the panel to start recording.

---

## 1. Pipeline overview

```
Twitch live streams ─┐
                     ├─► [1 Watcher] ─► [2 Recorder] ─► rolling buffer on disk
Twitch chat (IRC) ───┤                                       │
Twitch Clips API ────┘                                       ▼
                                      [3 Moment detector]  (signals → score)
                                               │ candidates
                                               ▼
                                      [4 AI judge]  (transcript + chat → keep/drop,
                                               │     category, trim points, title, hook)
                                               ▼
                                      [5 Editor / renderer]  (9:16, captions, zooms, SFX)
                                               │
                                               ▼
                                      [6 Review queue]  (panel: approve / tweak / reject)
                                               │
                                               ▼
                                      [7 Publisher]  (YouTube Shorts, TikTok, IG Reels, X)
                                               │
                                               ▼
                                      [8 Analytics]  (views → feed back into scoring)
```

---

## 2. Modules in detail

### 1. Watcher
- Twitch Helix API (`/streams`) polled every 60s: who is live, game, viewers, title.
- Watch lists: by **streamer** (whitelist) and by **category** (e.g. auto-add the top N
  live channels in "Grand Theft Auto VI").
- Priority score per channel (viewers, our past performance with them) → decides who
  gets a recorder slot when we hit hardware limits.

### 2. Recorder
- `streamlink` → ffmpeg, saved as **short segments (e.g. 10s .ts)** in a per-channel
  **rolling buffer** (keep last 2–3 h, delete older). Only segments around chosen
  moments get copied to permanent storage. This is what makes 24/7 affordable.
- Quality: 1080p60 where possible (≈3 GB/h/stream), 720p60 fallback.
- Ads: use a Twitch OAuth token from an account with Turbo, or a sub to the channel,
  otherwise mid-roll ad segments end up in recordings.
- Chat recorder: anonymous IRC connection (`justinfan` login) per channel, every message
  logged with timestamp, emotes parsed.
- Health: auto-restart on drop, detect stream end/restart, alert in panel.

### 3. Moment detector (cheap, runs on every second of every stream)
Signals, each normalized against *that channel's own baseline* (a big streamer's quiet
chat is a small streamer's spike):

| Signal | What it catches |
|---|---|
| Chat messages/sec spike | anything big |
| Emote mix (KEKW, LUL, OMEGALUL → funny; Pog, POGGERS, "W" → epic; "L", Sadge → fail; "?" spam → WTF) | the **category** |
| "clip it", "CLIP", "LMAO", "NO WAY" keywords | strong intent |
| Viewers creating Twitch clips (Helix `/clips`, by count + views) | humans already voted |
| Audio loudness / scream detection | streamer reaction |
| Sudden laugh detection (audio classifier) | funny |
| Big donation / raid / sub-train events | hype moments |

Output: a candidate window (≈ −45s … +20s around the peak) with a score and a guessed
category. Threshold tuned per channel.

### 4. AI judge (expensive, only on candidates)
- Transcribe the window with **faster-whisper** (large-v3, int8 — fits the RTX 4070's
  8 GB) with word timestamps.
- Send to Claude: transcript, chat around the moment, stream title/game, streamer
  info, a few frames. It returns JSON:
  - keep / drop + confidence
  - category: funny / epic / fail / rage / wholesome / news / reaction
  - exact **start/end** (cut to the setup, end right after the payoff — 15–45s)
  - **context line** ("Kai just saw GTA 6's map for the first time")
  - title, hook text, hashtags, description
  - which words to emphasize in captions, where to zoom, which SFX fits
- Dedup: same moment seen by several streamers (e.g. a GTA 6 cutscene everyone reacts
  to) → group them; can even make a "streamers react to X" compilation.

### 5. Editor / renderer
- Layout templates per streamer: facecam crop + gameplay crop stacked into 9:16
  (facecam location detected once with face detection, then saved; editable in panel).
  Fallback layouts: center crop, blurred-background letterbox.
- **Remotion** for the edit (already on this machine): animated word-by-word captions,
  hook text for first 2s, context card, punch-in zooms on the payoff, SFX (vine boom,
  whoosh, bass drop), optional music bed, meme overlays for funny ones, end-card loop.
- Style presets per category (funny = fast cuts + boom SFX; epic = slow-mo + bass;
  news = clean with headline banner).
- Encode with NVENC. A 30s short should render in < 1 min.
- Thumbnails/cover frame chosen by AI.

### 6. Review queue (web panel)
- Start with **human approval on everything**. Turn on auto-post per category once the
  hit rate is good.
- Preview player, edit trim points, edit title/captions, swap layout, re-render, reject
  with a reason (reasons feed back into the judge prompt).

### 7. Publisher
- Accounts per platform, multiple accounts allowed (e.g. one GTA channel, one
  "streamer moments" channel).
- Scheduler: N posts per day per account, spread out, best time slots, no two shorts of
  the same streamer back to back.
- Credit the streamer in title/description + link to their Twitch (required for good
  standing, and most streamers like it).

### 8. Analytics
- Pull views/likes/retention per post daily; show top shorts, top streamers, top
  categories. Feed back into channel priority and detector thresholds.

---

## 3. Web panel pages
1. **Dashboard** — live recorders, disk/GPU/CPU, candidates/hour, posts today, errors.
2. **Channels** — watch list, categories, priorities, layout templates, on/off.
3. **Live** — per-stream chat-velocity graph with detected moments marked live.
4. **Moments** — all candidates, scores, AI verdicts, play the raw window.
5. **Review queue** — rendered shorts to approve/edit/reject.
6. **Schedule** — calendar of upcoming posts per account.
7. **Accounts** — connected YouTube/TikTok/IG/X accounts.
8. **Analytics** — performance.
9. **Settings** — thresholds, style presets, API keys, storage limits.

---

## 4. Tech stack

| Part | Choice | Why |
|---|---|---|
| Workers (watch, record, detect, transcribe) | **Python** | streamlink, faster-whisper, OpenCV, audio libs all Python |
| API | **FastAPI** | same language as workers, websockets for live graphs |
| Queue | **Redis + arq** (or Celery) | jobs between stages, retries |
| DB | **Postgres** (SQLite ok for week 1) | channels, moments, clips, posts, stats |
| Renderer | **Remotion (Node)** + ffmpeg/NVENC | best-looking captions/animations |
| Panel | **Next.js + Tailwind + shadcn/ui** | fast to build |
| AI | faster-whisper locally, **Claude API** for judging/copy | |
| Run | Docker Compose; start on this laptop, move recorders to a VPS later | |

## 5. Hardware & scale
- This laptop (RTX 4070 8 GB) can handle roughly **8–15 recorders** + transcription +
  rendering, limited mainly by **internet upload/download** (~6–8 Mbps per 1080p
  stream) and **disk** (rolling buffer: 15 streams × 3h × 3 GB ≈ 135 GB).
- A laptop is a bad 24/7 server (sleep, heat, Windows updates). Plan: recorders on a
  cheap dedicated server/VPS with big disk, GPU work (whisper + render) on this laptop
  or a rented GPU, both talking to the same queue.

---

## 6. Risks — must handle, not optional

1. **Copyright / platform strikes.** Stream footage belongs to the streamer, and GTA 6
   gameplay is Rockstar/Take-Two's (they are aggressive). Plain reuploads get flagged
   as "reused content" (no monetization) or claimed.
   - Prefer streamers who **allow clipping** (many say so publicly; some run clipper
     programs and pay). Keep an allowlist in the panel and honor removal requests fast.
   - Be **transformative**: context, captions, commentary, edits — not raw cuts.
   - Avoid long stretches of pure cutscene/story spoilers; focus on the streamer's reaction.
2. **Posting APIs have limits.**
   - YouTube Data API: default quota ≈ 6 uploads/day per project, and uploads from
     unverified apps are locked **private** until Google audits the app — apply early.
   - TikTok Content Posting API: needs app approval; until audited, posts are private.
   - Instagram Reels: needs a Business/Creator account via Meta Graph API.
   - Until approvals land: panel exports a ready-to-post file + copy-paste caption.
   - Don't use browser-bot posting at scale — fastest way to get accounts banned.
3. **Spam detection.** Too many near-identical posts, new accounts posting 20×/day →
   shadowban. Warm up accounts, ramp slowly, vary templates.
4. **Twitch ToS.** Reading public streams and chat is fine; don't mass-create accounts or
   abuse the API (stay within rate limits, use one registered app).

---

## 7. Build order

| Phase | When | Deliverable |
|---|---|---|
| **P0 Recorder** | today | `record.py`: list of channels → streamlink segments + chat logs, auto-restart. Start recording GTA streamers before launch. |
| **P1 Detector** | days 1–3 | chat-velocity + emote + Twitch-clips + loudness scoring over recorded footage → candidates list (CSV / simple page). |
| **P2 Judge + render** | days 3–7 | whisper + Claude judge + one Remotion template (stacked facecam, captions, hook). Manual posting. |
| **P3 Panel v1** | week 2 | FastAPI + Next.js: channels, moments, review queue, live status. |
| **P4 Publisher** | week 2–3 | YouTube + TikTok + IG upload, scheduler. |
| **P5 Smarts** | week 3–4 | multi-category styles, dedup/compilations, analytics feedback, auto-post rules. |
| **P6 Scale** | later | move recorders to server, more channels, more accounts, other games/events. |

---

## 8. Open decisions
- Which platforms first? (suggest: YouTube Shorts + TikTok)
- Full auto-post, or always approve? (suggest: approve at first)
- Starting channel list for GTA 6 (top streamers + top N in category automatically).
- Budget: VPS/storage, Claude API spend per day (≈ a few cents per judged candidate).
- Language: English streams only, or Hindi/other too?
