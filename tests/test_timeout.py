import json
import time

import pytest
from fastapi.testclient import TestClient

from app import downloader
from app.main import app


@pytest.mark.parametrize("reports_progress", [True, False])
def test_download_stops_at_the_timeout(monkeypatch, reports_progress):
    def slow_download(job):
        for _ in range(60):
            if job.cancel.is_set():
                break
            if reports_progress:
                job.push(force=True)
            time.sleep(0.1)
        raise downloader.UserFacingError("Download cancelled.", 499)

    monkeypatch.setattr(downloader.config, "DOWNLOAD_TIMEOUT", 1)
    monkeypatch.setattr(downloader, "_download_sync", slow_download)
    started = time.monotonic()
    with TestClient(app) as client:
        response = client.post("/api/download", json={"url": "https://www.tiktok.com/@u/video/1", "format": "best"},
                               headers={"x-forwarded-for": f"10.0.0.{int(reports_progress)}"})
    last = json.loads(response.content.splitlines()[-1])
    assert last["type"] == "error" and "too long" in last["detail"]
    assert time.monotonic() - started < 4
