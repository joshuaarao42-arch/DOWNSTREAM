"""DOWNSTREAM API: FastAPI entry point (Vercel detects `app` in app/main.py)."""
from __future__ import annotations

import asyncio
import logging
import shutil
from contextlib import asynccontextmanager

import yt_dlp
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from . import config
from .downloader import UserFacingError, deno_path, download_stream, ffmpeg_path, inspect
from .models import DownloadRequest, InspectRequest, InspectResponse
from .security import UnsafeURL, client_ip, limiter, validate_url

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("downstream")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    log.info("DOWNSTREAM ready · yt-dlp %s · ffmpeg=%s · deno=%s",
             yt_dlp.version.__version__, ffmpeg_path(), deno_path())
    yield
    shutil.rmtree(config.DOWNLOAD_DIR, ignore_errors=True)


app = FastAPI(title="DOWNSTREAM API", version="2.0.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


@app.exception_handler(UserFacingError)
async def _user_error(_req: Request, exc: UserFacingError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.message})


@app.exception_handler(UnsafeURL)
async def _unsafe(_req: Request, exc: UnsafeURL):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/api/health")
async def health():
    # The page pings this on load, so a cold instance fetches Deno before the user hits Fetch.
    deno = await asyncio.to_thread(deno_path, True)
    return {"status": "ok", "yt_dlp": yt_dlp.version.__version__,
            "ffmpeg": bool(ffmpeg_path()), "deno": bool(deno),
            "cookies": bool(config.YTDLP_COOKIES or config.YTDLP_COOKIES_B64),
            "max_filesize_mb": config.MAX_FILESIZE_MB}


@app.post("/api/inspect", response_model=InspectResponse)
async def api_inspect(body: InspectRequest, request: Request):
    limiter.check(f"inspect:{client_ip(request)}", config.RATE_INSPECT, config.RATE_WINDOW_SECONDS)
    return await inspect(body.url)


@app.post("/api/download")
async def api_download(body: DownloadRequest, request: Request):
    """Fetches, merges and streams the file back in this one request (see downloader.py for the format)."""
    limiter.check(f"download:{client_ip(request)}", config.RATE_DOWNLOAD, config.RATE_WINDOW_SECONDS)
    validate_url(body.url)
    return StreamingResponse(
        download_stream(body.url, body.format),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


# Local development: serve the frontend. On Vercel, ./public is served by the CDN.
if config.SERVE_STATIC and config.PUBLIC_DIR.is_dir():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=config.PUBLIC_DIR, html=True), name="public")
