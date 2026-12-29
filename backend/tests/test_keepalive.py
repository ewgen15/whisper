import httpx
import pytest
from fastapi.testclient import TestClient

from app import keepalive
from app.main import app


class Api:
    """Stands in for the Management API."""

    def __init__(self, status="ACTIVE_HEALTHY", restore_code=201):
        self.status, self.restore_code, self.restores = status, restore_code, 0

    def get(self, url, **kw):
        assert url == "https://api.supabase.com/v1/projects/abc"
        assert kw["headers"] == {"Authorization": "Bearer t"}
        return httpx.Response(200, json={"status": self.status}, request=httpx.Request("GET", url))

    def post(self, url, **kw):
        assert url.endswith("/abc/restore")
        self.restores += 1
        return httpx.Response(self.restore_code, request=httpx.Request("POST", url))


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    monkeypatch.setenv("SUPABASE_ACCESS_TOKEN", "t")
    pings = []
    monkeypatch.setattr(keepalive, "ping", lambda: pings.append(1) or True)
    clock = [1000.0]
    monkeypatch.setattr(keepalive.time, "monotonic", lambda: clock[0])
    for name, value in (("_state", "unknown"), ("_checked", 0.0), ("_pinged", 0.0),
                        ("_restored_at", None), ("_waking_since", None)):
        monkeypatch.setattr(keepalive, name, value)

    def api(**kw):
        fake = Api(**kw)
        monkeypatch.setattr(keepalive.httpx, "get", fake.get)
        monkeypatch.setattr(keepalive.httpx, "post", fake.post)
        return fake
    return api, clock, pings


def test_a_healthy_project_is_pinged_at_most_twice_a_day(env):
    api, clock, pings = env
    api()
    for _ in range(3):
        assert keepalive.check(force=True) == "ok"
        clock[0] += 3600
    assert len(pings) == 1
    clock[0] += 12 * 3600
    keepalive.check(force=True)
    assert len(pings) == 2


def test_a_paused_project_is_restored_once_and_then_given_up_on(env):
    api, clock, _ = env
    fake = api(status="INACTIVE")
    assert keepalive.check(force=True) == "waking"
    clock[0] += 60
    assert keepalive.check(force=True) == "waking"
    assert fake.restores == 1
    clock[0] += 31 * 60
    assert keepalive.check(force=True) == "down"
    assert fake.restores == 2
    fake.status = "ACTIVE_HEALTHY"
    assert keepalive.check(force=True) == "ok"


@pytest.mark.parametrize("kw, state", [
    ({"status": "INACTIVE", "restore_code": 403}, "down"),
    ({"status": "RESTORING"}, "waking"),
    ({"status": "RESTORE_FAILED"}, "down"),
])
def test_other_statuses(env, kw, state):
    api, _, _ = env
    api(**kw)
    assert keepalive.check(force=True) == state


def test_restore_can_be_switched_off(env, monkeypatch):
    api, _, _ = env
    fake = api(status="INACTIVE")
    monkeypatch.setenv("KEEPALIVE_RESTORE", "false")
    assert keepalive.check(force=True) == "down" and fake.restores == 0


def test_without_a_token_a_query_decides(env, monkeypatch):
    monkeypatch.delenv("SUPABASE_ACCESS_TOKEN")
    assert keepalive.check(force=True) == "ok"
    monkeypatch.setattr(keepalive, "ping", lambda: False)
    assert keepalive.check(force=True) == "down"


def test_app_launches_share_one_check_and_health_shows_it(env, monkeypatch):
    api, _, _ = env
    fake = api(status="INACTIVE")
    monkeypatch.delenv("API_KEY", raising=False)
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok", "db": "unknown"}
    assert client.get("/db-status").json() == {"state": "waking"}
    fake.status = "ACTIVE_HEALTHY"
    assert client.get("/db-status").json() == {"state": "waking"}, "cached for a minute"
    assert client.get("/health").json() == {"status": "ok", "db": "waking"}
