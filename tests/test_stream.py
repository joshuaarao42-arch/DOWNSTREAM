"""End-to-end test of the streaming download using local media (no internet needed)."""
import functools
import http.server
import json
import os
import subprocess
import threading

import pytest
from fastapi.testclient import TestClient

from app import downloader
from app.main import app


@pytest.fixture(scope="module")
def media_server(tmp_path_factory):
    ffmpeg = downloader.ffmpeg_path()
    if not ffmpeg:
        pytest.skip("ffmpeg unavailable")
    d = tmp_path_factory.mktemp("media")
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25",
                    "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(d / "v.mp4")], check=True)
    subprocess.run([ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440",
                    "-t", "3", "-c:a", "aac", str(d / "a.m4a")], check=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def parse(body: bytes):
    msgs, rest = [], body
    while rest:
        nl = rest.index(b"\n")
        msg = json.loads(rest[:nl])
        rest = rest[nl + 1:]
        msgs.append(msg)
        if msg["type"] in ("file", "error"):
            return msgs, rest
    return msgs, b""


@pytest.mark.parametrize("fmt,ext", [("720p", ".mp4"), ("best", ".mp4"), ("mp3", ".mp3"), ("m4a", ".m4a")])
def test_stream_download(media_server, monkeypatch, fmt, ext):
    info = {"id": "t1", "title": "Test: clip / ünï?", "extractor": "facebook", "extractor_key": "Facebook",
            "webpage_url": "https://www.facebook.com/watch/?v=1", "original_url": "https://www.facebook.com/watch/?v=1",
            "duration": 3, "width": 1280, "height": 720,
            "formats": [
                {"format_id": "136", "url": f"{media_server}/v.mp4", "ext": "mp4", "vcodec": "avc1", "acodec": "none",
                 "width": 1280, "height": 720, "protocol": "http"},
                {"format_id": "140", "url": f"{media_server}/a.m4a", "ext": "m4a", "vcodec": "none",
                 "acodec": "mp4a.40.2", "protocol": "http"}]}
    monkeypatch.setattr(downloader, "prepare_url", lambda u: (u, "facebook", "ua"))
    monkeypatch.setattr(downloader, "_resolve_raw", lambda ydl, url: dict(info))
    with TestClient(app) as c:
        r = c.post("/api/download", json={"url": "https://www.facebook.com/watch/?v=1", "format": fmt})
        assert r.status_code == 200
        msgs, data = parse(r.content)
        head = msgs[-1]
        assert head["type"] == "file", msgs
        assert head["filename"] == f"Test clip ünï{ext}"
        assert head["size"] == len(data) > 10_000
        assert any(m["type"] == "progress" for m in msgs)
    assert not any(downloader.config.DOWNLOAD_DIR.glob("job-*"))


def test_stream_error(monkeypatch):
    def boom(u):
        raise downloader.UserFacingError("This video is private.", 403)
    monkeypatch.setattr(downloader, "prepare_url", boom)
    with TestClient(app) as c:
        r = c.post("/api/download", json={"url": "https://www.instagram.com/reel/abc/", "format": "720p"})
        msgs, _ = parse(r.content)
        assert msgs[-1] == {"type": "error", "detail": "This video is private."}


class CookieGateHandler(http.server.SimpleHTTPRequestHandler):
    """Serves files only when the session cookie is sent, like TikTok's CDN."""
    def do_GET(self):
        if "tt_chain_token=abc123" not in (self.headers.get("Cookie") or ""):
            self.send_error(403, "Forbidden")
            return
        super().do_GET()

    def log_message(self, *args):
        pass


def test_session_cookies_reach_download(media_server, monkeypatch, tmp_path):
    import http.cookiejar
    import shutil as sh
    src = media_server.replace("http://", "")
    # reuse the media files on a cookie-protected server
    d = tmp_path / "gate"
    d.mkdir()
    for name in ("v.mp4", "a.m4a"):
        import urllib.request
        urllib.request.urlretrieve(f"http://{src}/{name}", d / name)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(CookieGateHandler, directory=str(d)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    info = {"id": "tt1", "title": "TikTok clip", "extractor": "tiktok", "extractor_key": "TikTok",
            "webpage_url": "https://www.tiktok.com/@u/video/1", "original_url": "https://www.tiktok.com/@u/video/1",
            "duration": 3, "width": 720, "height": 1280,
            "formats": [{"format_id": "h264", "url": f"{base}/v.mp4", "ext": "mp4", "vcodec": "avc1",
                         "acodec": "none", "width": 720, "height": 1280, "protocol": "http"},
                        {"format_id": "aac", "url": f"{base}/a.m4a", "ext": "m4a", "vcodec": "none",
                         "acodec": "mp4a.40.2", "protocol": "http"}]}

    def resolve_with_cookie(ydl, url):
        ydl.cookiejar.set_cookie(http.cookiejar.Cookie(
            0, "tt_chain_token", "abc123", None, False, "127.0.0.1", False, False, "/", True,
            False, None, False, None, None, {}))
        return dict(info)

    monkeypatch.setattr(downloader, "prepare_url", lambda u: (u, "tiktok", "ua"))
    monkeypatch.setattr(downloader, "_resolve_raw", resolve_with_cookie)
    try:
        with TestClient(app) as c:
            r = c.post("/api/download", json={"url": "https://www.tiktok.com/@u/video/1", "format": "best"})
            msgs, data = parse(r.content)
            assert msgs[-1]["type"] == "file", msgs[-1]
            assert len(data) == msgs[-1]["size"] > 10_000
    finally:
        srv.shutdown()
