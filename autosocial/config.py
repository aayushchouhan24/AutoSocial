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
#   YT_PROXY=socks5://127.0.0.1:40000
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


YT_BLOCKED_MSG = "Blocked by YouTube bot check. Needs a cookies file."
YT_BLOCKED_HELP = f"put a YouTube cookies.txt at {YT_COOKIES} and restart (see README)"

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
YT_TOKEN = DATA / "youtube_token.json"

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
    # --- live moment detection
    "detect_threshold": 4.0,
    "cooldown_sec": 90,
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
    "judge_min_confidence": 0.6,
    "whisper_model": "large-v3",          # full model: noticeably better on Hindi/Hinglish than turbo
    "whisper_cpu_model": "small",
    "youtube_speech_language": "hi",  # your YouTube creators speak Hindi/Hinglish ("" = auto-detect)
    # --- virality critic + editor agents
    "critic_enabled": True,
    "critic_rounds": 2,              # max auto re-edits per clip
    "critic_target": 78,             # stop editing once the predicted score reaches this
    "auto_approve_min_virality": 46,   # post clips scoring above 45
    "critic_reject_below": 35,       # auto-reject predicted flops (manual clips are never auto-rejected)
    # --- edit
    "render_fps": 0,                 # 0 = match source (60 for 60fps streams)
    "caption_font": "Montserrat Black",
    "continuous_clip": True,         # one uncut take per clip (keeps full context)
    "text_overlays": False,          # hook / context / credit text on the video (off = captions only)
    "caption_words_per_chunk": 2,
    "sfx_enabled": True,
    # --- posting
    "auto_approve": True,            # autopilot: no manual approval needed
    "auto_approve_min_confidence": 0.85,
    "max_clip_age_hours": 24,
    "all_channels_min_score": 75,    # clips this good post to EVERY channel (others: one channel each)        # don't post clips older than this (hype fades)
    # --- analysis
    "dead_air_cut": True,            # auto-remove silent, static gaps inside a clip
    "dead_air_min_sec": 1.4,
}
