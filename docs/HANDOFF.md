# AutoSocial: handoff (2026-11-18)

## What it is
A 24/7 tool that watches Twitch and YouTube live streams (target: GTA VI, English + Hindi/Hinglish audience). It detects good moments, has Claude (Bedrock) judge, edit and critique them into vertical shorts, and auto-posts them to YouTube Shorts and Instagram Reels. A web panel manages it.

## Where it runs
- **Production:** EC2 `i-0b882feec603d5e07` (us-east-1b, g6.xlarge, NVIDIA L4, Ubuntu 26.04, driver 595), public IP `54.158.31.168`. There is no Elastic IP, so a stop/start changes the IP (a reboot is fine): then update the Route 53 A record for `autosocial.aayushchouhan.in`.
- **2026-11-19:** the old server `i-0ea5d1d7ccda4c677` died (terminated, no snapshot) and was rebuilt here from scratch. Queued clips' video files were lost; the publisher now skips clips whose file is missing.
- **Rebuild:** config files are in `deploy/` (systemd unit, `gpu.conf`, Nginx site). See the memory notes / this file's "Rebuild" steps: apt `nvidia-headless-595-server-open nvidia-utils-595-server ffmpeg nginx certbot python3-certbot-nginx python3-venv`, Deno 2.9.8, `cloudflare-warp` (set `mode proxy` + `proxy port 40000` BEFORE `connect`), venv `pip install "yt-dlp[default]" -r requirements.txt`, copy `.env` + `data/youtube_cookies.txt` + `data/youtube_client_secret.json`, reboot, `certbot --nginx -d autosocial.aayushchouhan.in`.
- **Panel:** https://autosocial.aayushchouhan.in. Nginx handles HTTPS and proxies to the app on `127.0.0.1:8420`.
- **Access:** `ssh -i autosocial.pem ubuntu@54.158.31.168` (key pair `autosocial2`).
- **App layout:**
  - code: `/home/ubuntu/autosocial/app`
  - virtualenv: `/home/ubuntu/autosocial/venv`
  - service: `autosocial.service`, plus drop-in `gpu.conf` (CUDA lib path)
  - secrets: app `.env`
- **Local PC copy is stopped.** Never run local and EC2 at the same time, or clips get posted twice.

## Done in this session
1. **MongoDB only.** SQLite is removed. `autosocial/db.py` is rewritten on pymongo.
   - Collections: `channels`, `moments`, `posts`, `accounts`, `settings`, `logs` (7-day TTL), `users`, `counters`. Integer `id` = `_id`.
   - Helpers: `find`, `find_one`, `count`, `exists`, `insert`, `update`, `delete`, `jl`, `moment`, `update_moment`, `settings`, `set_settings`, `add_log`, `logs`, `user`, `login_user`.
   - All old data was imported on first start (38 channels, 347 clips, 34 posts, 5 accounts).
   - The old GridFS snapshot `autosocial_state` is kept as a backup. Code backup: `~/autosocial/code-backup-before-mongo.tgz`.
   - **2026-11-18: moved to a new Atlas cluster `autosocial.ejmnui7` in AWS us-east-1** (same region as EC2, ~0.6 ms ping, was ~240 ms). Database `AutoSocial`, user `aayushchouhan24_db_user`. All collections copied, counts verified. EC2 IP `32.200.86.177` is on its Network Access list (update it if the IP changes).
   - The old Mumbai cluster `sheryianseditor.q0bjlzb` (DB `AutoSocial`) is untouched and kept as a backup. Old `.env` backup: `~/autosocial/env-before-new-atlas-*.bak`.
   - The latency workarounds (30 s settings cache, background writers for clips and logs, scheduler DB work off the event loop) are still in the code. They're harmless now.
2. **Google login** (`autosocial/auth.py`) replaces Nginx Basic Auth.
   - `/auth/login`, `/auth/callback` and `/auth/logout`, with a signed session cookie.
   - The `users.hasAccess` flag gates the panel. Signed-out visitors get the sign-in page; users without access get "Access denied" (403 page, or 401/403 JSON for `/api` and `/media`). The websocket is gated too.
   - `ADMIN_EMAILS` in `.env` = always access + admin (set to the owner's email).
   - The panel has a **Users** page (admins only) to toggle access or admin. Flipping `hasAccess` in Atlas applies within 5 s.
   - `.env` keys: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (Web client, redirect `https://autosocial.aayushchouhan.in/auth/callback`), `PUBLIC_URL`, `SESSION_SECRET`, `ADMIN_EMAILS`.
   - Nginx `auth_basic` lines were removed (backup `~/autosocial/nginx-autosocial.bak`).

## Open items
- **YouTube recording works (2026-11-18)** via cookies + Cloudflare WARP. AWS IPs get a bot check, and even with cookies YouTube refuses video to AWS IPs, so both are needed:
  - `data/youtube_cookies.txt` (chmod 600): cookies of a signed-in Google account. yt-dlp gets a per-process copy in `data/ytcookies/`. When they expire, YouTube cards show "Blocked by YouTube bot check": export fresh ones (incognito, then close the window) and replace the file.
  - Cloudflare WARP (`warp-svc`, enabled at boot) in **proxy mode** on `127.0.0.1:40000`; only YouTube uses it via `YT_PROXY=http://127.0.0.1:40000` in `.env`. Never switch WARP to full-tunnel mode: it would reroute SSH and the whole server.
  - Deno 2.9.8 at `/usr/local/bin/deno` and `yt-dlp-ejs` in the venv (yt-dlp's YouTube challenge solver).
  - YouTube recording uses yt-dlp (Twitch still uses streamlink).
- Google sign-in works (the owner signed in 2026-11-18).
- The YouTube channel "Call Of Gamerz" hit YouTube's daily `uploadLimitExceeded`. Consider fewer slots for it.
- The old Mumbai cluster still has the weak `admin` password. Delete or pause it once the new one has run fine for a few days.
- `/api/autopilot` was 3–4 s because of the latency. Re-check it after signing in; it should be fast now.

## Rejection rules (2026-11-18)
A clip is dropped at the first rule it fails. Each rule has a Twitch and a YouTube value (`<key>_twitch` / `<key>_yt`, read through `config.per_source`), edited in Settings → Rejection rules:
1. `detect_threshold` live trigger score (YouTube sources with no chat use 0.7x of it)
2. `cooldown_sec` between clips on one channel
3. `max_queue_wait_min` stale clips are dismissed (Twitch 20, YouTube 45). In the 24h before this change 146 Twitch clips died here, more than any other rule: the pipeline queue is the real bottleneck.
4. language not in `auto_languages`
5. `judge_min_confidence` and the AI judge's keep/drop
6. `critic_reject_below` predicted flop
7. `auto_approve_min_virality` autopilot bar
The old shared keys (`detect_threshold`, `judge_min_confidence`, ...) are only a fallback now.

**Virality score** (`critic.weighted_score`): the critic scores 8 factors 0-100; the score used by rules 6-7 is their weighted average (`w_<factor>_twitch/_yt`) plus `critic_score_boost_*` (default +2, which reproduced the old pass rate: 49 vs 48 of 80 past clips at the 46 bar). The critic's own overall number is kept as `ai_score`. `critic_rounds_*` (owner had 1) and `critic_target_*` are per source too.

## Settings and behaviour the owner asked for (keep)
- **Content:** GTA VI only. Languages en and hi. YouTube creators are added manually and are prioritised.
- **Facecam:** in the stacked layout the top panel is cropped around the detected face (`fcx/fcy/fw/fh` in the channel's facecam), not just the centre of the webcam box.
- **Captions:** Hinglish (no Devanagari), captions only (no hook/info text or white boxes), never covering faces.
- **Clips:** kept raw and continuous (no cuts).
- **Posting:**
  - fully automatic; the autopilot bar is 46 (post scores above 45)
  - each clip goes to one social account, except clips scoring 75+, which go to every account
  - YouTube slots every 30 min; Instagram (technoaayush24) 11 slots a day, every 90 min 08:00-23:00 IST (stored in UTC: 02:30 ... 17:30)
  - video files are deleted after upload
- **Panel:** the "View" page lists waiting clips, with "post to" buttons for any account.

## How to deploy a change
Pushing to `main` deploys. `.githooks/pre-push` (enable once per clone: `git config core.hooksPath .githooks`):
1. Refuses the push if AWS isn't logged in (`aws login`).
2. Runs `deploy/deploy.sh <old> <new>`: EC2 Instance Connect with your AWS login (no .pem), copies only the
   changed files under `autosocial/`, `assets/`, `run.py`, `requirements.txt` (pip install if it changed), backs
   up what it replaces to `~/autosocial/deploy-backups/<time>/`, restarts and waits for the panel to answer.
3. Refuses if a server file was changed outside git (`FORCE_DEPLOY=1` overrides). If the deploy fails, the push
   is blocked. `SKIP_DEPLOY=1 git push` pushes without deploying (still needs AWS login).
`deploy/deploy.sh --check` only tests AWS login + SSH. Other branches push without deploying.
4. Change settings through the panel or the `/api/settings` endpoint, not directly in the database.
