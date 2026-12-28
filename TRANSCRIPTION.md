# Розпізнавання аудіо (Whisper) — як це зроблено тут і як перенести

Коротка довідка для повторного використання в іншому застосунку. Усе нижче випливає з коду цього репозиторію (`backend/app/transcription.py`, `/transcribe` у `main.py`, запис у `docs/index.html`).

## Схема

```
браузер: MediaRecorder → шматки (100 мс) → Blob
   │  POST /transcribe  (multipart: file, language)  + X-API-Key
   ▼
сервер: FastAPI → тимчасовий файл → faster-whisper (small, CPU, int8) → {"text": "..."}
```

Сервер лише перетворює аудіо на текст. Аудіо при розпізнаванні не зберігається (окремо є `/audio`, див. `CLAUDE.md`).

## Контракт API

`POST /transcribe`, `multipart/form-data`:

| Поле | Значення |
|---|---|
| `file` | аудіо з `Content-Type`: `audio/webm`, `audio/mp4`, `audio/mpeg`, `audio/ogg`, `audio/wav`, `audio/x-wav`, `audio/m4a`, `audio/x-m4a` (частину `;codecs=…` сервер відкидає) |
| `language` | `auto` (за замовчуванням, автовизначення), `uk` або `en` |

Відповідь `200`: `{"text": "…"}`. Помилки: `415` (непідтримуваний тип), `422` (невірна мова), `401`/`429` (ключ, ліміт запитів). Таймінгів і сегментів у відповіді немає, лише суцільний текст.

## Серверний код (суть)

```python
from faster_whisper import WhisperModel   # faster-whisper==1.0.3

_model = None
def get_model():
    global _model
    if _model is None:                     # завантажується при першому запиті, а не на старті
        _model = WhisperModel("small", device="cpu", compute_type="int8")
    return _model

def transcribe(audio_bytes, suffix=".webm", language=None):
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_bytes); path = f.name
    try:
        segments, _ = get_model().transcribe(path, beam_size=5, language=language)
        return " ".join(s.text.strip() for s in segments)
    finally:
        os.unlink(path)
```

- Модель `small`, `int8` на CPU: підходить для домашнього сервера без GPU. Більша модель точніша, але повільніша; на GPU потрібен `device="cuda"` і `compute_type="float16"`.
- `faster-whisper` декодує аудіо через PyAV зі своїми бібліотеками ffmpeg, тож системний ffmpeg для самого розпізнавання не потрібен. У цьому проєкті він є в образі для іншого (`/audio`).
- Мови: у цьому застосунку дозволені `uk` і `en`; для інших додайте їх у перевірку в ендпоїнті (Whisper підтримує багато).

## Клієнт: запис у браузері

- `getUserMedia({audio: true})` → `new MediaRecorder(stream)` → `start(100)` (шматки по 100 мс).
- **Формат залежить від браузера:** Chrome дає `audio/webm;codecs=opus`, Safari/iOS `audio/mp4`. Не фіксуйте розширення; віддавайте `Blob` із тим `type`, який повернув рекордер (`recorder.mimeType`), сервер сам визначає тип із `Content-Type`.
- Після зупинки: `new Blob(chunks, {type: recorder.mimeType})` → `FormData` (`file`, `language`) → `fetch` із заголовком `X-API-Key`.
- **Пауза** тут завершує сегмент: кожен сегмент розпізнається окремо одразу, а при зупинці тексти склеюються через пробіл. «Продовжити» відкриває новий `MediaRecorder`.

## Підводні камені (на які вже наступали)

1. **iOS зупиняє мікрофон, коли екран гасне.** Під час запису тримайте Screen Wake Lock й заново беріть його при поверненні на сторінку. Після блокування потік лишається «живим», але німим, тому стежте за `track.muted` і паузами між шматками та відкривайте мікрофон заново.
2. **Не зберігайте аудіо в `localStorage`** (квота ~5 МБ, лише рядки). Шматки писали в IndexedDB як `ArrayBuffer`, а не `Blob`: Safari губив `Blob`-и. Це дозволяє відновити запис після збою обробки чи закриття застосунку.
3. **Ендпоїнт блокує сервер.** У `/transcribe` виклик `transcribe(...)` синхронний усередині `async def`, тож на час розпізнавання сервер не обробляє інші запити (навіть `/health`). Для нового застосунку обгорніть його в `run_in_threadpool`/`asyncio.to_thread` або винесіть у чергу.
4. **Холодний старт.** Модель вантажиться при першому запиті, а кеш Hugging Face не винесено в Docker-том, тому після перебудови контейнера перше розпізнавання довше (модель завантажується заново). Змонтуйте теку кешу (`~/.cache/huggingface`) у том, щоб цього уникнути. Це висновок із конфігурації, час я не вимірював.
5. **Whisper «чує» схожі за звучанням слова.** Після розпізнавання тут є необов'язковий прохід більшої мовної моделі, який виправляє слова за контекстом (`correct_transcript` у `enrichment.py`); сирий текст зберігається окремо.
6. **Публічний бекенд потрібно захистити:** ключ у заголовку (`X-API-Key`) і ліміт запитів (окремий лічильник невдалих спроб), інакше будь-хто витрачатиме ваш CPU.

## Що взяти в новий застосунок

Мінімум: `transcription.py` + ендпоїнт (з виправленням п. 3), `faster-whisper` у залежностях, Docker із томом для кешу моделі. На клієнті: обробка форматів `MediaRecorder`, Wake Lock і чернетка в IndexedDB, якщо запис довший за кілька секунд.
