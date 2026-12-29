"""Words recognition should know: a base list from the environment plus terms picked up from saved entries."""
import logging
import os
import re
import threading
import time
from collections import Counter

from .storage import get_entries

log = logging.getLogger(__name__)

# Only Latin-script names are learned: in a Ukrainian diary they are tools, products and projects.
# Cyrillic corrections are mostly grammar, so such terms have to be listed in TRANSCRIBE_VOCABULARY.
_TERM = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[ .\-][A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*){0,2}\b")
_SKIP = {"and", "are", "for", "in", "is", "it", "not", "of", "ok", "on", "or", "the", "to", "with"}
_MIN_ENTRIES = 2      # one occurrence may well be a recognition mistake
_MAX_CHARS = 500      # Whisper reads only about 224 tokens of the prompt
_TTL = 600.0

_lock = threading.Lock()
_cached: tuple[float, list[str]] | None = None


def _base() -> list[str]:
    return [t.strip() for t in os.getenv("TRANSCRIBE_VOCABULARY", "").split(",") if t.strip()]


def learned_terms(texts: list[str]) -> list[str]:
    """Terms found in at least two entries, most frequent first, in their most common spelling."""
    seen: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = {}
    for text in texts:
        found = {m.group(0) for m in _TERM.finditer(text or "")}
        for term in found:
            spellings.setdefault(term.lower(), Counter())[term] += 1
        seen.update({t.lower() for t in found})
    return [
        spellings[key].most_common(1)[0][0]
        for key, n in sorted(seen.items(), key=lambda x: (-x[1], x[0]))
        if n >= _MIN_ENTRIES and len(key) > 1 and key not in _SKIP
    ]


def _learned() -> list[str]:
    global _cached
    with _lock:
        if _cached is None or time.monotonic() - _cached[0] > _TTL:
            try:
                terms = learned_terms([e.get("text") for e in get_entries(limit=500)])
            except Exception as e:  # the vocabulary is a hint: never fail a transcription over it
                log.warning("Vocabulary: cannot read entries (%s)", type(e).__name__)
                terms = []
            _cached = (time.monotonic(), terms)
        return _cached[1]


def invalidate() -> None:
    """Call after an entry is saved or edited so its terms are picked up."""
    global _cached
    with _lock:
        _cached = None


def get_vocabulary() -> str:
    """Comma-separated terms, base list first, cut to the prompt budget."""
    out: list[str] = []
    known: set[str] = set()
    for term in _base() + _learned():
        if term.lower() in known:
            continue
        if len(", ".join(out + [term])) > _MAX_CHARS:
            break
        out.append(term)
        known.add(term.lower())
    return ", ".join(out)
