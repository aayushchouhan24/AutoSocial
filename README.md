# AutoSocial

A 24/7 clip farm for live streams. It watches Twitch and YouTube streams (target: GTA VI, English and
Hindi/Hinglish), detects good moments as they happen, has Claude judge, edit and critique them into vertical
shorts, and posts them to YouTube Shorts and Instagram Reels. A web panel runs all of it.

## How it works
```
Twitch: streamlink ─┐
YouTube: yt-dlp ────┴─► ffmpeg ─┬─► 4s segments (rolling buffer)
                                └─► audio loudness every 0.5s ─┐
Twitch chat (IRC) / YouTube chat ─► velocity + mood + "clip it" ┼─► detector (per-channel baseline) ─► moment
Twitch clips API ─► viewer-made clips ──────────────────────────┘
moment ─► cut from buffer ─► Whisper (GPU) ─► Claude judge ─► render 9:16 (Hinglish captions, NVENC)
       ─► Claude critic (virality score) ─► autopilot / View page ─► YouTube / Instagram
```

## Setup
1. `python -m venv .venv` and `pip install -r requirements.txt`. Needs `ffmpeg` on PATH, and an NVIDIA GPU for
   Whisper and NVENC.
2. Copy `.env.example` to `.env` and fill it in. Required:
   - `MONGO_URI`: MongoDB Atlas URI including the database name. All data lives there.
   - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `PUBLIC_URL`, `SESSION_SECRET`, `ADMIN_EMAILS`: panel sign-in.
   - `AWS_BEARER_TOKEN_BEDROCK` (or IAM keys): Claude on Bedrock.
   - Optional: Twitch app keys (auto-finds top GTA VI streams), `TWITCH_OAUTH_TOKEN` (no ads).
3. `python run.py` (or `start.bat` on Windows). The panel listens on `127.0.0.1:8420`.
4. In the panel: **Accounts** to connect YouTube / Instagram, **Channels** to add streamers.

Run only one copy at a time. Two copies on the same database post every clip twice.

## YouTube from a server
YouTube blocks datacenter IPs (AWS etc.) with "Sign in to confirm you're not a bot". The panel then shows that
error on YouTube channels. To fix it:
1. Sign in to YouTube in a browser with a **spare** Google account.
2. Export cookies for youtube.com in Netscape format (e.g. the "Get cookies.txt LOCALLY" extension).
3. Copy the file to `data/youtube_cookies.txt` on the server (or set `YT_COOKIES_FILE`), then restart.
4. yt-dlp also needs a JavaScript runtime for YouTube: install [Deno](https://deno.com) on the server.

## Production
Runs on an EC2 GPU box behind Nginx (HTTPS) as `autosocial.service`. Deploy notes, server layout and open
items are in [docs/HANDOFF.md](docs/HANDOFF.md).

## Code map
`recorder.py` live recording · `chat.py` Twitch IRC · `ytchat.py` YouTube chat · `detector.py` scoring ·
`pipeline.py` processing chain · `judge.py` / `critic.py` Claude · `render.py` editor · `publisher.py` scheduler
and uploads · `db.py` MongoDB · `auth.py` Google sign-in · `server.py` + `static/` panel.
