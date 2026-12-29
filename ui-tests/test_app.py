import json
import re

from conftest import ENRICHED, ENTRIES
from playwright.sync_api import expect

CARDS = "#listEntries .entry-card"


def test_list_shows_entries_from_backend(open_app):
    page = open_app()
    expect(page.locator(CARDS)).to_have_count(3)
    expect(page.locator("#listEntries").get_by_text("Ранкова прогулянка")).to_be_visible()
    expect(page.locator("#backendBanner")).to_be_hidden()


def test_opening_an_entry_from_the_list_hides_the_list_underneath(open_app):
    page = open_app()
    page.evaluate("showScreen('list')")
    page.evaluate("openDetail(1)")
    expect(page.locator("#detail")).to_have_class(re.compile("active"))
    expect(page.locator("#list")).not_to_have_class(re.compile("active"))  # used to stay on screen behind the detail
    page.evaluate("goBack()")
    expect(page.locator("#list")).to_have_class(re.compile("active"))
    expect(page.locator("#detail")).not_to_have_class(re.compile("active"))
    page.evaluate("goBack()")
    expect(page.locator("#home")).to_have_class(re.compile("active"))
    expect(page.locator("#list")).not_to_have_class(re.compile("active"))


def open_detail(page, entry_id):
    page.evaluate(f"openDetail({entry_id})")
    expect(page.locator("#detail")).to_have_class(re.compile("active"))


def test_detail_is_the_review_card_read_only(open_app):
    page = open_app()
    open_detail(page, 3)
    card = page.locator("#detail .rv-paper")
    expect(card).to_be_visible()
    expect(card.locator(".rv-title")).to_have_text("Розмова з адвокатом")
    labels = card.locator(".rv-lbl").all_text_contents()
    assert labels == ["Настрій", "Оцінка стану", "Теги"]  # the review screen's order
    expect(card.locator(".rv-kv").first).to_contain_text("Тип запису")
    assert page.locator("#detail textarea, #detail input").count() == 0
    expect(page.locator("#detHdrS")).not_to_be_empty()


def test_detail_shows_the_scales_and_what_the_model_had_guessed(open_app):
    page = open_app()
    open_detail(page, 3)
    rows = page.locator("#detail .sc-row")
    expect(rows).to_have_count(3)
    expect(rows.nth(0)).to_contain_text("Приємність")
    expect(rows.nth(0)).to_contain_text("Приємно")
    expect(rows.nth(0)).to_contain_text("модель: Нейтрально")  # valence was corrected from 0 to +1
    expect(rows.nth(2).locator("small")).to_have_count(0)      # control was left as guessed
    expect(page.locator("#detail .rv-derived")).to_contain_text("Гарний")
    expect(page.locator("#detail .rv-derived")).to_contain_text("модель вгадала «Нейтральний»")


def test_detail_of_an_entry_without_scales_falls_back_to_the_state_chip(open_app):
    page = open_app()
    open_detail(page, 1)
    expect(page.locator("#detail .sc-row")).to_have_count(0)
    expect(page.locator("#detail")).to_contain_text("Шкали для цього запису не задавались")


def test_player_only_appears_for_entries_with_saved_audio(open_app):
    page = open_app()
    open_detail(page, 1)
    expect(page.locator("#detPlay")).to_have_count(0)
    page.evaluate("goBack()")
    open_detail(page, 3)
    expect(page.locator("#detPlay")).to_have_count(1)
    expect(page.locator("#detail .rv-audio .rv-dur")).to_have_text("0:03")


def test_play_downloads_the_saved_audio_with_the_api_key_and_plays_it(open_app):
    page = open_app()
    open_detail(page, 3)
    page.locator("#detPlay").dispatch_event("click")
    expect(page.locator("#detPlay")).to_have_class(re.compile("on"))
    assert len(page.audio_requests) == 1
    assert page.audio_requests[0]["x-api-key"] == "test-key"
    expect(page.locator("#detMsg")).to_be_hidden()
    page.locator("#detPlay").dispatch_event("click")  # second tap stops
    expect(page.locator("#detPlay")).not_to_have_class(re.compile("on"))


def test_leaving_the_detail_stops_the_audio(open_app):
    page = open_app()
    open_detail(page, 3)
    page.locator("#detPlay").dispatch_event("click")
    expect(page.locator("#detPlay")).to_have_class(re.compile("on"))
    page.evaluate("goBack()")
    assert page.evaluate("detAudio") is None


def test_missing_audio_on_the_server_is_explained(open_app):
    page = open_app(audio_status=404)
    open_detail(page, 3)
    page.locator("#detPlay").dispatch_event("click")
    expect(page.locator("#detMsg")).to_contain_text("не знайдено")
    expect(page.locator("#detPlay")).not_to_have_class(re.compile("on|busy"))


def test_a_device_that_cannot_play_opus_is_told_so_without_downloading(open_app):
    page = open_app(init_script="HTMLMediaElement.prototype.canPlayType = () => '';")
    open_detail(page, 3)
    page.locator("#detPlay").dispatch_event("click")
    expect(page.locator("#detMsg")).to_contain_text("Opus")
    assert page.audio_requests == []


def test_edit_sheet_has_the_same_scales_and_saves_the_changed_ones(open_app):
    page = open_app()
    open_detail(page, 3)
    page.evaluate("openEdit()")
    expect(page.locator('#edScales button[aria-pressed="true"]')).to_have_count(3)
    page.locator('#edScales button[data-k="valence"][data-v="-1"]').click()
    page.locator('#edScales button[data-k="control"][data-v="-2"]').click()
    expect(page.locator("#edDerived")).to_contain_text("Пригнічений")
    page.locator("#editSaveBtn").click()
    expect(page.locator("#editSheet")).not_to_have_class(re.compile("up"))
    sent = page.patches[0]
    assert (sent["valence"], sent["energy"], sent["control"]) == (-1, 0, -2)
    expect(page.locator("#detail .rv-derived")).to_contain_text("Пригнічений")  # the label the server returned
    expect(page.locator("#detail .sc-row").nth(0)).to_contain_text("Неприємно")


def test_edit_sheet_leaves_the_scales_alone_when_nothing_changed(open_app):
    page = open_app()
    open_detail(page, 3)
    page.evaluate("openEdit()")
    page.locator("#editSaveBtn").click()
    expect(page.locator("#editSheet")).not_to_have_class(re.compile("up"))
    assert not {"valence", "energy", "control"} & page.patches[0].keys()


def test_banner_when_backend_is_down(open_app):
    page = open_app(entries=None)
    expect(page.locator("#backendBanner")).to_be_visible()


def test_no_horizontal_scroll_on_phone(open_app):
    page = open_app()
    expect(page.locator(CARDS).first).to_be_attached()
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0


SEED_DRAFT = """() => new Promise((resolve, reject) => {
  const req = indexedDB.open('whisper-draft', 1);
  req.onupgradeneeded = () => {
    req.result.createObjectStore('chunks', { autoIncrement: true });
    req.result.createObjectStore('meta');
  };
  req.onsuccess = () => {
    const tx = req.result.transaction(['chunks', 'meta'], 'readwrite');
    tx.objectStore('chunks').add({ seg: 0, buf: new Uint8Array(2048).buffer });
    tx.objectStore('meta').put({ mime: 'audio/webm', elapsed: 112 }, 'cur');
    tx.oncomplete = () => resolve(true);
    tx.onerror = () => reject(tx.error);
  };
})"""


def test_leftover_audio_is_recovered_and_processed(open_app):
    page = open_app()
    page.evaluate(SEED_DRAFT)
    page.reload()
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    expect(page.locator("#rvDur")).to_have_text("1:52")
    expect(page.locator("#rvSave")).to_have_text("Зберегти")


def test_retry_after_failed_upload_keeps_audio(open_app):
    calls = []

    def flaky(route):
        calls.append(1)
        cors = {"access-control-allow-origin": "*"}
        if len(calls) == 1:
            return route.fulfill(status=503, body="down", headers=cors)
        return route.fulfill(json={"text": "Привіт"}, headers=cors)

    page = open_app(transcribe=flaky)
    page.evaluate(SEED_DRAFT)
    page.reload()
    expect(page.locator("#rvSave")).to_have_text("Повторити")
    expect(page.locator("#rvErrMsg")).to_contain_text("збережено на пристрої")
    page.locator("#rvSave").click()
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    expect(page.locator("#rvSave")).to_have_text("Зберегти")


def test_discard_removes_draft(open_app):
    page = open_app()
    page.evaluate(SEED_DRAFT)
    page.reload()
    expect(page.locator("#rvSave")).to_have_text("Зберегти")
    page.locator("#rvClose").click()
    page.locator("#dcOk").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    page.reload()
    page.wait_for_timeout(500)
    assert not page.locator("#review.active").count()


FAKE_MIC = """
Object.defineProperty(navigator, 'mediaDevices', {
  configurable: true,
  value: { getUserMedia: async () => {
    window.__mics = (window.__mics || 0) + 1;
    return { getTracks: () => [{ stop() {}, readyState: 'live', get muted() { return !!window.__muted; } }] };
  } },
});
window.MediaRecorder = class {
  constructor() { this.state = 'inactive'; this.mimeType = 'audio/webm'; }
  start() {
    this.state = 'recording';
    this._t = setInterval(() => this.ondataavailable({ data: new Blob([new Uint8Array(64)]) }), 50);
  }
  stop() {
    clearInterval(this._t);
    this.state = 'inactive';
    this.ondataavailable({ data: new Blob([new Uint8Array(64)]) });
    setTimeout(() => this.onstop(), 0);
  }
};
"""


def test_pause_sends_segment_immediately_and_stop_sends_the_rest(open_app):
    calls = []

    def count(route):
        calls.append(1)
        route.fulfill(json={"text": f"частина {len(calls)}"}, headers={"access-control-allow-origin": "*"})

    page = open_app(transcribe=count, init_script=FAKE_MIC)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    page.wait_for_timeout(300)

    page.locator("#pauseBtn").dispatch_event("click")
    expect(page.locator("#recState")).to_have_text("Пауза")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("paused"))
    page.wait_for_timeout(500)
    assert len(calls) == 1, "first segment is transcribed on pause"

    page.locator("#pauseBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).not_to_have_class(re.compile("paused"))
    page.wait_for_timeout(300)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    assert len(calls) == 2, "only the last segment is sent on stop"


def test_stop_while_paused_does_not_add_a_segment(open_app):
    calls = []

    def count(route):
        calls.append(1)
        route.fulfill(json={"text": "текст"}, headers={"access-control-allow-origin": "*"})

    page = open_app(transcribe=count, init_script=FAKE_MIC)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    page.wait_for_timeout(300)
    page.locator("#pauseBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("paused"))
    page.wait_for_timeout(300)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    assert len(calls) == 1


def test_muted_mic_is_shown_and_recovered(open_app):
    page = open_app(init_script=FAKE_MIC)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    expect(page.locator("#recState")).to_have_text("Запис")

    page.evaluate("window.__muted = true")
    expect(page.locator("#recState")).to_have_text("Мікрофон не чує", timeout=5000)

    page.evaluate("window.__muted = false")
    expect(page.locator("#recState")).to_have_text("Запис", timeout=5000)
    assert page.evaluate("window.__mics") >= 2, "mic is reopened after it went silent"


def test_resume_reopens_the_mic(open_app):
    page = open_app(init_script=FAKE_MIC)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    page.locator("#pauseBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("paused"))
    page.locator("#pauseBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).not_to_have_class(re.compile("paused"))
    assert page.evaluate("window.__mics") == 2


def review_ready(open_app):
    page = open_app()
    page.evaluate(SEED_DRAFT)
    page.reload()
    expect(page.locator("#rvSave")).to_be_enabled()
    return page


def test_review_is_a_full_screen_not_a_sheet(open_app):
    page = review_ready(open_app)
    expect(page.locator("#review")).to_have_class(re.compile("active"))
    expect(page.locator("#btnAnchor")).not_to_have_class(re.compile("visible"))
    box = page.locator("#review").bounding_box()
    vp = page.viewport_size
    assert box["width"] >= vp["width"] - 1 and box["height"] >= vp["height"] - 1
    expect(page.locator("#rvText")).to_have_value("Привіт, світе.")
    expect(page.locator("#rvMood")).to_contain_text("Спокійний")
    expect(page.locator("#rvTags")).to_contain_text("тест")
    # nothing overflows sideways and the action bar stays inside the screen
    assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0
    bar = page.locator(".rv-bar").bounding_box()
    assert bar["y"] + bar["height"] <= vp["height"]


def test_save_sends_edited_title_text_and_chips(open_app):
    page = review_ready(open_app)
    page.locator("#rvTitle").fill("Моя назва")
    page.locator("#rvText").fill("Виправлений текст.")
    page.locator("#rvTags .rv-del").click()
    page.locator("#rvTags .rv-add").click()
    page.locator(".rv-add-in").fill("новий")
    page.locator(".rv-add-in").press("Enter")
    expect(page.locator("#rvTags")).to_contain_text("новий")
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    assert len(page.saves) == 1
    sent = page.saves[0]
    assert sent["title"] == "Моя назва"
    assert sent["text"] == "Виправлений текст."
    assert sent["rawText"] == "Привіт"
    assert sent["tags"] == ["новий"]
    assert sent["mood"] == ["Спокійний"]
    expect(page.locator("#homeEntries").get_by_text("Моя назва")).to_be_visible()


def test_raw_text_toggle_is_read_only_and_keeps_edits(open_app):
    page = review_ready(open_app)
    page.locator("#rvText").fill("Моя правка")
    page.locator("#rvSeg").get_by_text("Оригінал").click()
    expect(page.locator("#rvText")).to_have_value("Привіт")
    expect(page.locator("#rvText")).not_to_be_editable()
    page.locator("#rvSeg").get_by_text("Оброблений").click()
    expect(page.locator("#rvText")).to_have_value("Моя правка")


def test_removing_a_mood_chip_is_saved(open_app):
    page = review_ready(open_app)
    page.locator("#rvMood .rv-del").click()
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    assert page.saves[0]["mood"] == []


def scale(page, key, value):
    page.locator(f'#rvScales button[data-k="{key}"][data-v="{value}"]').click()


def test_scales_start_from_the_models_guess_and_show_the_derived_state(open_app):
    page = review_ready(open_app)
    for key, value in (("valence", "1"), ("energy", "0"), ("control", "1")):
        expect(page.locator(f'#rvScales button[data-k="{key}"][data-v="{value}"]')).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#rvScales button.pred")).to_have_count(3)
    expect(page.locator("#rvDerived")).to_contain_text("Гарний")
    expect(page.locator("#rvDerived")).to_contain_text("стан за трьома шкалами")


def test_correcting_the_scales_changes_the_state_and_saves_both_values(open_app):
    page = review_ready(open_app)
    scale(page, "valence", "-1")
    scale(page, "control", "-2")
    expect(page.locator("#rvDerived")).to_contain_text("Пригнічений")
    expect(page.locator("#rvDerived")).to_contain_text("модель вгадала «Гарний»")
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    sent = page.saves[0]
    assert (sent["valence"], sent["energy"], sent["control"]) == (-1, 0, -2)
    assert (sent["pred_valence"], sent["pred_energy"], sent["pred_control"]) == (1, 0, 1)
    assert sent["emotional_state"] == "Пригнічений"


def test_without_scales_from_the_backend_the_user_sets_them_and_saving_still_works(open_app):
    enriched = {k: v for k, v in ENRICHED.items() if k not in ("valence", "energy", "control")}
    page = open_app(enriched=enriched)
    page.evaluate(SEED_DRAFT)
    page.reload()
    expect(page.locator("#rvSave")).to_be_enabled()
    expect(page.locator("#rvDerived")).to_contain_text("Задай усі три шкали")
    expect(page.locator("#rvScales button.pred")).to_have_count(0)
    page.locator("#rvSave").click()  # nothing set: the model's own label (if any) is kept
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    assert page.saves[0]["valence"] is None and page.saves[0]["pred_valence"] is None
    assert page.saves[0]["emotional_state"] == "Гарний"


def test_close_asks_before_deleting_and_can_be_cancelled(open_app):
    page = review_ready(open_app)
    page.locator("#rvClose").click()
    expect(page.locator("#discardSheet")).to_have_class(re.compile("up"))
    page.get_by_role("button", name="Залишити").click()
    expect(page.locator("#discardSheet")).not_to_have_class(re.compile("up"))
    expect(page.locator("#review")).to_have_class(re.compile("active"))
    assert page.evaluate(SEED_CHECK) is True, "draft survives a cancelled discard"


def test_processing_state_keeps_save_disabled(open_app):
    def slow(route):
        page.wait_for_timeout(1500)
        route.fulfill(json={"text": "Привіт"}, headers={"access-control-allow-origin": "*"})

    page = open_app(transcribe=slow)
    page.evaluate(SEED_DRAFT)
    page.reload()
    expect(page.locator("#review")).to_have_attribute("data-s", "transcribing")
    expect(page.locator("#rvSave")).to_be_disabled()
    expect(page.locator("#review")).to_have_attribute("data-s", "ready", timeout=8000)
    expect(page.locator("#rvSave")).to_be_enabled()


SEED_CHECK = """() => new Promise(resolve => {
  const req = indexedDB.open('whisper-draft', 1);
  req.onsuccess = () => {
    const q = req.result.transaction('chunks').objectStore('chunks').count();
    q.onsuccess = () => resolve(q.result > 0);
  };
})"""


CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*"}


def backend_route(page, name, handler):
    """Overrides one endpoint of the mocked backend."""
    def handle(route):
        if route.request.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        return handler(route)

    page.route(f"https://backend.test/{name}", handle)


def down(route):
    route.fulfill(status=503, body="down", headers=CORS)


def accept(saved, sync=None):
    def handle(route):
        entry = json.loads(route.request.post_data)["entry"]
        saved.append(entry)
        extra = {"sync": sync} if sync else {}
        route.fulfill(json={**entry, "id": 100, "created_at": entry.get("recorded_at"), **extra}, headers=CORS)
    return handle


OUTBOX = """() => new Promise(resolve => {
  const req = indexedDB.open('whisper-outbox', 1);
  req.onsuccess = () => {
    const q = req.result.transaction('items').objectStore('items').getAll();
    q.onsuccess = () => resolve(q.result.map(i => ({ saved: i.saved, audio: i.audio.length })));
  };
})"""


def test_a_failed_save_stays_queued_across_reloads_and_is_sent_later(open_app):
    page = review_ready(open_app)
    backend_route(page, "save", down)
    backend_route(page, "audio", down)
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    expect(page.locator("#homeEntries")).to_contain_text("не надіслано")

    page.reload()  # the server list loads fine and must not wipe the unsent entry
    expect(page.locator("#homeEntries")).to_contain_text("Відновлена думка")
    expect(page.locator("#homeEntries")).to_contain_text("не надіслано")
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))  # not offered as a draft a second time
    assert page.evaluate(OUTBOX) == [{"saved": False, "audio": 1}]

    saved = []
    backend_route(page, "save", accept(saved))
    backend_route(page, "audio", lambda r: r.fulfill(json={"audio_path": "2026/10/x.opus"}, headers=CORS))
    page.evaluate("flushOutbox()")
    expect(page.locator("#homeEntries")).not_to_contain_text("не надіслано")
    assert len(saved) == 1 and saved[0]["client_id"] and saved[0]["recorded_at"]
    assert saved[0]["audio_path"] == "2026/10/x.opus"
    assert page.evaluate(OUTBOX) == []


def test_audio_that_failed_to_upload_is_kept_and_attached_later(open_app):
    page = review_ready(open_app)
    saved = []
    backend_route(page, "save", accept(saved))
    backend_route(page, "audio", down)
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    expect(page.locator("#homeEntries")).not_to_contain_text("не надіслано")  # the text is on the server
    assert page.evaluate(OUTBOX) == [{"saved": True, "audio": 1}]

    backend_route(page, "audio", lambda r: r.fulfill(json={"audio_path": "2026/10/x.opus"}, headers=CORS))
    page.evaluate("flushOutbox()")
    page.wait_for_function("ENTRIES.some(e => e.audioPath === '2026/10/x.opus')")
    assert saved[-1]["attach_only"] is True and saved[-1]["client_id"] == saved[0]["client_id"]
    assert page.evaluate(OUTBOX) == []


def test_an_unsent_entry_can_be_deleted_but_not_edited(open_app):
    page = review_ready(open_app)
    backend_route(page, "save", down)
    page.locator("#rvSave").click()
    expect(page.locator("#homeEntries")).to_contain_text("не надіслано")
    page.locator(TOAST).click()  # the sticky warning covers the header until tapped
    page.locator("#homeEntries .entry-card", has_text="Відновлена думка").click()
    expect(page.locator(".det-pending")).to_be_visible()
    expect(page.locator("#detEdit")).to_be_hidden()
    page.on("dialog", lambda d: d.accept())
    page.locator("#detail .hdr-btn.danger").click()
    expect(page.locator("#homeEntries")).not_to_contain_text("Відновлена думка")
    assert page.evaluate(OUTBOX) == []


def test_entries_older_versions_left_only_in_the_cache_are_rescued(open_app):
    local = {"id": 1700000000000, "title": "Старий локальний", "text": "текст", "local": True,
             "createdAt": "2026-10-01T10:00:00Z", "mood": [], "tags": []}
    seed = f"if (!sessionStorage.seeded) {{ sessionStorage.seeded = 1; localStorage.setItem('diary_entries', {json.dumps(json.dumps([local]))}); }}"
    page = open_app(init_script=seed)
    page.wait_for_function("ENTRIES.some(e => e.id === 99)")  # the mocked /save answered with id 99
    assert page.saves[0]["client_id"] == "legacy-1700000000000"
    assert page.saves[0]["recorded_at"] == "2026-10-01T10:00:00Z"


def test_the_recording_time_travels_from_record_to_enrich_and_save(open_app):
    page = open_app(init_script=FAKE_MIC)
    bodies = []

    def enrich(route):
        bodies.append(json.loads(route.request.post_data))
        route.fulfill(json=ENRICHED, headers=CORS)

    backend_route(page, "enrich", enrich)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    page.wait_for_timeout(1200)
    before_stop = page.evaluate("new Date(Date.now() - 1000).toISOString()")
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#rvSave")).to_be_enabled()
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    assert bodies[0]["recorded_at"] == page.saves[0]["recorded_at"] < before_stop


TOAST = "#toast"


def toast_shown(page, kind, text):
    t = page.locator(TOAST)
    expect(t).to_have_class(re.compile(rf"\b{kind}\b"))
    expect(t).to_have_class(re.compile(r"\bon\b"))
    expect(t).to_have_text(text)


def toast_gone(page):
    expect(page.locator(TOAST)).not_to_have_class(re.compile(r"\bon\b"))


AUDIO_OK = {"audio_path": "2026/10/x.opus"}


def test_a_saved_entry_shows_one_ok_toast_that_dismisses_itself(open_app):
    page = review_ready(open_app)
    backend_route(page, "audio", lambda r: r.fulfill(json=AUDIO_OK, headers=CORS))
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    toast_shown(page, "ok", "Запис збережено")
    toast_gone(page)  # ok lives about 2.5 s


def test_sync_failure_after_save_is_a_warning_with_the_list_not_an_alert(open_app):
    page = review_ready(open_app)
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    backend_route(page, "save", accept([], sync={"notion": "error", "vector": "ok"}))
    backend_route(page, "audio", lambda r: r.fulfill(json=AUDIO_OK, headers=CORS))
    page.locator("#rvSave").click()
    toast_shown(page, "warn", "Збережено в застосунку, але не синхронізовано: notion (error)")
    assert dialogs == []


def test_sync_failure_after_edit_is_a_warning(open_app):
    page = open_app()
    open_detail(page, 3)
    page.evaluate("openEdit()")

    def patched(route):
        body = json.loads(route.request.post_data)
        row = next(e for e in ENTRIES if e["id"] == 3)
        route.fulfill(json={**row, **body, "sync": {"vector": "error"}}, headers=CORS)

    backend_route(page, "entries/3", patched)
    page.locator("#editSaveBtn").click()
    toast_shown(page, "warn", "Збережено в застосунку, але не синхронізовано: vector (error)")


def test_a_save_the_server_refused_stays_on_the_phone_with_a_sticky_warning(open_app):
    page = review_ready(open_app)
    backend_route(page, "save", down)
    backend_route(page, "audio", down)
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    toast_shown(page, "warn", "Сервер не прийняв запис. Він лишився на телефоні й буде надісланий пізніше")
    page.wait_for_timeout(7000)  # warn lives 6 s, but this one is sticky
    expect(page.locator(TOAST)).to_have_class(re.compile(r"\bon\b"))
    page.locator(TOAST).click()
    toast_gone(page)


def test_text_saved_but_audio_failed_shows_a_warning(open_app):
    page = review_ready(open_app)
    backend_route(page, "save", accept([]))
    backend_route(page, "audio", down)
    page.locator("#rvSave").click()
    expect(page.locator("#review")).not_to_have_class(re.compile("active"))
    toast_shown(page, "warn", "Текст збережено, аудіо ще не на сервері. Дошлемо пізніше")


def test_no_toast_at_app_start_while_an_entry_is_still_unsent(open_app):
    page = review_ready(open_app)
    backend_route(page, "save", down)
    backend_route(page, "audio", down)
    page.locator("#rvSave").click()
    toast_shown(page, "warn", "Сервер не прийняв запис. Він лишився на телефоні й буде надісланий пізніше")
    page.reload()  # the send fails again at start: nothing was delivered, so no toast
    expect(page.locator("#homeEntries")).to_contain_text("не надіслано")
    toast_gone(page)


def test_a_background_delivery_shows_one_ok_toast(open_app):
    page = review_ready(open_app)
    backend_route(page, "save", down)
    backend_route(page, "audio", down)
    page.locator("#rvSave").click()
    expect(page.locator("#homeEntries")).to_contain_text("не надіслано")
    page.reload()
    saved = []
    backend_route(page, "save", accept(saved))
    backend_route(page, "audio", lambda r: r.fulfill(json={"audio_path": "2026/10/x.opus"}, headers=CORS))
    page.evaluate("flushOutbox()")
    toast_shown(page, "ok", "Запис надіслано")
    assert len(saved) == 1


def test_only_one_toast_shows_and_a_new_one_replaces_the_old(open_app):
    page = open_app()
    page.evaluate("toast('warn', 'Перше', { sticky: true })")
    page.evaluate("toast('err', 'Друге')")
    toast_shown(page, "err", "Друге")
    expect(page.locator(TOAST)).to_have_count(1)
    page.wait_for_timeout(3000)  # err has no timer: it stays until tapped
    expect(page.locator(TOAST)).to_have_class(re.compile(r"\bon\b"))
    page.locator(TOAST).click()
    toast_gone(page)


# A fake level meter: the test decides how loud the microphone is
FAKE_LEVELS = """
window.__level = 0.5;
window.__split = { min: 600, max: 2500, quiet: 200 };
window.AudioContext = class {
  constructor() { this.state = 'running'; window.__ctx = (window.__ctx || 0) + 1; }
  createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
  createAnalyser() {
    return { fftSize: 2048, getByteTimeDomainData(a) { a.fill(128 + Math.round(window.__level * 127)); } };
  }
};
"""


def _numbered(calls):
    def reply(route):
        calls.append(1)
        route.fulfill(json={"text": f"частина{len(calls)}"}, headers={"access-control-allow-origin": "*"})
    return reply


def _record(page):
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))


def test_a_pause_in_speech_sends_a_segment_while_recording_goes_on(open_app):
    calls = []
    page = open_app(transcribe=_numbered(calls), init_script=FAKE_MIC + FAKE_LEVELS)
    _record(page)
    page.wait_for_timeout(1000)
    assert not calls, "speech without a pause is not cut before the limit"
    page.evaluate("window.__level = 0")
    page.wait_for_timeout(500)
    assert len(calls) == 1
    page.evaluate("window.__level = 0.5")
    page.wait_for_timeout(200)
    expect(page.locator("#recState")).to_have_text("Запис")
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    assert len(calls) == 2


def test_speech_without_pauses_is_cut_at_the_limit(open_app):
    calls = []
    page = open_app(transcribe=_numbered(calls), init_script=FAKE_MIC + FAKE_LEVELS)
    _record(page)
    page.wait_for_timeout(3200)
    assert len(calls) == 1


def test_splitting_can_be_switched_off(open_app):
    calls = []
    page = open_app(transcribe=_numbered(calls), init_script=FAKE_MIC + FAKE_LEVELS)
    page.evaluate("setPref('split', 'off')")
    _record(page)
    page.evaluate("window.__level = 0")
    page.wait_for_timeout(3200)
    assert not calls
    assert page.evaluate("window.__ctx || 0") == 0, "no audio graph when splitting is off"
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    assert len(calls) == 1


def test_transcription_progress_shows_parts_and_percent(open_app):
    held = []

    def slow(route):
        held.append(route)   # answered by the test, one part at a time

    page = open_app(transcribe=slow, init_script=FAKE_MIC)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    page.wait_for_timeout(300)
    page.locator("#pauseBtn").dispatch_event("click")
    page.wait_for_timeout(300)
    page.locator("#pauseBtn").dispatch_event("click")
    page.wait_for_timeout(300)
    page.locator("#recBtn").dispatch_event("click")
    text = page.locator("#rvProgText")
    expect(text).to_contain_text("частина 1 з 2")
    expect(text).to_contain_text("%")
    ok = {"headers": {"access-control-allow-origin": "*"}, "json": {"text": "текст"}}
    held[0].fulfill(**ok)
    expect(text).to_contain_text("частина 2 з 2")
    page.wait_for_timeout(200)
    held[1].fulfill(**ok)
    expect(page.locator("#rvTitle")).to_have_value("Відновлена думка")
    expect(page.locator(".rv-prog")).to_be_hidden()


def test_a_single_part_shows_only_the_percent(open_app):
    held = []
    page = open_app(transcribe=held.append, init_script=FAKE_MIC)
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    page.wait_for_timeout(300)
    page.locator("#recBtn").dispatch_event("click")
    text = page.locator("#rvProgText")
    expect(text).to_contain_text("≈")
    expect(text).not_to_contain_text("частина")
    held[0].fulfill(headers={"access-control-allow-origin": "*"}, json={"text": "текст"})
    expect(page.locator(".rv-prog")).to_be_hidden()


def test_a_waking_database_is_shown_and_recording_still_works(open_app):
    state = ["waking"]
    page = open_app(init_script=FAKE_MIC)
    page.route("**/db-status", lambda r: r.fulfill(json={"state": state[0]},
                                                   headers={"access-control-allow-origin": "*"}))
    page.evaluate("checkDb()")
    banner = page.locator("#backendBanner")
    expect(banner).to_contain_text("База прокидається")
    page.locator("#recBtn").dispatch_event("click")
    expect(page.locator("#btnWrap")).to_have_class(re.compile("rec"))
    state[0] = "ok"
    page.evaluate("checkDb()")
    expect(banner).to_be_hidden()
