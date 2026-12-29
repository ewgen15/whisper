import os
from supabase import create_client, Client

from .audio import valid_audio_path
from .recorded import clean_client_id, parse_recorded_at
from .scales import PRED_PREFIX, SCALES

_client: Client | None = None


def get_client() -> Client:
    global _client
    if _client is None:
        url = os.environ["SUPABASE_URL"]
        key = os.environ["SUPABASE_KEY"]
        _client = create_client(url, key)
    return _client


def save_entry(data: dict) -> dict:
    row = {
        "title":           data.get("title"),
        "text":            data.get("text"),
        "raw_text":        data.get("rawText"),
        "mood":            data.get("mood", []),
        "emotional_state": data.get("emotional_state"),
        "physical_state":  data.get("physical_state"),
        "context":         data.get("context"),
        "project":         data.get("project"),
        "tags":            data.get("tags", []),
        "entry_type":      data.get("entry_type"),
        "time_of_day":     data.get("time_of_day"),
        "duration":        data.get("duration"),
        "date_label":      data.get("date_label"),
        "month_label":     data.get("month_label"),
        # validated by scales.apply_scales; the pred_* columns keep what the model guessed next to what the user chose
        **{k: data.get(k) for k in SCALES},
        **{PRED_PREFIX + k: data.get(PRED_PREFIX + k) for k in SCALES},
        # client-supplied: only a path our own /audio could have produced is kept
        "audio_path":      data.get("audio_path") if valid_audio_path(data.get("audio_path")) else None,
    }
    # absent → the database default (the moment of saving)
    recorded = parse_recorded_at(data.get("recorded_at"))
    if recorded:
        row["created_at"] = recorded.isoformat()
    client_id = clean_client_id(data.get("client_id"))
    if client_id:
        row["client_id"] = client_id
    result = get_client().table("entries").insert(row).execute()
    return result.data[0] if result.data else row


def get_entries(limit: int = 50) -> list[dict]:
    result = (
        get_client()
        .table("entries")
        .select("*")
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return result.data or []


def get_stats_rows(page: int = 1000, max_rows: int = 20000) -> list[dict]:
    """created_at/mood/emotional_state of every document (the full history incl. n8n), paged past the API limit."""
    rows: list[dict] = []
    while len(rows) < max_rows:
        chunk = (
            get_client()
            .table("documents")
            .select("created_at,mood,emotional_state")
            .order("created_at")
            .range(len(rows), len(rows) + page - 1)
            .execute()
            .data
            or []
        )
        rows.extend(chunk)
        if len(chunk) < page:
            break
    return rows


def get_entry(entry_id: int) -> dict | None:
    result = get_client().table("entries").select("*").eq("id", entry_id).execute()
    return result.data[0] if result.data else None


def get_entry_by_client_id(client_id: str) -> dict | None:
    result = get_client().table("entries").select("*").eq("client_id", client_id).execute()
    return result.data[0] if result.data else None


def update_entry(entry_id: int, changes: dict) -> dict | None:
    result = get_client().table("entries").update(changes).eq("id", entry_id).execute()
    return result.data[0] if result.data else None


def set_entry_links(entry_id: int, links: dict) -> None:
    get_client().table("entries").update(links).eq("id", entry_id).execute()


def delete_entry(entry_id: int) -> None:
    get_client().table("entries").delete().eq("id", entry_id).execute()
