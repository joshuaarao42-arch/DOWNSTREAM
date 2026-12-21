"""URL allowlisting (SSRF protection) and a small in-memory rate limiter."""
from __future__ import annotations

import ipaddress
import re
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from urllib.parse import urljoin, urlsplit

from fastapi import HTTPException, Request

from . import config

# host suffix -> platform key
ALLOWED_DOMAINS: dict[str, str] = {
    "youtube.com": "youtube",
    "youtu.be": "youtube",
    "youtube-nocookie.com": "youtube",
    "tiktok.com": "tiktok",
    "facebook.com": "facebook",
    "fb.watch": "facebook",
    "fb.com": "facebook",
    "instagram.com": "instagram",
}

PLATFORM_LABELS = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "facebook": "Facebook",
    "instagram": "Instagram",
}

MAX_URL_LENGTH = 2048
_HOST_RE = re.compile(r"^[a-z0-9.-]+$")


class UnsafeURL(ValueError):
    """Raised when a URL is not on the allowlist or is malformed."""


def platform_for_host(host: str) -> str | None:
    host = host.lower().rstrip(".")
    for domain, platform in ALLOWED_DOMAINS.items():
        if host == domain or host.endswith("." + domain):
            return platform
    return None


def validate_url(raw: str) -> tuple[str, str]:
    """Return (normalised_url, platform) or raise UnsafeURL."""
    if not isinstance(raw, str):
        raise UnsafeURL("URL must be a string.")
    url = raw.strip()
    if not url:
        raise UnsafeURL("Please paste a video link.")
    if len(url) > MAX_URL_LENGTH:
        raise UnsafeURL("That link is too long.")
    if "://" not in url:
        url = "https://" + url
    if any(c in url for c in "\r\n\t \\"):
        raise UnsafeURL("That link contains invalid characters.")

    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        raise UnsafeURL("Only http(s) links are supported.")
    if parts.username or parts.password:
        raise UnsafeURL("Links with credentials are not allowed.")
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeURL("Invalid port in link.") from exc
    if port not in (None, 80, 443):
        raise UnsafeURL("Custom ports are not allowed.")

    host = (parts.hostname or "").lower().rstrip(".")
    if not host or not _HOST_RE.match(host):
        raise UnsafeURL("That link has an invalid host.")
    try:
        ipaddress.ip_address(host)
        raise UnsafeURL("IP address links are not allowed.")
    except ValueError:
        pass

    platform = platform_for_host(host)
    if platform is None:
        raise UnsafeURL("Only YouTube, TikTok, Facebook and Instagram links are supported.")

    normalised = f"https://{host}{parts.path or '/'}"
    if parts.query:
        normalised += f"?{parts.query}"
    return normalised, platform


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401
        return None


def resolve_short_link(url: str, user_agent: str, max_hops: int = 5) -> str:
    """Follow redirects manually, re-validating every hop against the allowlist.

    Used for short links (e.g. fb.watch) that yt-dlp only handles via its
    generic extractor, which we disable to prevent SSRF.
    """
    opener = urllib.request.build_opener(_NoRedirect)
    current = url
    for _ in range(max_hops):
        req = urllib.request.Request(current, method="GET", headers={"User-Agent": user_agent})
        try:
            resp = opener.open(req, timeout=10)
            resp.close()
            return current
        except urllib.error.HTTPError as err:
            location = err.headers.get("Location")
            if err.code in (301, 302, 303, 307, 308) and location:
                current, _ = validate_url(urljoin(current, location))
                continue
            return current
    return current


# --------------------------------------------------------------------------- #
# Rate limiting
# --------------------------------------------------------------------------- #
class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window: int) -> None:
        now = time.monotonic()
        if len(self._hits) > 5000:
            self.prune()
        bucket = self._hits[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            retry = int(window - (now - bucket[0])) + 1
            raise HTTPException(
                status_code=429,
                detail=f"Too many requests. Please wait {retry}s and try again.",
                headers={"Retry-After": str(retry)},
            )
        bucket.append(now)

    def prune(self) -> None:
        now = time.monotonic()
        for key in list(self._hits):
            bucket = self._hits[key]
            while bucket and now - bucket[0] > config.RATE_WINDOW_SECONDS:
                bucket.popleft()
            if not bucket:
                del self._hits[key]


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    if config.TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
