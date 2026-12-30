# Whisper — голосовий щоденник (інструкція для агентів)

Прочитай цей файл першим. Деталі: `ARCHITECTURE.md` (чому так побудовано), `PLAN.md` (статус і roadmap), `SCREENS.md` (UX-специфікація екранів), `TRANSCRIPTION.md` (як працює розпізнавання аудіо; для перенесення в інші застосунки), `REFERENCES.md` (референси інших застосунків із Mobbin; лише натхнення, не брати рішення за замовчуванням).

## Що це

PWA українською: користувач диктує думку → Whisper транскрибує → GPT розбирає на поля → запис зберігається в Supabase (і, коли ввімкнено, у Notion + вектор для семантичного пошуку). Замінив n8n-флоу щоденника, якого вже немає.

**Це мобільний застосунок** (iPhone, PWA з Home Screen). Будь-яку UI-зміну оцінюй на малому екрані та з `env(safe-area-inset-*)`.

## Джерело записів

Записи надходять **лише через цей застосунок** (`/save`). n8n більше не працює: історія лишилась у `documents` і Notion. Аудіо старих записів (498 хв, 335 файлів) разово імпортоване в `audio_files` (`notion_page_id` → `audio_path`, файли в `~/whisper/audio/YYYY/MM/<id>.opus`); `scripts/import-voice-history.py` лишається лише як запис того, як це робилось. Записи не позначені джерелом (колонки/властивості «Джерело» немає). Щоб нові вектори лишались порівнянними зі старими, формат рядка для embedding і значення Notion-селектів мають лишатися такими, як у записів n8n.

## Архітектура

```
iPhone/Mac ──► PWA  https://ewgen15.github.io/whisper/   (GitHub Pages, папка docs/)
                │  fetch + заголовок X-API-Key
                ▼
        https://homeserver.tail54ecf6.ts.net   (Tailscale Funnel → публічний!)
                ▼
   Міні-PC (Ubuntu, Docker, ~/whisper/backend): FastAPI
      POST /transcribe   faster-whisper small, CPU, або сервіс Transcribator (TRANSCRIBE_BACKEND); необов'язкове поле language (uk|en, інакше автовизначення)
      POST /enrich       provider openai|anthropic (ключ з заголовка X-OpenAI-Key / X-Anthropic-Key або з .env), edit_level none|light|full: для full спершу gpt-4o править слова за контекстом, потім GPT-4o-mini → JSON з полями запису; recorded_at (ISO з часовою зоною, час початку запису) — з нього рахується time_of_day
      POST /audio        сегменти одного запису → один Opus-файл у AUDIO_DIR (ffmpeg), повертає audio_path
      GET  /entries/id/audio  віддає аудіо запису
      POST /save         entries (Supabase) + sync: documents/embeddings + Notion; зберігає notion_page_id/document_id; recorded_at → created_at (entries, documents) і «Дата запису» в Notion; client_id ідемпотентний (повтор не вставляє й не синхронізує вдруге); attach_only лише дописує аудіо до вже збереженого запису (404, якщо запис видалено)
      GET  /entries      читання з Supabase
      PATCH  /entries/id редагування (title,text,tags,mood,… і шкали valence/energy/control: стан перераховується) + оновлення Notion-сторінки та embedding
      DELETE /entries/id видалення; Notion-сторінка архівується, documents/embeddings видаляються
      GET  /stats        дні з настроями й емоційними станами з таблиці documents (для екрана статистики)
      GET  /db-status    стан бази ok|waking|down; приспаний проєкт будить (keepalive.py)
      GET  /health       без авторизації; поле db — останній відомий стан бази, backup — стан нічного бекапу (ok|failed|stale|unknown)
```

| Шар | Де | Примітки |
|---|---|---|
| Фронтенд | `docs/index.html` | Один файл, vanilla HTML/CSS/JS, без збірки. `docs/` = корінь GitHub Pages. Інших `.md` у `docs/` не клади — вони стануть публічними |
| Бекенд | `backend/app/` | `main.py` (роути, middleware), `transcription.py`, `enrichment.py` (промпт + правка тексту), `storage.py` (`entries`, читання для статистики), `integrations.py` (вектор + Notion), `stats.py` (агрегація по днях), `ratelimit.py`, `recorded.py` (recorded_at, client_id), `keepalive.py` (Supabase не спить) |
| Тести | `backend/tests/` | Без реальних викликів зовнішніх сервісів |
| Секрети | `~/whisper/backend/.env` **на сервері** | Ніколи не комітити, не друкувати в чат і не писати в документацію |

Репозиторій: `ewgen15/whisper`, гілка `main`. Сервер: SSH `ewgen15@100.67.129.25` (ключ `~/.ssh/id_ed25519`, доступний лише через Tailscale).

## Перевірки (обов'язково перед пушем)

```bash
python3 scripts/check-frontend.py          # синтаксис inline-скриптів у docs/*.html (node --check)
python3 -m py_compile backend/app/*.py
# повний набір (монтуй весь репозиторій: test_repo.py читає .github/) — Python 3.11 (локальний python3 = 3.9, `X | None` у модулях на ньому не імпортується):
docker run --rm -v "$PWD:/repo" -w /repo/backend python:3.11-slim sh -c \
  "pip install -q -r requirements-dev.txt && ruff check . && pytest -q -p no:cacheprovider"
```

- **UI-тести** (Playwright/WebKit, в'юпорт iPhone 14, бекенд підмінений): `pip install -r ui-tests/requirements.txt && playwright install webkit && cd ui-tests && pytest -q -p no:cacheprovider --browser webkit`. Їх виконує джоб `ui` у CI. Реальний iOS (Wake Lock, мікрофон, safe-area) вони не перевіряють.
- **Версія фронтенда:** після будь-якої зміни `docs/index.html` запускай `python3 scripts/stamp-version.py` — він пише `APP_VERSION` (дата + хеш вмісту), що видно під лого «Whisper» і в Діагностиці. Pre-push і CI (`--check`) падають, якщо штамп застарів.
- `.githooks/pre-push` запускає швидкі перевірки. Підключення на новій машині: `git config core.hooksPath .githooks`.
- CI: `.github/workflows/ci.yml` (ruff + pytest на 3.11, синтаксис фронтенда, валідність manifest). `deploy-backend.yml` викликає CI першим кроком (`needs: ci`) — червоний CI = немає деплою.
- Додаючи бекенд-логіку, додавай тест у `backend/tests/` (зовнішні виклики мокай — фікстури `sb`, `oai`, `notion` у `conftest.py`).
- Тести покривають: авторизацію й CORS/PNA; формат embedding-рядка; `save_vector` (порядок `documents` → `embeddings`, модель ada-002, пропуск порожнього тексту); payload Notion; ізоляцію збоїв у `sync_entry`; `/save` і поле `sync`; постобробку `enrich` (час доби рахує код). Також: надійність запису (`test_reliability.py`: повтор `/save` за `client_id`, `attach_only`, `recorded_at`), update/delete у Notion і векторах, PATCH/DELETE ендпоїнти, rate limit, структура CI-воркфлоу (`test_repo.py`). **Не покрито:** реальні виклики OpenAI/Supabase/Notion (перевіряються вручну тестовим записом, який потім видаляється), якість самого промпту, поведінку UI.
- Після тестів прибери артефакти (`__pycache__`, `.ruff_cache`) — вони в `.gitignore`, але не залишай їх у `backend/`, якщо монтував його в Docker.

## Деплой

- **Фронтенд:** `git push` у `main` → GitHub Pages оновлюється за ~1 хв. Користувач після цього може бачити стару версію через кеш PWA/Safari.
- **Бекенд:** `git push` змін у `backend/**` → GitHub Actions (Tailscale + SSH). **Автодеплой ненадійний** — контейнер може не перебудуватись. Перевіряй і за потреби вручну:
  ```bash
  ssh -i ~/.ssh/id_ed25519 ewgen15@100.67.129.25 \
    'cd ~/whisper && git pull origin main && cd backend && docker compose down && docker compose up -d --build'
  ```
  Використовуй `down` перед `up`, інакше буває «container name conflict / marked for removal». Те саме робить `scripts/deploy.sh`.
- **CI-джоби:** `backend`, `frontend`, `docker` (збірка образу + `/health`). Вони мають бути *required checks* у branch protection на `main` (налаштовується в GitHub UI).
- **Алерт:** `.github/workflows/uptime.yml` кожні 15 хв б'є в `/health`; якщо сервер лежить — відкриває issue `server-down` і падає (GitHub надсилає email), коли оживе — закриває issue.
- **Бекап:** щоночі о 03:30 скрипт сервера (`~/Documents/Kaizen/ops/home-server-backup/`) копіює аудіо, `.env` і дамп Supabase на Google Диск. `.github/workflows/backup-check.yml` раз на добу падає (email), якщо в `/health` `backup` не `ok`.
- **Rate limit:** `ratelimit.py` + `_GuardMiddleware` у `main.py` (ключ і ліміти в одному місці). Правильний ключ: 120 запитів/хв (`RATE_LIMIT_PER_MIN`); неправильний ключ: 10 спроб/хв на клієнта (`FAILED_AUTH_PER_MIN`) окремим лічильником, щоб флуд сторонніх не вичерпав ліміт власника (за Funnel усі можуть мати одну адресу). `/health` і OPTIONS не лімітуються; 401/429 мають CORS-заголовки (порядок: PNA → CORS → Guard).
- **Міграція й властивість Notion для `recorded_at`/`client_id`:** `backend/migrations/001_entries_client_id.sql` застосовано в Supabase, а властивість типу Date «Дата запису» додано в Notion-базу — обидва кроки 29.12.2026. Без них весь Notion-синк нових записів падає, тож на новому налаштуванні потрібні обидва. Папка `backend/migrations/` — SQL, які застосовуються вручну.
- Швидко перевірити код у контейнері без деплою: `cat file.py | ssh … 'docker exec -i backend-diary-backend-1 python -'`.

## Змінні середовища бекенду (`backend/.env` на сервері)

| Змінна | Призначення |
|---|---|
| `OPENAI_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY` | обов'язкові |
| `API_KEY` | якщо задано — усі запити (крім `OPTIONS` і `/health`) вимагають заголовок `X-API-Key`. Користувач вводить його в налаштуваннях застосунку. Бекенд **публічний** (Funnel), тому не вимикай |
| `ANTHROPIC_API_KEY` | необов'язково: ключ Claude за замовчуванням для `provider=anthropic`. Ключ із налаштувань застосунку (заголовок `X-Anthropic-Key`) має пріоритет. Моделі: `PROVIDERS` в `enrichment.py` (Sonnet — правка, Haiku — поля) |
| `AUDIO_DIR` | куди `/audio` кладе файли (за замовчуванням `/data/audio`; у Docker це `~/whisper/audio` на хості, том із `docker-compose.yml`). Папку треба бекапити |
| `TRANSCRIBE_BACKEND` | `service` (за замовчуванням) або `local`. `service`: аудіо йде в Transcribator (`TRANSCRIBATOR_URL`, `TRANSCRIBATOR_KEY`); будь-який його збій чи запис довший за 180 с — розпізнає локальна модель. Деталі: `MIGRATION-TO-TRANSCRIBATOR.md` |
| `TRANSCRIBE_VOCABULARY` | базові терміни через кому для розпізнавання й правки тексту; `vocabulary.py` сам додає назви латиницею, що є щонайменше у двох записах |
| `SUPABASE_ACCESS_TOKEN` | токен Management API (Project settings: read and write) — щоб відновлювати приспаний проєкт; `KEEPALIVE_RESTORE=false` вимикає відновлення, `KEEPALIVE_ENABLED=false` — фонову перевірку |
| `VECTOR_ENABLED=true` | `/save` додатково пише в `documents` + `embeddings` |
| `NOTION_ENABLED=true`, `NOTION_TOKEN`, (`NOTION_DATABASE_ID`) | `/save` додатково створює сторінку в Notion |

Прапорці `VECTOR_ENABLED` і `NOTION_ENABLED` на сервері ввімкнені (у коді за замовчуванням вимкнені). Збій синхронізації не ламає `/save`; статус повертається в полі `sync` відповіді.

## Дані

**Supabase** — проєкт «Vector AI Store» (`qvhndfdgczdtjxwlfsic`, eu-north-1), спільний з n8n:
- `entries` — те, що читає застосунок у списку (`storage.py`). Зараз там лише записи з застосунку (поки мало), тоді як у `documents` уся історія. `entries.created_at` = момент запису (`recorded_at`); `entries.client_id` — унікальний ключ ідемпотентності (міграція `backend/migrations/001_entries_client_id.sql`).
- `documents` — поля запису як в n8n (`topic`, `type`, `points` = рядок `• a • b`, …). Звідси ж `GET /stats` бере дати й настрої; `created_at` тут без часового поясу (трактуємо як UTC, день рахуємо за Києвом). Для старих записів n8n UTC не перевірено. Нові записи пишуть сюди `recorded_at` у UTC без зони.
- `entries.valence/energy/control` і `pred_*` — шкали −2..2 (`smallint`, nullable): що зберіг автор і що вгадала модель. Для записів до цієї фічі порожні.
- `embeddings` — `content` (= `documents.text`), `metadata` (topic/tags/type/mood), `embedding vector(1536)`, `document_id`.
- Модель embedding — **`text-embedding-ada-002`**. Вхідний рядок для вектора збирається в `integrations._embedding_input` у тому самому форматі, що й n8n-вузол («Назва теми: … Теги: … Ключові пункти: …»). **Не змінюй формат**, інакше нові вектори стануть непорівнянними зі старими.

**Notion** — база «🪬 Особистий щоденник» (id `1c745674-5b78-80af-aca8-c828db2feb60`). Властивості: Name, Настрій, Теги, Тип запису, Емоційний стан, Фізичний стан, Час доби, Дата запису (Date, з `recorded_at`; її треба додати вручну), Контекст, Проект, Ім'я контакта. Тіло сторінки — текст + блок «Тези». Select-значення мають збігатися з наявними опціями (список у промпті `enrichment.py`), щоб не плодити нові.

## Промпт розбору (`enrichment.py`)

- Рівень правки (`edit_level`, налаштування у застосунку): `none` — текст лишається як є; `light` — пунктуація й очевидні помилки; `full` — окремий прохід `gpt-4o` (`correct_transcript`) виправляє дивні слова за контекстом, потім `gpt-4o-mini` витягує поля. Сирий транскрипт завжди зберігається в `entries.raw_text`. При збої правки беремо сирий текст.
- Повертає JSON: `title, text, mood, physical_state, context, project, people, tags, entry_type, time_of_day, points` плюс три шкали `valence`, `energy`, `control` (цілі −2..2) і `emotional_state`.
- **Емоційний стан не оцінює модель, його рахує код:** шкали дає окремий дешевий виклик (`_assess_scales`, промпт `_SCALES_PROMPT`), а `scales.derive_state` виводить стан (приємно+енергійно = Позитивний, приємно = Гарний, неприємно + немає контролю = Пригнічений, неприємно = Поганий, нейтрально = Нейтральний; контроль −2 робить Пригніченим навіть нейтральний тон). `/save` ще раз перераховує стан із шкал (`apply_scales`), тож він не розходиться з числами. Окремий виклик потрібен, бо ті самі шкали всередині великого промпту давали 13/36 збігів із розміткою автора проти ~17–18/36 окремим викликом.
- На екрані оцінки автор бачить прогноз трьох шкал і може його виправити; `entries` зберігає і його значення (`valence/energy/control`), і прогноз моделі (`pred_*`). Браузерна копія `deriveState` у `docs/index.html` (між маркерами `@derive-state-start/end`) має збігатися з Python: це перевіряє `backend/tests/test_scales.py` через `node`.
- Якість (розмітка автора, 36 записів): точний збіг стану ~47% (20 випадкових — 55%), стабільність між запусками 100%; деталі й методика в локальному `ANALYSIS-voice-and-mood.md`.
- `time_of_day` **рахує код** за київським часом із `recorded_at` (без нього — з поточного часу), не модель.
- `project` та `people` — **експериментальні** поля (свідомо без глибокого допрацювання). `people` пишеться лише в Notion «Ім'я контакта».
- Після зміни промпту проганяй реальні приклади (див. «Швидко перевірити» вище): `gpt-4o-mini` схильна копіювати значення з прикладу в промпті та вигадувати ролі («друг») — перевіряй `project`/`context` на записах, де їх немає.

## Підводні камені (вже наступали на граблі)

- **Chrome Private Network Access:** запити з github.io на Tailscale-адреси вимагають `Access-Control-Allow-Private-Network: true`. Це робить чистий ASGI-middleware `_PNAMiddleware` у `main.py`; `BaseHTTPMiddleware` не бачить preflight-відповідей `CORSMiddleware`.
- **iOS PWA має власний `localStorage`**, окремий від Safari: backend URL і API-ключ вводяться в налаштуваннях саме в PWA. Без цього — банер «Бекенд недоступний».
- **iOS ігнорує іконки з manifest** і бере `docs/apple-touch-icon.png`. `icon.svg` — нова біла/`#7B6FA8`; PNG (`apple-touch-icon.png`, `icon-192.png`, `icon-512.png`) **досі старі** (градієнт). Користувач відмовився від генерації PNG скриптами — питай, як оновити.
- Фон-градієнт на `body`, `html, body { height:100% }`, `.app { height:100vh }`. В iOS PWA layout viewport буває коротшим за екран (793 проти 852 на iPhone з островом) — це давало смужку знизу; її лікує `fitScreenHeight()` в `index.html` (тягне html/body/.app до `screen.height`, коли розрив 20–120pt). Не повертай `100dvh`, фіксований `::before` чи фон на корені — пробували, не працює.
- **Екран блокується — iOS зупиняє мікрофон.** Під час запису застосунок тримає Screen Wake Lock (`holdScreen`/`releaseScreen`, повторний запит у `visibilitychange`); якщо запис усе ж обірвався, `stopRecording` збирає аудіо з уже отриманих шматків.
- **Чернетка аудіо:** під час запису шматки пишуться в IndexedDB (`whisper-draft`, версія 1, як `ArrayBuffer`, не `Blob`: Safari губив Blob-и); разом із ними в `meta` лежать `clientId` і `recordedAt`, які фіксуються на старті запису. Чернетку очищають лише після того, як запис і аудіо покладено в outbox (нижче). При збої обробки кнопка стає «Повторити»; при старті `recoverDraft()` підхоплює недоторканий запис, а якщо його вже є в outbox — лише прибирає чернетку. `localStorage` для аудіо не годиться (квота ~5 МБ, лише рядки). Збереження реального `MediaRecorder` у тестах не покрите — лише відновлення з підсіяної чернетки.
- **Пауза запису:** пауза закінчує сегмент (окремий файл) і одразу транскрибує його; «Продовжити» відкриває новий `MediaRecorder` на тому ж потоці мікрофона. Стоп збирає текст усіх сегментів. Сегменти при збереженні йдуть одним запитом на `/audio` й склеюються на сервері в один Opus-файл (`entries.audio_path`); якщо впало лише `/audio`, текст уже збережено, а запис лишається в outbox з `attach_only`, і аудіо дошлеться пізніше. Opus у Safari на iOS може не відтворюватись — плеєр із сервера ще не робився. Після блокування екрана iOS лишає стрім «живим», але німим: тому «Продовжити» завжди відкриває мікрофон заново, а під час запису `micCheck()` стежить за `track.muted/readyState` і за паузами між шматками (>2.5 с); при збої показує «Мікрофон не чує» і, якщо сторінка видима, відкриває мікрофон знову (`recoverMic`). Поведінка паузи на реальному iPhone (Wake Lock знімається на паузі, мікрофон) не перевірена. У UI-тестах мікрофон підміняє `FAKE_MIC` (через `Object.defineProperty(navigator, 'mediaDevices', …)` — присвоєння `getUserMedia` не спрацьовує в WebKit).
- **Detail і Review — один макет.** Збережений запис показується тією самою білою карткою, що й щойно записаний (`.rv-paper`, ті самі чипи `chipHtml`, редактор і перегляд шкал `drawScaleEditor`/`scaleReadonlyHtml`), лише без редагування; не повертай окремі стилі для Detail. Шторка редагування має ті самі шкали.
- **Аудіо у Detail:** плеєр є лише в записів із `audio_path`. Файл тягнеться через `fetch` із `X-API-Key` (`<audio src>` не вміє заголовків) і грає з blob. Перед цим елемент `Audio` створюється й стартує **в обробнику кліку** (тихий WAV), інакше iOS забороняє `play()` після `await`. Формат Opus: чи грає він у Safari на iPhone, **не перевірено** (на Mac не можна); якщо `canPlayType` порожній, показується пояснення. Якщо не грає — перекодувати в m4a на сервері.
- **Кнопка «Оновити застосунок»** (Діагностика) знімає service worker і кеші та перезавантажує сторінку, не чіпаючи `localStorage`, тобто API-ключ лишається.
- **Емодзі й кольори настроїв** — не захардкоджені: таблиці `MOOD_LOOK`, `EMO_STATE_LOOK`, `PHYS_STATE_LOOK` у `index.html` шукають за коренем слова (заперечення першими); невідоме значення показується нейтрально. Словник у n8n набагато ширший за новий промпт, тож перевіряй нові слова.
- **Статистика:** календар настрою (власний CSS-grid, підписи місяців із роком у першому місяці й січнях) + стовпчики по місяцях на Chart.js 4.4.1 з cdnjs, що вантажиться ліниво при першому відкритті екрана.
- Банер помилки зсуває шапку через `body.has-banner .hdr`; інакше він перекриває кнопку налаштувань.
- `localStorage['diary_entries']` — кеш-фолбек списку; він маскує проблеми з бекендом, тому для діагностики є панель «Діагностика» в налаштуваннях. Непідтверджені записи в кеш не пишуться: вони в outbox, а кеш перезаписується даними сервера.
- **Outbox (`whisper-outbox`, IndexedDB, ключ `clientId`):** «Зберегти» спершу кладе текст і аудіо в outbox і лише потім чистить чернетку. Запис іде з outbox тільки тоді, коли сервер має і текст, і аудіо. Повторна відправка: при старті, при поверненні в застосунок, на `online`, після збереження налаштувань і кнопкою «Надіслати зараз». Непідтверджені записи в списку мають позначку «не надіслано»: їх можна видалити, але не редагувати. Старі записи лише на пристрої з кешу `diary_entries` переносяться в outbox. `recorded_at` (зі старту запису) визначає день і час доби; `client_id` (той самий `clientId`) робить повтор `/save` безпечним: сервер не вставляє запис удруге. Схема: `backend/migrations/`, застосовується вручну (див. «Деплой»).
- Авто-режим/класифікатор може блокувати зовнішні тунелі (`tailscale funnel`) та друк секретів — для цього потрібна явна згода користувача. **Не виводь вміст `.env`** (раніше в чат потрапив `OPENAI_API_KEY`).

## Стан робочої копії

- `pwa/`, `test-samples/` у `.gitignore` (локальні). Кореневі `index.html`, `manifest.json`, `prototype.html` позначені як видалені — це давній стан, **не відновлюй і не коміть** їх; жива версія лежить у `docs/`.
- Не вся вміст `design/` потрібен у проді: це демо й референси (`design/references/`). `icon-demo.html`, скріншоти `Saved Messages Image*.jpg`, `.vscode/`, `docs/codemie/` — неtracked, не додавай їх у коміти без прохання.
- Коміти: короткий заголовок англійською, пояснення за потреби; додавай `git add` лише потрібні файли (не `git add -A`).

## Задачі (Notion)

Задачі проєкту живуть у Notion, а не лише в `PLAN.md`: `PLAN.md` — roadmap і контекст, Notion — робочий список.

- Проєкт: https://app.notion.com/p/40c456745b788196ad31ea20e16d923e
- База задач: `collection://21745674-5b78-80bf-a288-000b4915aaa6` («😎 Задачі»)

**Як записувати** (кожен пункт плану → окрема задача):

| Поле | Значення |
|---|---|
| Name | коротка дія («Додати X», «Виправити Y»); для треку «Карта дня» префікс `[карта]` |
| 💌 Проекти | посилання на проєкт вище |
| Статус | «Запланована задача» (далі: В роботі / На паузі / Блокована / Виконана) |
| Пріоритет | P1 — блокує інше або ризик втрати даних; P2 — основне; P3 — покращення |
| Виконавець | «Claude» для коду, «Я» для рішень і ручних дій (iPhone, GitHub UI, секрети) |
| Тіло | **Контекст**, **Що зробити**, **Готово, коли** (критерії) |

**Правила**
- Перед створенням перевір наявні задачі проєкту (запит до бази за відношенням «💌 Проекти»), щоб не дублювати.
- Перед записом отримай схему бази (`fetch` за `collection://…`) і користуйся точними назвами властивостей. Одруківка в назві поля відхиляє весь пакет.
- Закінчивши задачу, став статус «Виконана» й познач пункт у `PLAN.md` як `[x]`.
- Нове рішення чи борг, який з'явився в роботі, додавай і в `PLAN.md`, і в Notion.

## Мова

Користувач спілкується українською; UI, промпти й документація — українською. Імена змінних, коментарі в коді та повідомлення комітів — англійською.
