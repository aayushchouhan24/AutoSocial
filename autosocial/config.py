"""Paths, secrets (.env) and default runtime settings (editable from the panel)."""
import os
import shutil
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA = Path(os.getenv("DATA_DIR", str(ROOT / "data"))).resolve()
BUFFER_DIR = DATA / "buffer"      # rolling live segments per channel
CLIPS_DIR = DATA / "clips"        # raw extracted moment windows
RENDERS_DIR = DATA / "renders"    # finished vertical shorts
EXPORT_DIR = DATA / "export"      # ready-to-upload files for platforms without API access
ASSETS = ROOT / "assets"
SFX_DIR = ASSETS / "sfx"

for _d in (DATA, BUFFER_DIR, CLIPS_DIR, RENDERS_DIR, EXPORT_DIR, SFX_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# YouTube blocks datacenter IPs (AWS etc.) with "Sign in to confirm you're not a bot", and refuses video
# to AWS IPs even when signed in. What works: a cookies.txt (Netscape format) from a signed-in browser
# (spare Google account) PLUS a non-AWS exit IP, e.g. Cloudflare WARP in proxy mode:
#   YT_PROXY=http://127.0.0.1:40000
YT_COOKIES = Path(os.getenv("YT_COOKIES_FILE", "").strip() or DATA / "youtube_cookies.txt")
YT_PROXY = os.getenv("YT_PROXY", "").strip()
_YT_COOKIE_COPIES = DATA / "ytcookies"


def yt_cookie_args(tag="default"):
    """yt-dlp args for YouTube: proxy + cookies. Each process gets its own copy of the cookie file,
    since yt-dlp writes cookies back on exit and parallel writers would corrupt the shared file."""
    args = ["--proxy", YT_PROXY] if YT_PROXY else []
    if YT_COOKIES.is_file():
        _YT_COOKIE_COPIES.mkdir(parents=True, exist_ok=True)
        copy = _YT_COOKIE_COPIES / f"{tag}.txt"
        if not copy.exists() or copy.stat().st_mtime < YT_COOKIES.stat().st_mtime:
            shutil.copyfile(YT_COOKIES, copy)
            os.chmod(copy, 0o600)
        args += ["--cookies", str(copy)]
    return args


YT_BLOCKED_MSG = "Blocked by YouTube bot check: the YouTube cookies expired. Upload new ones in the sidebar."
YT_BLOCKED_HELP = "upload a cookies.txt with the sidebar link (YouTube cookies), no restart needed"

TWITCH_CLIENT_ID = os.getenv("TWITCH_CLIENT_ID", "").strip()
TWITCH_CLIENT_SECRET = os.getenv("TWITCH_CLIENT_SECRET", "").strip()
# Optional: OAuth token of a Turbo / subbed account so recordings have no ad breaks.
TWITCH_OAUTH_TOKEN = os.getenv("TWITCH_OAUTH_TOKEN", "").strip()

# AI provider: "bedrock" (AWS) or "anthropic" (direct API)
AI_PROVIDER = os.getenv("AI_PROVIDER", "bedrock").strip().lower()
# Separate from AWS_REGION on purpose: Claude isn't offered in every AWS region (e.g. ap-south-2).
AWS_REGION = os.getenv("BEDROCK_REGION", "us-east-1").strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "anthropic.claude-opus-5-5" if AI_PROVIDER == "bedrock" else "claude-opus-5-5")

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8420"))

FFMPEG = os.getenv("FFMPEG", shutil.which("ffmpeg") or "ffmpeg")
FFPROBE = os.getenv("FFPROBE", shutil.which("ffprobe") or "ffprobe")
PYTHON = sys.executable

YT_CLIENT_SECRET = DATA / "youtube_client_secret.json"

PER_SOURCE_KEYS = ("detect_threshold", "cooldown_sec", "max_queue_wait_min", "judge_min_confidence",
                   "critic_reject_below", "auto_approve_min_virality")


def per_source(cfg, key, channel):
    """A rejection-rule setting for this channel's source: `<key>_yt` for YouTube creators (logins
    starting with "yt-"), `<key>_twitch` otherwise. Falls back to the old shared `<key>`."""
    v = cfg.get(f"{key}_{'yt' if str(channel or '').startswith('yt-') else 'twitch'}")
    return cfg.get(key) if v is None else v


# Every key here shows up in the panel's Settings page.
DEFAULT_SETTINGS = {
    # --- what to watch
    # "Name | N" = priority game: its top N are always watched first
    "auto_categories": ["Grand Theft Auto VI | 10", "VALORANT", "Minecraft", "Fortnite", "Counter-Strike",
                        "Grand Theft Auto V", "Call of Duty: Modern Warfare 4", "Phantom Blade Zero"],
    "auto_top_n": 3,                 # top live streams per category
    "auto_languages": ["en", "hi"],
    "auto_min_viewers": 1500,
    "max_recorders": 24,
    "quality": "1080p60,1080p,best",
    "buffer_minutes": 120,
    # --- rejection rules, separate for Twitch and YouTube sources (see per_source)
    "detect_threshold_twitch": 5.0,          # live trigger score a moment needs
    "detect_threshold_yt": 5.0,
    "cooldown_sec_twitch": 180,              # quiet time after a clip on the same channel
    "cooldown_sec_yt": 180,
    "max_queue_wait_min_twitch": 20,         # clips waiting longer than this are dropped as stale
    "max_queue_wait_min_yt": 45,
    "judge_min_confidence_twitch": 0.5,      # AI judge must be at least this sure (0-1)
    "judge_min_confidence_yt": 0.5,
    "critic_reject_below_twitch": 30,        # critic's predicted score below this = flop, dropped
    "critic_reject_below_yt": 30,
    "auto_approve_min_virality_twitch": 46,  # autopilot posts clips scoring at least this
    "auto_approve_min_virality_yt": 46,
    # --- how the virality score is made, per source: weighted average of the critic's 8 factor scores
    "w_hook_2s_twitch": 3,
    "w_hook_2s_yt": 3,
    "w_clarity_twitch": 2.5,
    "w_clarity_yt": 2.5,
    "w_payoff_twitch": 2.5,
    "w_payoff_yt": 2.5,
    "w_pacing_twitch": 1,
    "w_pacing_yt": 1,
    "w_visual_twitch": 1,
    "w_visual_yt": 1,
    "w_loop_twitch": 0.5,
    "w_loop_yt": 0.5,
    "w_shareability_twitch": 1,
    "w_shareability_yt": 1,
    "w_packaging_twitch": 0.5,
    "w_packaging_yt": 0.5,
    "critic_score_boost_twitch": 2,          # added to the weighted average (keeps scores close to the critic's own)
    "critic_score_boost_yt": 2,
    "critic_rounds_twitch": 2,               # max auto re-edits per clip
    "critic_rounds_yt": 2,
    "critic_target_twitch": 78,              # stop editing once the score reaches this
    "critic_target_yt": 78,
    # --- live moment detection
    "max_clips_per_channel_hour": 4,   # per Twitch channel; your YouTube creators are not capped
    "chat_lag_sec": 6,
    "pre_sec": 150,                 # context: the AI reads this much stream before the moment
    "post_sec": 25,
    # --- AI story scan (finds quiet story/reaction moments chat spikes miss)
    "story_scan_enabled": True,
    "story_scan_channels": 6,        # biggest live streams scanned
    "story_scan_minutes": 10,        # how often each is scanned
    "story_scan_window": 180,        # seconds of stream read per scan
    "story_scan_min": 0.7,           # only moments the AI is this sure about
    # --- AI judge
    "claude_effort": "medium",
    "whisper_model": "large-v3",          # full model: noticeably better on Hindi/Hinglish than turbo
    "whisper_cpu_model": "small",
    "youtube_speech_language": "hi",  # your YouTube creators speak Hindi/Hinglish ("" = auto-detect)
    # --- virality critic + editor agents
    "critic_enabled": True,
    # --- edit
    "render_fps": 0,                 # 0 = match source (60 for 60fps streams)
    "caption_font": "Montserrat Black",
    "continuous_clip": True,         # one uncut take per clip (keeps full context)
    "text_overlays": False,          # hook / context / credit text on the video (off = captions only)
    "caption_words_per_chunk": 3,
    "caption_style": "clean",        # clean = phrase in white, normal case; karaoke = old yellow word-by-word
    "shorts_zooms": False,           # AI punch-in zooms in Shorts
    "sfx_enabled": True,
    # --- posting
    "auto_approve": True,            # autopilot: no manual approval needed
    "auto_approve_min_confidence": 0.85,
    # what things cost (USD), for the Costs page. Claude per 1M tokens: Opus 4.5 (the CLAUDE_MODEL in use)
    "price_claude_in": 5.0, "price_claude_out": 25.0, "price_claude_cache_read": 0.5, "price_claude_cache_write": 6.25,
    "price_polly_neural": 16.0, "price_polly_generative": 30.0,         # per 1M characters
    "price_server_hour": 0.8048,        # EC2 g6.xlarge on-demand, us-east-1
    "price_disk_month": 24.0,           # 300 GB gp3 at $0.08/GB-month (3000 IOPS / 125 MB/s included)
    "price_ip_hour": 0.005,             # public IPv4
    "price_s3_gb_month": 0.023,         # S3 Standard
    "credits_total": 0,                 # AWS credits you were given (USD), for "credits left" (0 = not set)
    "credits_since": "",                # date they started, YYYY-MM-DD
    "server_since": 1795063001,         # current server launched 2026-11-19 04:36 UTC; hours are counted from here
    "max_clip_age_hours": 24,
    "editor_review_rounds": 1,       # Editor: remakes after the final review falls short (each costs a full render)
    "editor_review_min": 75,         # Editor: review score that passes without a remake
    "queue_max": 30,                 # waiting clips kept; the lowest-scoring extras are deleted
    "queue_low_score": 70,           # once half the queue scores all_channels_min_score+, clips under this are deleted
    "queue_full_min_confidence": 0.9,   # with a full queue, only clips the judge is this sure about get rendered
    "all_channels_min_score": 75,    # clips this good post to EVERY channel (others: one channel each)        # don't post clips older than this (hype fades)
    # --- analysis
    "dead_air_cut": True,            # auto-remove silent, static gaps inside a clip
    "dead_air_min_sec": 1.4,
    # --- Director: one long video per YouTube channel per day + extra Shorts, from past streams/gameplay
    "dir_enabled": True,
    "dir_auto_post": False,          # long videos post only after you approve them on the Director page
    "dir_post_time": "14:30",        # UTC (= 20:00 IST); planned 5 h before
    "dir_video_minutes": 10,         # target length of the long videos
    "dir_min_segment_score": 45,     # library moments below this are dropped
    "dir_min_video_score": 55,       # critic's predicted score a long video needs to be made
    "dir_twitch_min_views": 1500,    # Twitch clips need this many views (your watched channels: any)
    "dir_youtube_scans_per_day": 24, # past streams/VODs/gameplay videos watched (transcribed + scouted) per day
    "dir_scan_hours": 4,             # hours of each stream transcribed: its most active parts
    "dir_voice_engine": "chatterbox",  # chatterbox-turbo | chatterbox | qwen | polly (open-source ones run on the GPU)
    "dir_voice_ref": "",             # narrator voice to clone (wav); empty = data/voices/narrator.wav
    "dir_voice_instruct": "Energetic young American male gaming YouTuber, playful and a bit sarcastic, natural pauses",
    "dir_voice_emotion": 0.7,        # chatterbox: 0 flat ... 1 very expressive
    "dir_voice_tempo": 1.0,          # default narrator speed
    # each YouTube channel its own narrator: channel | engine | voice file in data/voices | speed | pitch (semitones)
    # channel | engine | voice file in data/voices (empty = engine's own voice) | speed | pitch | emotion | pacing (cfg)
    "dir_voices": ["Virtual Replay | chatterbox | | 0.75 | 0 | 0.7 | 0.35",
                   "GTA6 Moments | chatterbox | | 1.0 | 0 | 0.55 | 0.22",
                   "Call Of Gamerz | chatterbox | | 0.75 | 0 | 0.7 | 0.35"],
    "dir_voice": "Matthew",          # AWS Polly voice (only when the engine is polly)
    "dir_captions": False,           # word captions in long videos (off: GTA shows its own subtitles)
    "dir_make_shorts": True,         # strong standalone moments also become Shorts
    "dir_short_min_score": 62,
}
