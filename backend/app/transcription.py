import logging
import os
import tempfile
import threading

import httpx
from faster_whisper import WhisperModel

from .vocabulary import get_vocabulary

log = logging.getLogger(__name__)

_model: WhisperModel | None = None
_model_lock = threading.Lock()

# A segment of up to 3 minutes takes about 2 minutes on the service; connecting must fail fast.
_SERVICE_TIMEOUT = httpx.Timeout(180.0, connect=5.0)


def get_model() -> WhisperModel:
    global _model
    with _model_lock:
        if _model is None:
            # int8 quantization — optimal for CPU inference
            _model = WhisperModel("small", device="cpu", compute_type="int8")
    return _model


def transcribe(audio_bytes: bytes, suffix: str = ".webm", language: str | None = None) -> str:
    """Audio goes to Transcribator unless TRANSCRIBE_BACKEND=local; any failure there falls back to the local model."""
    prompt = get_vocabulary()
    if os.getenv("TRANSCRIBE_BACKEND", "service").strip().lower() == "service":
        url = os.getenv("TRANSCRIBATOR_URL", "").rstrip("/")
        key = os.getenv("TRANSCRIBATOR_KEY", "")
        if url and key:
            try:
                return _transcribe_service(url, key, audio_bytes, suffix, language, prompt)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                status = getattr(getattr(e, "response", None), "status_code", "")
                log.warning("Transcribator failed (%s %s), using the local model", type(e).__name__, status)
        else:
            log.warning("TRANSCRIBATOR_URL or TRANSCRIBATOR_KEY is missing, using the local model")
    return _transcribe_local(audio_bytes, suffix, language, prompt)


def _transcribe_service(url: str, key: str, audio_bytes: bytes, suffix: str,
                        language: str | None, prompt: str) -> str:
    data = {"response_format": "json"}
    if prompt:
        data["prompt"] = prompt
    if language:
        data["language"] = language
    else:
        # the service defaults to Ukrainian, so auto-detection has to be asked for
        data["language"] = "auto"
    r = httpx.post(
        f"{url}/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {key}"},
        files={"file": (f"recording{suffix}", audio_bytes)},
        data=data,
        timeout=_SERVICE_TIMEOUT,
    )
    r.raise_for_status()
    text = r.json()["text"]
    if not isinstance(text, str):
        raise TypeError("text is not a string")
    return text.strip()


def _transcribe_local(audio_bytes: bytes, suffix: str, language: str | None, prompt: str = "") -> str:
    model = get_model()

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_bytes)
        tmp_path = f.name

    try:
        # with a prompt, silence can be "recognised" as the prompt itself: skip silent parts
        segments, _ = model.transcribe(tmp_path, beam_size=5, language=language,
                                       initial_prompt=prompt or None, vad_filter=bool(prompt))
        return " ".join(seg.text.strip() for seg in segments)
    finally:
        os.unlink(tmp_path)
