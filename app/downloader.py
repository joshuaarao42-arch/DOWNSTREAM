"""yt-dlp integration: metadata inspection, background downloads, cleanup."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

import yt_dlp
from yt_dlp.utils import DownloadError, ExtractorError

from . import config
from .security import PLATFORM_LABELS, resolve_short_link, validate_url

log = logging.getLogger("downstream")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
]

FORMAT_LABELS = {
    "1080p": ("Full HD 1080p", "video", "mp4", 1080),
    "720p": ("HD 720p", "video", "mp4", 720),
    "480p": ("SD 480p", "video", "mp4", 480),
    "best": ("Best MP4", "video", "mp4", None),
    "mp3": ("MP3 Audio", "audio", "mp3", None),
    "m4a": ("M4A Audio (HQ)", "audio", "m4a", None),
}


class UserFacingError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def friendly_error(exc: BaseException) -> UserFacingError:
    msg = str(exc).lower()
    table = [
        (("not a bot", "sign in to confirm you"),
         "YouTube is blocking this server with a bot check. The site owner needs to add YouTube cookies "
         "(YTDLP_COOKIES_B64). See the README.", 503),
        (("private", "login required", "log in", "requested content is not available", "rate-limit reached"),
         "This video is private or requires login. Only public videos can be downloaded.", 403),
        (("age-restricted", "age restricted", "confirm your age", "inappropriate for some users", "age-gated"),
         "This video is age-restricted and can't be downloaded without an account.", 403),
        (("not available in your country", "geo-restrict", "geo restrict", "not available in your region", "blocked it in your"),
         "This video is geo-restricted and isn't available from our server's region.", 451),
        (("unsupported url", "no suitable extractor"),
         "That link doesn't point to a supported video. Try copying the share link again.", 400),
        (("video unavailable", "removed", "does not exist", "404", "has been deleted", "not found"),
         "This video is unavailable. It may have been removed or the link is wrong.", 404),
        (("live event", "is live", "premiere"),
         "Live streams and premieres can't be downloaded until they finish.", 400),
        (("file is larger than", "max-filesize", "too large"),
         f"This video is larger than the {config.MAX_FILESIZE_MB} MB limit.", 413),
        (("unable to connect", "connection refused", "name or service not known", "tunnel connection failed",
          "network is unreachable", "403: forbidden", "http error 403"),
         "Our server couldn't reach the platform right now. Please try again shortly.", 502),
        (("timed out", "timeout"),
         "The platform took too long to respond. Please try again.", 504),
        (("429", "too many requests"),
         "The platform is rate-limiting our server. Please try again in a minute.", 503),
        (("ffmpeg",),
         "Media processing failed on the server (ffmpeg).", 500),
    ]
    for needles, text, status in table:
        if any(n in msg for n in needles):
            return UserFacingError(text, status)
    return UserFacingError("We couldn't process this link. Please check it and try again.", 502)


def sanitize_filename(name: str, fallback: str = "downstream-video") -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name[:120].rstrip(" .") or fallback)


@lru_cache(maxsize=1)
def _extractors():
    from yt_dlp.extractor import gen_extractor_classes
    return [ie for ie in gen_extractor_classes() if ie.ie_key() != "Generic"]


def has_dedicated_extractor(url: str) -> bool:
    return any(ie.suitable(url) for ie in _extractors())


def _ensure_exec(path: Optional[str]) -> Optional[str]:
    """Bundled binaries can lose their exec bit when packaged; copy to /tmp and chmod if so."""
    if not path or not Path(path).is_file():
        return None
    if os.access(path, os.X_OK):
        return path
    dest = Path(tempfile.gettempdir()) / "downstream-bin" / Path(path).name
    try:
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        dest.chmod(0o755)
        return str(dest)
    except OSError:
        return None


@lru_cache(maxsize=1)
def ffmpeg_path() -> Optional[str]:
    """System ffmpeg if present, otherwise the static build shipped by imageio-ffmpeg."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return _ensure_exec(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:  # noqa: BLE001
        log.warning("ffmpeg not available: merging and MP3 conversion will fail")
        return None


_deno_cache: Optional[str] = None
_deno_lock = threading.Lock()


def deno_path(download: bool = False) -> Optional[str]:
    """Deno runtime used by yt-dlp for YouTube.

    Looks for an installed binary first (local dev, Docker). Vercel's Python bundle
    drops pip-installed executables, so with download=True we fetch the official
    release into /tmp once per instance (about 40 MB, a few seconds on a cold start).
    """
    global _deno_cache
    if _deno_cache and Path(_deno_cache).is_file():
        return _deno_cache
    found = shutil.which("deno")
    if not found:
        try:
            import deno
            found = _ensure_exec(deno.find_deno_bin())
        except Exception:  # noqa: BLE001
            found = None
    if not found:
        for entry in sys.path:
            found = _ensure_exec(str(Path(entry) / "bin" / "deno")) if entry else None
            if found:
                break
    if not found and download:
        found = _download_deno()
    if found:
        _deno_cache = found
    return found


def _download_deno() -> Optional[str]:
    import platform
    import urllib.request
    import zipfile

    arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(platform.machine().lower())
    if sys.platform != "linux" or not arch:
        return None
    dest_dir = Path(tempfile.gettempdir()) / "downstream-bin"
    dest = dest_dir / "deno"
    with _deno_lock:
        if dest.is_file() and os.access(dest, os.X_OK):
            return str(dest)
        url = (f"https://github.com/denoland/deno/releases/download/v{config.DENO_VERSION}/"
               f"deno-{arch}-unknown-linux-gnu.zip")
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            zpath = dest_dir / "deno.zip"
            started = time.monotonic()
            with urllib.request.urlopen(url, timeout=30) as resp, zpath.open("wb") as fh:
                shutil.copyfileobj(resp, fh, 1024 * 1024)
            with zipfile.ZipFile(zpath) as zf:
                zf.extract("deno", dest_dir)
            zpath.unlink(missing_ok=True)
            dest.chmod(0o755)
            log.info("downloaded deno %s in %.1fs", config.DENO_VERSION, time.monotonic() - started)
            return str(dest)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not download deno (%s): some YouTube formats may be missing", exc)
            return None


@lru_cache(maxsize=1)
def cookies_file() -> Optional[str]:
    raw = config.YTDLP_COOKIES.strip()
    text = None
    if config.YTDLP_COOKIES_B64:
        try:
            text = base64.b64decode(config.YTDLP_COOKIES_B64).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            log.warning("YTDLP_COOKIES_B64 is not valid base64")
    elif raw and ("\t" in raw or raw.startswith("# ")):
        text = raw
    elif raw and Path(raw).exists():
        return raw
    if not text:
        return None
    path = Path(tempfile.gettempdir()) / "downstream-cookies.txt"
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    path.chmod(0o600)
    return str(path)


def base_opts(user_agent: Optional[str] = None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "playlist_items": "1",
        "socket_timeout": 20,
        "retries": 3,
        "fragment_retries": 5,
        "extractor_retries": 2,
        "concurrent_fragment_downloads": 4,
        "http_chunk_size": 10 * 1024 * 1024,
        "geo_bypass": True,
        "cachedir": False,
        "restrictfilenames": True,
        # Never fall back to the generic extractor: blocks SSRF via arbitrary pages.
        "allowed_extractors": ["default", "-generic"],
        "http_headers": {"User-Agent": user_agent or random.choice(USER_AGENTS)},
    }
    if ffmpeg_path():
        opts["ffmpeg_location"] = ffmpeg_path()
    if deno_path():
        opts["js_runtimes"] = {"deno": {"path": deno_path()}}
    if cookies_file():
        opts["cookiefile"] = cookies_file()
    if config.YTDLP_PROXY:
        opts["proxy"] = config.YTDLP_PROXY
    return opts


def prepare_url(raw: str) -> tuple[str, str, str]:
    """Validate and, for short links, resolve redirects safely. Returns (url, platform, ua)."""
    url, platform = validate_url(raw)
    ua = random.choice(USER_AGENTS)
    if platform == "youtube":
        deno_path(download=True)
    if not has_dedicated_extractor(url):
        url = resolve_short_link(url, ua)
        url, platform = validate_url(url)
        if not has_dedicated_extractor(url):
            raise UserFacingError("That link doesn't point to a supported video. Try the full share link.", 400)
    return url, platform, ua


def _first_entry(info: dict) -> dict:
    if info.get("_type") in ("playlist", "multi_video") or "entries" in info:
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise UserFacingError("No downloadable video was found at that link.", 404)
        return entries[0]
    return info


def _is_vertical(info: dict) -> bool:
    w, h = info.get("width"), info.get("height")
    return bool(w and h and h > w)


def _short_side(fmt: dict) -> Optional[int]:
    w, h = fmt.get("width"), fmt.get("height")
    if w and h:
        return min(w, h)
    return h


def _thumbnail(info: dict) -> Optional[str]:
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = [t for t in (info.get("thumbnails") or []) if t.get("url")]
    return thumbs[-1]["url"] if thumbs else None


def build_format_options(info: dict) -> tuple[list[dict], Optional[int]]:
    formats = info.get("formats") or []
    video_sides = [s for f in formats if f.get("vcodec") not in (None, "none") for s in [_short_side(f)] if s]
    max_side = max(video_sides) if video_sides else _short_side(info)
    has_audio = any(f.get("acodec") not in (None, "none") for f in formats) or not formats

    def est(target: Optional[int], kind: str) -> Optional[int]:
        def size(f):
            return f.get("filesize") or f.get("filesize_approx")
        if kind == "audio":
            audios = [f for f in formats if f.get("vcodec") == "none" and size(f)]
            return max((size(f) for f in audios), default=None)
        vids = [f for f in formats if f.get("vcodec") not in (None, "none") and size(f)
                and (target is None or (_short_side(f) or 0) <= target)]
        if not vids:
            return None
        best = max(vids, key=lambda f: ((_short_side(f) or 0), size(f)))
        audio = est(None, "audio") if best.get("acodec") == "none" else 0
        return size(best) + (audio or 0)

    options = []
    for fid, (label, kind, ext, target) in FORMAT_LABELS.items():
        if kind == "audio":
            available = has_audio
        elif target is None:
            available = True
        else:
            available = max_side is None or max_side >= int(target * 0.9)
        options.append({"id": fid, "label": label, "kind": kind, "ext": ext,
                        "available": available, "est_size": est(target, kind) if available else None})
    return options, max_side


def format_selector(fmt: str, vertical: bool) -> dict[str, Any]:
    dim = "width" if vertical else "height"
    target = FORMAT_LABELS[fmt][3]
    if fmt == "mp3":
        return {"format": "bestaudio/best",
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]}
    if fmt == "m4a":
        return {"format": "bestaudio[ext=m4a]/bestaudio/best",
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]}
    if target:
        f = (f"bv*[{dim}<={target}][ext=mp4]+ba[ext=m4a]/bv*[{dim}<={target}]+ba/"
             f"b[{dim}<={target}][ext=mp4]/b[{dim}<={target}]/bv*+ba/b")
    else:
        f = "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b[ext=mp4]/b"
    return {"format": f, "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}]}


# --------------------------------------------------------------------------- #
# Inspect
# --------------------------------------------------------------------------- #
def _inspect_sync(raw_url: str) -> dict:
    url, platform, ua = prepare_url(raw_url)
    try:
        with yt_dlp.YoutubeDL({**base_opts(ua), "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
    except (DownloadError, ExtractorError) as exc:
        raise friendly_error(exc) from exc
    info = _first_entry(info or {})
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise UserFacingError("Live streams and premieres can't be downloaded until they finish.")
    options, max_side = build_format_options(info)
    return {
        "url": url,
        "platform": platform,
        "platform_label": PLATFORM_LABELS[platform],
        "id": info.get("id"),
        "title": info.get("title") or info.get("description", "")[:80] or "Untitled video",
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id"),
        "thumbnail": _thumbnail(info),
        "duration": info.get("duration"),
        "view_count": info.get("view_count"),
        "max_height": max_side,
        "formats": options,
    }


async def inspect(raw_url: str) -> dict:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_inspect_sync, raw_url), config.INSPECT_TIMEOUT)
    except asyncio.TimeoutError as exc:
        raise UserFacingError("The platform took too long to respond. Please try again.", 504) from exc


# --------------------------------------------------------------------------- #
# Streaming download (stateless: one request does fetch → merge → send)
# --------------------------------------------------------------------------- #
# Wire format of POST /api/download (application/octet-stream):
#   {"type":"progress", ...}\n   (repeated)       {"type":"ping"}\n  (keep-alive)
#   {"type":"error","detail":"..."}\n              (then the stream ends)
#   {"type":"file","filename":"...","size":N,"mime":"..."}\n  followed by exactly N bytes


@dataclass
class Job:
    url: str
    fmt: str
    dir: Path
    emit: Callable[[str, Any], None]
    state: str = "queued"
    progress: float = 0.0
    message: str = "Waiting for a free slot…"
    downloaded_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    speed: Optional[float] = None
    eta: Optional[int] = None
    cancel: threading.Event = field(default_factory=threading.Event)
    _streams: list = field(default_factory=list)
    _n_streams: int = 1
    _last_emit: float = 0.0

    def snapshot(self) -> dict:
        return {"type": "progress", "state": self.state, "progress": round(self.progress, 1),
                "message": self.message, "downloaded_bytes": self.downloaded_bytes,
                "total_bytes": self.total_bytes, "speed": self.speed, "eta": self.eta}

    def push(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_emit >= 0.3:
            self._last_emit = now
            self.emit("progress", self.snapshot())


def _line(obj: dict) -> bytes:
    return (json.dumps(obj, separators=(",", ":")) + "\n").encode()


def _progress_hook(job: Job):
    def hook(d: dict) -> None:
        if job.cancel.is_set():
            raise DownloadError("Cancelled")
        if d.get("status") == "downloading":
            fname = d.get("filename")
            if fname and fname not in job._streams:
                job._streams.append(fname)
            idx = max(0, len(job._streams) - 1)
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            span = 90.0 / max(job._n_streams, 1)
            job.progress = min(90.0, idx * span + ((done / total) if total else 0.0) * span)
            job.downloaded_bytes, job.total_bytes = done, total
            job.speed, job.eta = d.get("speed"), d.get("eta")
            part = f" ({idx + 1}/{job._n_streams})" if job._n_streams > 1 else ""
            job.state, job.message = "downloading", f"Downloading{part}…"
            if config.MAX_FILESIZE_MB and total and total > config.MAX_FILESIZE_MB * 1024 * 1024:
                raise DownloadError("File is larger than max-filesize")
            job.push()
    return hook


def _pp_hook(job: Job):
    def hook(d: dict) -> None:
        if d.get("status") != "started":
            return
        name = d.get("postprocessor", "")
        if name == "Merger":
            job.state, job.message, job.progress = "merging", "Merging video and audio…", 92.0
        elif name == "FFmpegExtractAudio":
            job.state, job.message, job.progress = "processing", "Converting audio…", 93.0
        elif name.startswith("FFmpeg"):
            job.state, job.message, job.progress = "processing", "Finalising file…", 96.0
        else:
            return
        job.push(force=True)
    return hook


def _resolve_raw(ydl, url: str) -> dict:
    """Extract without processing, following url / playlist results to one video."""
    info = ydl.extract_info(url, download=False, process=False) or {}
    for _ in range(4):
        kind = info.get("_type", "video")
        if kind in ("url", "url_transparent"):
            if str(info.get("url", "")).startswith("http"):
                validate_url(info["url"])
            info = ydl.extract_info(info["url"], download=False, process=False, ie_key=info.get("ie_key")) or {}
        elif kind in ("playlist", "multi_video"):
            first = next(iter(info.get("entries") or []), None)
            if not first:
                raise UserFacingError("No downloadable video was found at that link.", 404)
            info = first
        else:
            return info
    return info


def _download_sync(job: Job) -> tuple[Path, str]:
    url, _platform, ua = prepare_url(job.url)
    opts = {
        **base_opts(ua),
        "outtmpl": str(job.dir / "%(id).60s.%(ext)s"),
        "paths": {"home": str(job.dir), "temp": str(job.dir)},
        "progress_hooks": [_progress_hook(job)],
        "postprocessor_hooks": [_pp_hook(job)],
    }
    if config.MAX_FILESIZE_MB:
        opts["max_filesize"] = config.MAX_FILESIZE_MB * 1024 * 1024
    job.state, job.message, job.progress = "downloading", "Connecting to platform…", 2.0
    job.push(force=True)
    try:
        with yt_dlp.YoutubeDL(opts) as probe:
            info = _resolve_raw(probe, url)
            # Platforms such as TikTok set cookies while extracting and refuse the
            # media URL (HTTP 403) without them, so carry them into the download.
            session_cookies = list(probe.cookiejar)
        if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
            raise UserFacingError("Live streams and premieres can't be downloaded until they finish.")
        duration = info.get("duration") or 0
        if config.MAX_DURATION_SECONDS and duration > config.MAX_DURATION_SECONDS:
            raise UserFacingError(f"Videos longer than {config.MAX_DURATION_SECONDS // 60} minutes aren't supported.")
        formats = info.get("formats") or []
        vertical = _is_vertical(info) or _is_vertical(
            max((f for f in formats if f.get("width") and f.get("height")),
                key=lambda f: f["width"] * f["height"], default={}))
        video_only = any(f.get("vcodec") not in (None, "none") and f.get("acodec") == "none" for f in formats)
        job._n_streams = 2 if (FORMAT_LABELS[job.fmt][1] == "video" and video_only) else 1
        job.message = "Downloading…"
        job.push(force=True)
        with yt_dlp.YoutubeDL({**opts, **format_selector(job.fmt, vertical)}) as ydl:
            for cookie in session_cookies:
                ydl.cookiejar.set_cookie(cookie)
            ydl.process_ie_result(info, download=True)
    except (DownloadError, ExtractorError) as exc:
        if job.cancel.is_set():
            raise UserFacingError("Download cancelled.", 499) from exc
        raise friendly_error(exc) from exc

    files = [p for p in job.dir.iterdir()
             if p.is_file() and not p.name.endswith((".part", ".ytdl", ".temp", ".json")) and ".temp." not in p.name]
    if not files:
        raise UserFacingError("The download finished but no file was produced.", 500)
    final = max(files, key=lambda p: p.stat().st_size)
    return final, f"{sanitize_filename(info.get('title') or '')}{final.suffix}"


def sweep_stale_tmp() -> None:
    """Remove scratch folders left behind by crashed or timed-out requests."""
    if not config.DOWNLOAD_DIR.exists():
        return
    now = time.time()
    for child in config.DOWNLOAD_DIR.iterdir():
        try:
            if now - child.stat().st_mtime > config.STALE_TMP_SECONDS:
                shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
        except OSError:
            pass


_sem: Optional[asyncio.Semaphore] = None


def _semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(config.MAX_CONCURRENT_DOWNLOADS)
    return _sem


async def download_stream(raw_url: str, fmt: str) -> AsyncIterator[bytes]:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def emit(kind: str, payload: Any) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, (kind, payload))

    config.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    sweep_stale_tmp()
    job = Job(url=raw_url, fmt=fmt, dir=Path(tempfile.mkdtemp(prefix="job-", dir=config.DOWNLOAD_DIR)), emit=emit)
    fut: Optional[asyncio.Future] = None
    sem = _semaphore()
    acquired = False
    try:
        yield _line(job.snapshot())
        while not acquired:
            try:
                await asyncio.wait_for(sem.acquire(), timeout=8)
                acquired = True
            except asyncio.TimeoutError:
                yield _line({"type": "ping"})

        def worker() -> None:
            try:
                emit("done", _download_sync(job))
            except UserFacingError as exc:
                emit("error", exc.message)
            except Exception as exc:  # noqa: BLE001
                log.exception("download failed")
                emit("error", friendly_error(exc).message)

        fut = loop.run_in_executor(None, worker)
        deadline = time.monotonic() + config.DOWNLOAD_TIMEOUT
        while True:
            try:
                kind, payload = await asyncio.wait_for(queue.get(), timeout=8)
            except asyncio.TimeoutError:
                if time.monotonic() > deadline:
                    job.cancel.set()
                    yield _line({"type": "error", "detail": "This video took too long to prepare. Try a lower quality."})
                    return
                yield _line({"type": "ping"})
                continue
            if kind == "progress":
                yield _line(payload)
            elif kind == "error":
                yield _line({"type": "error", "detail": payload})
                return
            elif kind == "done":
                break

        path, filename = payload
        size = path.stat().st_size
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        yield _line({"type": "file", "filename": filename, "size": size, "mime": mime})
        with path.open("rb") as fh:
            while True:
                chunk = await asyncio.to_thread(fh.read, 512 * 1024)
                if not chunk:
                    break
                yield chunk
    finally:
        job.cancel.set()
        if fut is not None and not fut.done():
            try:
                await asyncio.wait_for(asyncio.shield(fut), timeout=10)
            except Exception:  # noqa: BLE001
                pass
        if acquired:
            sem.release()
        shutil.rmtree(job.dir, ignore_errors=True)
