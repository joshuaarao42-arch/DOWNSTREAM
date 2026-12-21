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
    info = {"id": "t1", "title": "Test: clip / ünï?", "extractor": "youtube", "extractor_key": "Youtube",
            "webpage_url": "https://www.youtube.com/watch?v=t1", "original_url": "https://www.youtube.com/watch?v=t1",
            "duration": 3, "width": 1280, "height": 720,
            "formats": [
                {"format_id": "136", "url": f"{media_server}/v.mp4", "ext": "mp4", "vcodec": "avc1", "acodec": "none",
                 "width": 1280, "height": 720, "protocol": "http"},
                {"format_id": "140", "url": f"{media_server}/a.m4a", "ext": "m4a", "vcodec": "none",
                 "acodec": "mp4a.40.2", "protocol": "http"}]}
    monkeypatch.setattr(downloader, "prepare_url", lambda u: (u, "youtube", "ua"))
    monkeypatch.setattr(downloader, "_resolve_raw", lambda ydl, url: dict(info))
    with TestClient(app) as c:
        r = c.post("/api/download", json={"url": "https://www.youtube.com/watch?v=t1", "format": fmt})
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
        r = c.post("/api/download", json={"url": "https://youtu.be/x", "format": "720p"})
        msgs, _ = parse(r.content)
        assert msgs[-1] == {"type": "error", "detail": "This video is private."}
