# AutoSocial: handoff (2026-11-18)

## What it is
A 24/7 tool that watches Twitch and YouTube live streams (target: GTA VI, English + Hindi/Hinglish audience). It detects good moments, has Claude (Bedrock) judge, edit and critique them into vertical shorts, and auto-posts them to YouTube Shorts and Instagram Reels. A web panel manages it.

## Where it runs
- **Production:** EC2 `i-0ea5d1d7ccda4c677` (us-east-1, g6.2xlarge, NVIDIA L4, Ubuntu 26.04), public IP `32.200.86.177`. There is no Elastic IP, so a stop/start changes the IP (a reboot is fine).
- **Panel:** https://autosocial.aayushchouhan.in. Nginx handles HTTPS and proxies to the app on `127.0.0.1:8420`.
- **Access:** EC2 Instance Connect (`aws ec2-instance-connect send-ssh-public-key ...`, then `ssh ubuntu@IP` within 60 s).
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
- **YouTube is blocked from EC2** ("Sign in to confirm you're not a bot") for yt-dlp, streamlink and even the `/live` page, so YouTube creators don't record and their chat stays empty. YouTube recording now uses yt-dlp (not streamlink) and passes `data/youtube_cookies.txt` when it exists. To finish: put a cookies.txt from a spare Google account there, and install Deno (yt-dlp's JS runtime), then restart. Until then the panel shows the bot-check error on YouTube cards.
  - Tried on 2026-11-18 without cookies, all still bot-checked: Cloudflare WARP proxy (installed, now stopped and disabled: `warp-svc`, proxy mode on port 40000), every yt-dlp `player_client` (tv, web_safari, mweb, android_vr, web_embedded, ios) both direct and via WARP, and streamlink via WARP. Cookies (or a paid residential proxy) are the only route left. Deno 2.9.8 is installed at `/usr/local/bin/deno`.
- Google sign-in works (the owner signed in 2026-11-18).
- The YouTube channel "Call Of Gamerz" hit YouTube's daily `uploadLimitExceeded`. Consider fewer slots for it.
- The old Mumbai cluster still has the weak `admin` password. Delete or pause it once the new one has run fine for a few days.
- `/api/autopilot` was 3–4 s because of the latency. Re-check it after signing in; it should be fast now.

## Settings and behaviour the owner asked for (keep)
- **Content:** GTA VI only. Languages en and hi. YouTube creators are added manually and are prioritised.
- **Captions:** Hinglish (no Devanagari), captions only (no hook/info text or white boxes), never covering faces.
- **Clips:** kept raw and continuous (no cuts).
- **Posting:**
  - fully automatic; the autopilot bar is 46 (post scores above 45)
  - each clip goes to one social account, except clips scoring 75+, which go to every account
  - YouTube slots every 30 min
  - video files are deleted after upload
- **Panel:** the "View" page lists waiting clips, with "post to" buttons for any account.

## How to deploy a change
1. Locally: `tar --force-local -czf deploy.tgz autosocial/*.py autosocial/static --exclude=.impeccable`
2. Push the SSH key and copy `deploy.tgz` to `/tmp` on the server.
3. On the server: `cd ~/autosocial/app && sudo systemctl stop autosocial && tar xzf /tmp/deploy.tgz && sudo systemctl start autosocial`
4. Change settings through the panel or the `/api/settings` endpoint, not directly in the database.
