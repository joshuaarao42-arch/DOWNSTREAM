import pytest
from fastapi.testclient import TestClient

from app.downloader import build_format_options, format_selector, friendly_error, sanitize_filename
from app.main import app
from app.security import UnsafeURL, validate_url


@pytest.mark.parametrize("url,platform", [
    ("tiktok.com/@user/video/123", "tiktok"),
    ("https://m.facebook.com/reel/123", "facebook"),
    ("https://www.tiktok.com/@user/video/123", "tiktok"),
    ("https://vm.tiktok.com/ZMabc/", "tiktok"),
    ("https://www.facebook.com/watch/?v=1", "facebook"),
    ("https://fb.watch/abc/", "facebook"),
    ("https://www.instagram.com/reel/Cabc/", "instagram"),
])
def test_allowed(url, platform):
    assert validate_url(url)[1] == platform


@pytest.mark.parametrize("url", [
    "", "ftp://tiktok.com/x", "https://evil.com/tiktok.com", "https://tiktok.com.evil.com/x",
    "https://nottiktok.com/x", "http://127.0.0.1/x", "http://169.254.169.254/latest",
    "https://user:pw@tiktok.com/x", "https://tiktok.com:8080/x", "https://localhost/x",
    "https://www.tiktok.com/@u/video/1 x", "file:///etc/passwd", "https://" + "a" * 3000 + ".com",
    # YouTube is no longer supported
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ", "youtube.com/shorts/abc",
])
def test_blocked(url):
    with pytest.raises(UnsafeURL):
        validate_url(url)


def test_sanitize():
    assert sanitize_filename('a/b:c*?"<>|  d. ') == "abc d"
    assert sanitize_filename("") == "downstream-video"


def test_friendly_errors():
    assert "private" in friendly_error(Exception("This video is private")).message
    assert friendly_error(Exception("not available in your country")).status == 451


def test_format_selector_vertical():
    assert "width<=720" in format_selector("720p", True)["format"]
    assert "height<=1080" in format_selector("1080p", False)["format"]
    assert format_selector("mp3", False)["postprocessors"][0]["preferredcodec"] == "mp3"


def test_format_options():
    info = {"formats": [
        {"vcodec": "avc1", "acodec": "none", "width": 1280, "height": 720, "filesize": 100},
        {"vcodec": "none", "acodec": "mp4a", "filesize": 10},
    ]}
    opts, max_side = build_format_options(info)
    by = {o["id"]: o for o in opts}
    assert max_side == 720 and not by["1080p"]["available"] and by["720p"]["available"]
    assert by["720p"]["est_size"] == 110


def test_endpoints():
    with TestClient(app) as c:
        assert c.get("/api/health").json()["status"] == "ok"
        r = c.post("/api/inspect", json={"url": "https://evil.example/video"})
        assert r.status_code == 400 and "supported" in r.json()["detail"]
        assert c.post("/api/download", json={"url": "https://vm.tiktok.com/x", "format": "4k"}).status_code == 422
        r = c.post("/api/download", json={"url": "https://evil.example/x", "format": "mp3"})
        assert r.status_code == 400
        assert c.get("/").status_code == 200
