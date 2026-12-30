import pytest
from fastapi.testclient import TestClient

from app import security
from app.main import app


@pytest.fixture(autouse=True)
def fresh_limiter():
    security.limiter._hits.clear()
    yield
    security.limiter._hits.clear()


def statuses(client, headers):
    return [client.post("/api/inspect", json={"url": "https://evil.example/x"}, headers=h).status_code for h in headers]


def test_made_up_forwarded_addresses_do_not_bypass_the_limit(monkeypatch):
    monkeypatch.setattr(security.config, "RATE_INSPECT", 3)
    with TestClient(app) as client:
        got = statuses(client, [{"x-forwarded-for": f"1.2.3.{i}, 203.0.113.9"} for i in range(5)])
    assert got == [400, 400, 400, 429, 429]


def test_different_visitors_are_limited_separately(monkeypatch):
    monkeypatch.setattr(security.config, "RATE_INSPECT", 1)
    with TestClient(app) as client:
        assert statuses(client, [{"x-forwarded-for": f"203.0.113.{i}"} for i in range(3)]) == [400] * 3


def test_header_is_ignored_without_a_proxy(monkeypatch):
    monkeypatch.setattr(security.config, "RATE_INSPECT", 1)
    monkeypatch.setattr(security.config, "TRUST_PROXY", False)
    with TestClient(app) as client:
        assert statuses(client, [{"x-forwarded-for": f"203.0.113.{i}"} for i in range(2)]) == [400, 429]
