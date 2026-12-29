import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from openai import OpenAI

from .recorded import parse_recorded_at
from .scales import SCALES, clean_scale, derive_state
from .vocabulary import get_vocabulary

client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])

# Models per provider: a stronger one for context-aware correction, a cheaper one for field extraction.
PROVIDERS = {
    "openai": {"correct": "gpt-4o", "extract": "gpt-4o-mini"},
    "anthropic": {"correct": "claude-sonnet-5-5", "extract": "claude-haiku-5-5"},
}


class MissingKeyError(ValueError):
    """No API key for the chosen provider (neither sent by the client nor set in the environment)."""


def _complete(provider: str, api_key: str | None, role: str, system: str, messages: list,
              temperature: float, json_mode: bool = False) -> str:
    model = PROVIDERS[provider][role]
    if provider == "anthropic":
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise MissingKeyError("Ключ Anthropic не задано")
        import anthropic  # imported lazily: only needed when this provider is used

        resp = anthropic.Anthropic(api_key=key).messages.create(
            model=model, system=system, messages=messages, max_tokens=4096, temperature=temperature,
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    oai = OpenAI(api_key=api_key) if api_key else client
    kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
    resp = oai.chat.completions.create(
        model=model, messages=[{"role": "system", "content": system}, *messages],
        temperature=temperature, **kwargs,
    )
    return resp.choices[0].message.content or ""


def _parse_json(text: str) -> dict:
    # Claude has no JSON mode: take the outermost object even if wrapped in prose or a code fence.
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1] if start != -1 and end > start else text)

_TZ = ZoneInfo("Europe/Kyiv")

# How much the model may touch the `text` field. "none" is enforced in code, not by the model.
EDIT_LEVELS = {
    "none": "Поле text буде замінено оригінальною транскрипцією; решту полів заповни за змістом.",
    "light": (
        "Поле text: лише розстав розділові знаки та великі літери, виправ явні помилки розпізнавання слів "
        "і розділи на абзаци. Слова-паразити, повтори, порядок і формулювання НЕ чіпай."
    ),
    "full": "Поле text: повне редагування за правилами для text вище.",
}

_SYSTEM_PROMPT = """
Ти — редактор і аналітик особистого голосового щоденника. Користувач диктує думки українською; Whisper розпізнає мову, тож у тексті бувають слова-паразити, обірвані фрази та помилки розпізнавання імен.

Ти отримуєш запис у тегах <transcript> і час запису в тегах <recorded_at>. Розбери запис на поля нижче та поверни один JSON-об'єкт.

<fields>
- title: назва теми українською, 4–10 слів, конкретна («Штукатурні роботи в спальні», а не «Робота вдома»). Без крапки в кінці.
- text: відредагована версія транскрипції. Збережи ВЕСЬ зміст, порядок думок і живу інтонацію від першої особи. Прибери слова-паразити («ну», «типу», «значить», «як би») та повтори, виправ очевидні помилки розпізнавання й розділи на абзаци (\\n\\n), де змінюється тема. Не скорочуй, не узагальнюй, не додавай нічого від себе.
- mood: масив із 1–4 тегів настрою — що людина відчуває в записі. ЗАВЖДИ заповнюй, навіть якщо емоції не названо прямо: виводь їх з тону, подій і оцінок («весь день пішов на це» → розчарований). Пріоритетно обирай зі списку: позитивний, радісний, натхненний, піднесений, зацікавлений, спокійний, замислений, задумливий, рефлексивний, ностальгічний, невпевнений, невизначений, розгублений, сумнівний, тривожний, роздратований, розчарований, втомлений, пригнічений. Якщо жодне не влучає точно, додай власний короткий тег (одне слово). Порядок: від найсильнішого до найслабшого.
- physical_state: фізичний стан із [Гарний, Бадьорий, Нейтральний, Втомлений, Поганий, Хворий]. Став «Нейтральний», якщо про самопочуття тіла нічого не сказано.
- context: одне речення (до 15 слів) про ситуацію: де, що відбувалося, з ким. Не повторюй title. Людей називай лише за іменем із тексту («з Мар'яном»); слова «друг», «колега», «родич» не використовуй, якщо їх не сказано.
- project: (експериментальне поле) назва проєкту або великої діяльності, до якої запис належить за змістом, навіть якщо її не названо прямо («Ремонт будинку», «Whisper»). Одноразова згадка мимохідь — не проєкт. Якщо сумніваєшся — null.
- people: (експериментальне поле) масив імен людей, які діють або згадуються в записі, у називному відмінку («Мар'ян», а не «Мар'яном»). Лише імена з тексту, без ролей і родинних слів. Порожній масив, якщо нікого не названо.
- tags: 3–6 тематичних тегів, малими літерами, 1–2 слова кожен, без решіток і ком. Конкретні теми («штукатурка», «опалення»), не загальні («життя», «думки»).
- entry_type: один із [Рефлексія, Спостереження, Планування, Ідея, Подія, Інсайт, Досвід, Аналіз, Проблема, Рішення, Роздуми, Оновлення, Не визначено]. Обирай за головною функцією запису: планує → Планування; описує що сталося → Подія або Оновлення; осмислює почуття → Рефлексія; скаржиться на труднощі → Проблема.
- time_of_day: один із [Ранок, День, Вечір, Ніч], тільки за часом з <recorded_at>: 05–11 Ранок, 12–16 День, 17–22 Вечір, 23–04 Ніч.
- points: 3–6 ключових тез, по одному реченню (до 20 слів). Кожна теза — окремий факт, рішення або висновок із запису, без води. Передай також емоційний зсув, якщо він був.
</fields>

<rules>
- Не вигадуй фактів, імен і подій, яких немає в транскрипції. Якщо ім'я схоже на помилку розпізнавання, залиш як є.
- Якщо запис дуже короткий, заповни всі поля з того, що є; points можуть мати 1–2 пункти, mood — мінімум 1 тег.
- Якщо запис англійською, пиши text, title, context, points і tags англійською; поля зі списками (physical_state, entry_type, time_of_day) і mood завжди обирай з українських списків вище.
- Поля emotional_state, valence, energy і control НЕ повертай: емоційний стан оцінюється окремо.
- Відповідай ТІЛЬКИ валідним JSON без пояснень і без markdown. Усі перелічені ключі мають бути присутні.
</rules>

<example>
<sample_input>
<recorded_at>2026-10-19 07:40</recorded_at>
<transcript>
Ну вчора був, короче, дуже засмучений, що весь день, типу, пішов на опалення та насос. Але зрештою ми його включили. Зараз буду дивитися, що за ніч нагріло.
</transcript>
</sample_input>

<ideal_output>
{"title":"Непродуктивний день через налаштування опалення","text":"Вчора був дуже засмучений, що весь день пішов на опалення та насос. Але зрештою ми його включили. Зараз буду дивитися, що за ніч нагріло.","mood":["засмучений","розчарований","сподівання"],"physical_state":"Нейтральний","context":"Налаштування опалення в будинку","project":null,"people":[],"tags":["опалення","насос","непродуктивність"],"entry_type":"Рефлексія","time_of_day":"Ранок","points":["Увесь день пішов на налаштування опалення та насоса.","Опалення зрештою вдалося увімкнути.","Результат — перевірити вранці, наскільки нагрілося."]}
</ideal_output>

Цей вихід ідеальний, бо mood виведено з тону («дуже засмучений») і підсумку дня, а не лише з названих слів; text зберігає весь зміст без паразитів; time_of_day узято з 07:40, а не вгадано.
</example>
"""


# The three scales get their own cheap call: asked inside the big prompt above, the same model drifted towards
# «pleasant and energised» for almost every entry (13/36 against the author's own labels, 18/36 as a separate call).
_SCALES_PROMPT = """
Ти — уважний аналітик особистого голосового щоденника. Користувач диктує думки українською. Оціни емоційний стан запису за трьома шкалами. Кожна шкала — ціле число від -2 до 2. Орієнтуйся лише на явні ознаки в тексті; якщо ознак немає, став 0. Не домислюй почуттів, яких людина не виражає.

<scales>
valence — приємність тону запису.
  -2 сильне неприємне: відчай, злість, сильна тривога.
  -1 явне неприємне: розчарування, занепокоєння, невдоволення, поганий настрій, напруга, страх не встигнути чи втратити.
   0 нейтрально: розповідь про факти, плани, ідеї, роботу чи розмірковування без слів про приємне чи неприємне. Цікавість до теми чи ідеї — це 0, а не плюс. Змішані почуття, що врівноважують одне одного, теж 0.
  +1 явне приємне: задоволення, полегшення, спокійна радість, «вийшло добре».
  +2 сильне приємне: радість, захоплення, «дуже сподобалося».

energy — внутрішня енергія людини.
  -2 виснаження, апатія, «не хочу нічого робити», хвороба, безсонна ніч.
  -1 втома, млявість, «руки опускаються».
   0 звичайний рівень; про сили нічого не сказано. Сама цікавість до ідеї чи нові плани — 0.
  +1 явний підйом, бадьорість, «класно», «захопило», приплив сил.
  +2 сильне піднесення.

control — відчуття, що людина може вплинути на ситуацію.
  -2 безсилля: від неї нічого не залежить, чекає чужих рішень, зусилля марні, ситуація «застрягла» не з її вини.
  -1 скоріше не контролює: залежить від обставин, терміни чи люди тиснуть.
   0 про контроль нічого не сказано або змішано (найчастіший випадок).
  +1 скоріше контролює: є план і вибір, знає, що робити далі.
  +2 повністю контролює, діє за власним рішенням.
</scales>

<rules>
- Явні слова про настрій у перших реченнях («був пригнічений», «задовбався», «класно») — сильний сигнал, але зважай і на кінець запису.
- Плани, ідеї, аналіз і розмірковування без емоцій: valence 0, energy 0.
- Оцінюй те, що є в тексті, а не те, що можна було б відчувати за таких подій.
- Відповідай ТІЛЬКИ валідним JSON: {"valence": ціле, "energy": ціле, "control": ціле}.
</rules>
"""


def _assess_scales(text: str, provider: str, api_key: str | None) -> dict:
    """valence/energy/control in -2..2, or None for each when the call fails or answers nonsense — the user
    can still set them on the review screen."""
    try:
        raw = _complete(provider, api_key, "extract", _SCALES_PROMPT,
                        [{"role": "user", "content": f"<transcript>\n{text}\n</transcript>"}],
                        temperature=0.3, json_mode=True)
        parsed = _parse_json(raw)
    except Exception:
        parsed = {}
    return {key: clean_scale(parsed.get(key)) for key in SCALES}


CORRECTION_MODEL = "gpt-4o"

_CORRECTION_PROMPT = """
Ти — коректор розпізнаної мови. Whisper часто підставляє слова, схожі за звучанням, але безглузді в контексті («мандель» замість «модель», «їздить токенів» замість «їсть токени»). Твоє завдання — повернути той самий текст, у якому такі слова виправлено за змістом.

Дій у такому порядку:
1. Прочитай увесь текст і визнач його тему та ситуацію.
2. Знайди слова й фрази, які не мають сенсу в цій темі, не існують або граматично зламані (неузгоджені відмінки, обірвані слова на кшталт «поїзд іншої модели»).
3. Для кожної підбери слово чи фразу, що звучать схоже і ПІДХОДЯТЬ за змістом теми та сусідніх речень. Якщо підходящого варіанта немає — залиш як є.
4. Виправ узгодження відмінків і закінчень, які постраждали від заміни.

Правила:
- Не змінюй те, що має сенс. Не скорочуй, не узагальнюй, не додавай нічого від себе, не прибирай слова-паразити — зберігай порядок думок і інтонацію від першої особи.
- Імена людей і власні назви, у яких не впевнений, залиш.
- Поверни ТІЛЬКИ виправлений текст, без пояснень, лапок і markdown.
"""

_CORRECTION_EXAMPLE_IN = "Сьогодні тестували нову мандель, вона доволі багато їздить пам'яті. Тому я не зміг запустити її на старому ноутбуці."
_CORRECTION_EXAMPLE_OUT = "Сьогодні тестували нову модель, вона доволі багато їсть пам'яті. Тому я не зміг запустити її на старому ноутбуці."


def correct_transcript(raw_text: str, provider: str = "openai", api_key: str | None = None) -> str:
    """Context-aware fix of misheard words. Falls back to the raw text if the call fails."""
    system = _CORRECTION_PROMPT
    vocabulary = get_vocabulary()
    if vocabulary:
        system += ("\nСловник автора (пиши ці терміни саме так; не замінюй один на інший і не вставляй туди, "
                   f"де їх не казали): {vocabulary}.\n")
    try:
        corrected = _complete(
            provider, api_key, "correct", system,
            [
                {"role": "user", "content": _CORRECTION_EXAMPLE_IN},
                {"role": "assistant", "content": _CORRECTION_EXAMPLE_OUT},
                {"role": "user", "content": raw_text},
            ],
            temperature=0.2,
        ).strip()
        return corrected or raw_text
    except Exception:
        return raw_text


def _time_of_day(hour: int) -> str:
    if 5 <= hour <= 11:
        return "Ранок"
    if 12 <= hour <= 16:
        return "День"
    if 17 <= hour <= 22:
        return "Вечір"
    return "Ніч"


def enrich(raw_text: str, edit_level: str = "full", provider: str = "openai", api_key: str | None = None,
           recorded_at: str | None = None) -> dict:
    recorded = parse_recorded_at(recorded_at)
    now = recorded.astimezone(_TZ) if recorded else datetime.now(_TZ)
    source = correct_transcript(raw_text, provider, api_key) if edit_level == "full" else raw_text
    content = _complete(
        provider, api_key, "extract", _SYSTEM_PROMPT,
        [{"role": "user", "content": (
            f"<recorded_at>{now:%Y-%m-%d %H:%M}</recorded_at>\n"
            f"<edit_level>{edit_level}: {EDIT_LEVELS[edit_level]}</edit_level>\n"
            f"<transcript>\n{source}\n</transcript>"
        )}],
        temperature=0.3, json_mode=True,
    )
    result = _parse_json(content)
    # Deterministic, like the n8n Day_time node — never trust the model with the clock.
    result["time_of_day"] = _time_of_day(now.hour)
    if edit_level == "none":
        result["text"] = raw_text.strip()
    if not result.get("mood"):
        result["mood"] = []
    # The label comes from the three scales, not from the extraction prompt. Missing scales → no state;
    # the user can still set them on the review screen.
    result.update(_assess_scales(source, provider, api_key))
    result["emotional_state"] = derive_state(*(result[k] for k in SCALES))
    return result
