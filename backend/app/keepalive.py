"""Keeps the Supabase project awake, and wakes it when the free plan has paused it.

A paused project does not come back from queries: it needs a restore call to the Management API
(SUPABASE_ACCESS_TOKEN, permission "Project settings: read and write"). Without the token the
module can only query the database and report whether it answers.
"""
import logging
import os
import threading
import time
from urllib.parse import urlparse

import httpx

from .storage import get_client

log = logging.getLogger(__name__)

_API = "https://api.supabase.com/v1/projects"
_CHECK_TTL = 60.0             # app launches must not turn into a stream of Management API calls
_CHECK_EVERY = 2 * 3600.0
_PING_EVERY = 12 * 3600.0
_RESTORE_RETRY = 15 * 60.0
_WAKING_LIMIT = 30 * 60.0     # a restore takes minutes; after this it is reported as down
_WAKING = {"COMING_UP", "RESTORING", "RESTARTING", "UPGRADING", "RESIZING", "PAUSING", "GOING_DOWN"}

_lock = threading.Lock()
_state = "unknown"            # ok | waking | down | unknown
_checked = _pinged = 0.0
_restored_at: float | None = None
_waking_since: float | None = None


def current_state() -> str:
    """The last known state, without any network call (used by /health)."""
    return _state


def _project_url() -> tuple[str, dict] | None:
    token = os.getenv("SUPABASE_ACCESS_TOKEN", "").strip()
    host = urlparse(os.getenv("SUPABASE_URL", "")).hostname or ""
    if not token or not host.endswith(".supabase.co"):
        return None
    return f"{_API}/{host.split('.')[0]}", {"Authorization": f"Bearer {token}"}


def _project_status() -> str | None:
    target = _project_url()
    if not target:
        return None
    try:
        r = httpx.get(target[0], headers=target[1], timeout=10)
        r.raise_for_status()
        return r.json()["status"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("Keepalive: cannot read the project status (%s)", type(e).__name__)
        return None


def _restore() -> bool:
    """True when a restore is under way (asked now or recently)."""
    global _restored_at
    if os.getenv("KEEPALIVE_RESTORE", "true").strip().lower() == "false":
        return False
    if _restored_at is not None and time.monotonic() - _restored_at < _RESTORE_RETRY:
        return True
    url, headers = _project_url()
    try:
        httpx.post(f"{url}/restore", headers=headers, timeout=20).raise_for_status()
    except httpx.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", "")
        log.error("Keepalive: restore failed (%s %s)", type(e).__name__, status)
        return False
    log.warning("Keepalive: the project was paused, restore requested")
    _restored_at = time.monotonic()
    return True


def ping() -> bool:
    """Real reads: they are what the free plan counts as activity."""
    try:
        for table in ("entries", "documents"):
            get_client().table(table).select("id").limit(1).execute()
        return True
    except Exception as e:  # any client or network error means the database did not answer
        log.warning("Keepalive: the database did not answer (%s)", type(e).__name__)
        return False


def check(force: bool = False) -> str:
    global _state, _checked, _pinged, _waking_since
    with _lock:
        now = time.monotonic()
        if not force and _checked and now - _checked < _CHECK_TTL:
            return _state
        status = _project_status()
        if status is None:
            state = "ok" if ping() else "down"
        elif status == "ACTIVE_HEALTHY":
            state = "ok"
        elif status == "INACTIVE":
            state = "waking" if _restore() else "down"
        else:
            state = "waking" if status in _WAKING else "down"
        if state == "waking":
            _waking_since = now if _waking_since is None else _waking_since
            if now - _waking_since > _WAKING_LIMIT:
                state = "down"
        elif state == "ok":
            _waking_since = None
            if status is None:
                _pinged = now
            elif not _pinged or now - _pinged >= _PING_EVERY:
                _pinged = now if ping() else 0.0
        _state, _checked = state, now
        return state


def _run() -> None:
    while True:
        try:
            state = check(force=True)
        except Exception as e:  # the loop must outlive any surprise
            log.error("Keepalive: check failed (%s)", type(e).__name__)
            state = "unknown"
        time.sleep(60 if state == "waking" else _CHECK_EVERY)


def start() -> None:
    if os.getenv("KEEPALIVE_ENABLED", "true").strip().lower() != "false":
        threading.Thread(target=_run, name="keepalive", daemon=True).start()
