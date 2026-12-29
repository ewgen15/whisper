import httpx
import pytest

from app import transcription


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_BACKEND", "service")
    monkeypatch.setenv("TRANSCRIBATOR_URL", "http://svc:8600/")
    monkeypatch.setenv("TRANSCRIBATOR_KEY", "k")
    monkeypatch.setattr(transcription, "_transcribe_local", lambda a, s, lang, prompt="": "local")
    monkeypatch.setattr(transcription, "get_vocabulary", lambda: "Supabase, MCP")


def _reply(monkeypatch, status=200, body=None, error=None):
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        if error:
            raise error
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(transcription.httpx, "post", post)
    return calls


@pytest.mark.parametrize("language, sent", [("uk", "uk"), (None, "auto")])
def test_service_gets_the_audio_and_language(env, monkeypatch, language, sent):
    calls = _reply(monkeypatch, body={"text": " hi "})
    assert transcription.transcribe(b"audio", ".webm", language) == "hi"
    url, kw = calls[0]
    assert url == "http://svc:8600/v1/audio/transcriptions"
    assert kw["headers"] == {"Authorization": "Bearer k"}
    assert kw["data"]["language"] == sent
    assert kw["data"]["prompt"] == "Supabase, MCP"
    assert kw["files"]["file"] == ("recording.webm", b"audio")


@pytest.mark.parametrize("kwargs", [
    {"status": 413, "body": {"error": {}}},
    {"status": 429, "body": {"error": {}}},
    {"body": {"unexpected": 1}},
    {"error": httpx.ConnectError("down")},
    {"error": httpx.ReadTimeout("slow")},
])
def test_any_service_failure_falls_back_to_the_local_model(env, monkeypatch, kwargs):
    _reply(monkeypatch, **kwargs)
    assert transcription.transcribe(b"audio") == "local"


@pytest.mark.parametrize("name, value", [("TRANSCRIBE_BACKEND", "local"), ("TRANSCRIBATOR_KEY", "")])
def test_local_by_switch_or_missing_key(env, monkeypatch, name, value):
    calls = _reply(monkeypatch, body={"text": "remote"})
    monkeypatch.setenv(name, value)
    assert transcription.transcribe(b"audio") == "local"
    assert calls == []


def test_the_service_is_the_default(env, monkeypatch):
    monkeypatch.delenv("TRANSCRIBE_BACKEND")
    _reply(monkeypatch, body={"text": "remote"})
    assert transcription.transcribe(b"audio") == "remote"
