"""Client-supplied facts about a recording: when it was dictated and the id that makes a re-send harmless."""
import re
from datetime import datetime, timedelta, timezone

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def parse_recorded_at(value) -> datetime | None:
    """ISO time with a zone → aware UTC; anything else (incl. a time in the future) → None, i.e. "now"."""
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    dt = dt.astimezone(timezone.utc)
    return dt if dt <= datetime.now(timezone.utc) + timedelta(minutes=10) else None


def clean_client_id(value) -> str | None:
    return value if isinstance(value, str) and _CLIENT_ID_RE.match(value) else None
