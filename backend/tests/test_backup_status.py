import time

import pytest
from fastapi.testclient import TestClient

from app.backup_status import backup_state
from app.main import app


@pytest.mark.parametrize("content, state", [
    ("OK {now}", "ok"), ("OK {old}", "stale"), ("FAIL {now}", "failed"), ("", "unknown"), ("OK soon", "unknown"),
])
def test_backup_state_from_the_status_file(tmp_path, monkeypatch, content, state):
    f = tmp_path / "last-status"
    f.write_text(content.format(now=int(time.time()), old=int(time.time()) - 27 * 3600))
    monkeypatch.setenv("BACKUP_STATUS_FILE", str(f))
    assert backup_state() == state
    assert TestClient(app).get("/health").json()["backup"] == state


def test_no_status_file_is_unknown(monkeypatch, tmp_path):
    monkeypatch.setenv("BACKUP_STATUS_FILE", str(tmp_path / "nope"))
    assert backup_state() == "unknown"
