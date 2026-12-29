from app import vocabulary


def test_learns_latin_terms_seen_in_two_entries():
    texts = ["Пробував Figma Make і Cursor", "Знову Figma Make, ще n8n один раз", "cursor і Cursor", None]
    assert vocabulary.learned_terms(texts) == ["Cursor", "Figma Make"]


def test_base_list_goes_first_without_duplicates(monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_VOCABULARY", "MCP, вайб-кодинг, supabase")
    monkeypatch.setattr(vocabulary, "get_entries", lambda limit=500: [{"text": "Supabase"}, {"text": "Supabase"}])
    assert vocabulary.get_vocabulary() == "MCP, вайб-кодинг, supabase"


def test_new_entries_are_picked_up_after_invalidate(monkeypatch):
    monkeypatch.delenv("TRANSCRIBE_VOCABULARY", raising=False)
    rows = [{"text": "Notion"}]
    monkeypatch.setattr(vocabulary, "get_entries", lambda limit=500: rows)
    assert vocabulary.get_vocabulary() == ""
    rows.append({"text": "Notion"})
    vocabulary.invalidate()
    assert vocabulary.get_vocabulary() == "Notion"


def test_database_failure_keeps_the_base_list(monkeypatch):
    def boom(limit=500):
        raise RuntimeError("down")

    monkeypatch.setenv("TRANSCRIBE_VOCABULARY", "MCP")
    monkeypatch.setattr(vocabulary, "get_entries", boom)
    assert vocabulary.get_vocabulary() == "MCP"


def test_prompt_is_cut_to_the_budget(monkeypatch):
    monkeypatch.setenv("TRANSCRIBE_VOCABULARY", ", ".join(f"term{i:03}" for i in range(200)))
    out = vocabulary.get_vocabulary()
    assert len(out) <= 500 and out.startswith("term000, term001")
