from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import main
from app.integrations import _notion_props, save_vector
from app.recorded import clean_client_id, parse_recorded_at
from app.storage import save_entry

client = TestClient(main.app)

WHEN = "2026-10-20T22:30:00.000Z"  # 01:30 on the 21st in Kyiv
CID = "0f8b1c2e-1111-2222-3333-444455556666"
AUDIO = "2026/10/" + "a" * 32 + ".opus"


def test_recorded_at_accepts_only_zoned_past_times():
    assert parse_recorded_at(WHEN) == datetime(2026, 10, 20, 22, 30, tzinfo=timezone.utc)
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    for bad in (None, 5, "", "yesterday", "2026-10-20T22:30:00", future):
        assert parse_recorded_at(bad) is None
    assert clean_client_id(CID) == CID
    assert clean_client_id("../x") is None


def test_save_entry_stores_the_recording_time_and_client_id(sb):
    save_entry({"title": "t", "recorded_at": WHEN, "client_id": CID})
    row = sb.ops("entries", "insert")[0][2]
    assert row["created_at"] == "2026-10-20T22:30:00+00:00"
    assert row["client_id"] == CID


def test_save_entry_without_them_leaves_the_database_defaults(sb):
    save_entry({"title": "t"})
    row = sb.ops("entries", "insert")[0][2]
    assert "created_at" not in row and "client_id" not in row


def test_documents_and_notion_get_the_recording_time(sb, oai):
    save_vector({"text": "x", "recorded_at": WHEN})
    assert sb.ops("documents", "insert")[0][2]["created_at"] == "2026-10-20T22:30:00"
    assert _notion_props({"recorded_at": WHEN})["Дата запису"] == {"date": {"start": "2026-10-21T01:30:00+03:00"}}
    assert "Дата запису" not in _notion_props({"title": "edit"}, clear=True)


def _existing(monkeypatch, row):
    inserted, updates = [], []
    monkeypatch.setattr(main, "get_entry_by_client_id", lambda cid: row)
    monkeypatch.setattr(main, "save_entry", lambda e: inserted.append(e) or {"id": 1})
    monkeypatch.setattr(main, "sync_entry", lambda e: ({}, {}))
    monkeypatch.setattr(main, "update_entry", lambda i, ch: updates.append((i, ch)) or {**row, **ch})
    return inserted, updates


def test_a_resent_entry_is_not_inserted_again(monkeypatch):
    inserted, updates = _existing(monkeypatch, {"id": 7, "audio_path": None})
    r = client.post("/save", json={"entry": {"title": "t", "client_id": CID}})
    assert r.json()["id"] == 7 and not inserted and not updates


def test_a_resend_attaches_late_audio(monkeypatch):
    inserted, updates = _existing(monkeypatch, {"id": 7, "audio_path": None})
    r = client.post("/save", json={"entry": {"client_id": CID, "audio_path": AUDIO, "attach_only": True}})
    assert r.json()["audio_path"] == AUDIO
    assert updates == [(7, {"audio_path": AUDIO})] and not inserted


def test_attach_only_does_not_resurrect_a_deleted_entry(monkeypatch):
    inserted, _ = _existing(monkeypatch, None)
    r = client.post("/save", json={"entry": {"client_id": CID, "audio_path": AUDIO, "attach_only": True}})
    assert r.status_code == 404 and not inserted


def test_losing_the_insert_race_returns_the_stored_entry(monkeypatch):
    seen = []
    monkeypatch.setattr(main, "get_entry_by_client_id", lambda cid: seen.append(cid) or (None if len(seen) == 1 else {"id": 3}))

    def clash(entry):
        raise RuntimeError("duplicate key")

    monkeypatch.setattr(main, "save_entry", clash)
    r = client.post("/save", json={"entry": {"title": "t", "client_id": CID}})
    assert r.json() == {"id": 3}
