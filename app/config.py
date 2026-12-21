"""Runtime configuration, all overridable with environment variables."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


ON_VERCEL = os.getenv("VERCEL") == "1"
ROOT_DIR = Path(__file__).resolve().parent.parent

# Scratch space for downloads (Vercel only allows writing to /tmp).
DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR", Path(tempfile.gettempdir()) / "downstream"))

# Local dev only: serve ./public from FastAPI. On Vercel the CDN serves ./public.
PUBLIC_DIR = ROOT_DIR / "public"
SERVE_STATIC = _bool("SERVE_STATIC", not ON_VERCEL)

ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]

# Per-instance limits. Defaults are tuned for Vercel Hobby (300 s per request,
# limited /tmp space); raise them on Pro or when self-hosting.
MAX_CONCURRENT_DOWNLOADS = _int("MAX_CONCURRENT_DOWNLOADS", 2 if ON_VERCEL else 3)
MAX_FILESIZE_MB = _int("MAX_FILESIZE_MB", 400 if ON_VERCEL else 1024)
MAX_DURATION_SECONDS = _int("MAX_DURATION_SECONDS", 90 * 60 if ON_VERCEL else 3 * 60 * 60)
INSPECT_TIMEOUT = _int("INSPECT_TIMEOUT", 45)
# Time allowed for fetching + merging on the server, leaving room to send the file.
DOWNLOAD_TIMEOUT = _int("DOWNLOAD_TIMEOUT", 200 if ON_VERCEL else 15 * 60)
STALE_TMP_SECONDS = _int("STALE_TMP_SECONDS", 20 * 60)

RATE_WINDOW_SECONDS = _int("RATE_WINDOW_SECONDS", 60)
RATE_INSPECT = _int("RATE_INSPECT", 20)
RATE_DOWNLOAD = _int("RATE_DOWNLOAD", 8)
TRUST_PROXY = _bool("TRUST_PROXY", True)

# Cookies for yt-dlp: either a file path, the Netscape cookies.txt text itself,
# or base64 of it in YTDLP_COOKIES_B64. Helps with YouTube bot checks / Instagram.
YTDLP_COOKIES = os.getenv("YTDLP_COOKIES", "")
YTDLP_COOKIES_B64 = os.getenv("YTDLP_COOKIES_B64", "")
YTDLP_PROXY = os.getenv("YTDLP_PROXY", "")
# Deno release fetched at runtime when no deno binary is bundled (Vercel).
DENO_VERSION = os.getenv("DENO_VERSION", "2.9.8").lstrip("v")
