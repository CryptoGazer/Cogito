# Cogito: план разработки «сначала смысл, потом оболочка»


**Goal:** Собрать и проверить на всех входах и выходах RAG и логический движок Cogito, дать владельцу тестовую оболочку, чтобы он трогал продукт после каждой вехи, и затем нарастить остальное.

**Architecture:** Ядро — пакет `most` на Python. RAG и движок — чистые функции над снимком библиотеки в памяти: на входе описание поста и состояние прогресса, на выходе решение и полная трасса «почему». Те же функции вызываются из тестов, из CLI и из API, поэтому стенд показывает ровно то, что проверяют тесты.

**Tech Stack:** Python 3.12, uv, pytest + hypothesis, numpy, PyMuPDF, pyahocorasick, wordfreq, FastAPI + uvicorn, SQLite; хаб — Vite + React + TypeScript с токенами, шрифтами и Dampf из `implace-night-kit.zip`.

**Spec:** [docs/3-architecture.md](3-architecture.md) (разделы 2–5), [2-decisions.md](2-decisions.md), [1-product.md](1-product.md).

Заменяет устаревший `archive/2026-12-09-stage0-stack-and-core.md`.

## Правило разработки

Работа идёт циклами, владелец трогает продукт после каждого:

1. **Веха смысла (M).** Бэкенд: код, тесты, команда CLI, которая показывает результат.
2. **Веха оболочки (UI).** Стенд в хабе догоняет бэкенд: всё новое видно и трогается руками.
3. **Владелец тыкает.** К каждой вехе оболочки приложен список «что потыкать и что должно получиться». Пока он тыкает, идёт следующая веха смысла; его замечания чинятся в начале следующего цикла.

**Заглушки видны.** Всё, что ещё не настоящее, помечено в стенде плашкой `stub`; список отдаёт `GET /api/capabilities`. Стенд никогда не выдаёт заглушку за работающую часть.

**Стенд сразу в приличном виде:** ночные токены, Jost и Source Serif 4, Dampf фоном, стекло. Он же потом становится хабом — это не одноразовый макет.

**Второй агент (GPT) проверяет движок вслепую.** Он получает только `docs/engine-contract.md` и команду `most probe --json`, исходников не видит. Пишет свои случаи в `tests/blackbox/cases.toml` и список свойств, которые должны выполняться. Каждое расхождение разбирается: ошибка движка, неясность контракта или неверное ожидание — и записывается в `docs/engine-review.md`.

## Global Constraints

- Windows и macOS; Python 3.12, uv, Node.js 24 для хаба. Платформенные интеграции ведутся с учётом решения в `2-decisions.md`. Ни одного имени модели, адреса и бэкенда в коде — всё в `config.toml`.
- Модели — только через OpenAI-совместимый API. `base_url` задаётся на профиль и может переопределяться на роль.
- Обучать можно всё, что успеваем обучить за разумный срок (решено владельцем 2026-12-09). Продукт работает с первой минуты без обученной части; обученное добавляется с весом 0, пока не проверено на наборе.
- Язык интерфейса, промптов и тестовых постов — английский.
- Снимки экрана на диск не пишутся. На профилях `remote-4090` и `cloud` — только тестовые снимки и публичные материалы.
- 4090: только SSH-туннель, без sudo, сервер на `127.0.0.1`, после работы остановить (3-architecture.md, раздел 5).
- PDF — только с текстовым слоем.
- Каталог данных — `%LOCALAPPDATA%\Most`, переопределяется `MOST_DATA_DIR` (тесты — во временной папке).
- Движок никогда не бросает исключение наружу: на любой вход возвращает решение с кодом причины.
- TDD: сначала тест, потом код. Коммит после каждой задачи — с разрешения владельца (спросить один раз в начале).
- Скачивания требуют «да» владельца: установщик Lemonade или llama.cpp, модель эмбеддингов (было: Qwen3-Embedding-4B GGUF Q8_0, ~4.28 ГБ; **с 2026-12-10 — EmbeddingGemma-300M Q8_0, 334 МБ**), 2–3 открытых учебника OpenStax.

## Что не блокирует старт

Вехи M0–M2 и UI-1 работают на этой машине: модель эмбеддингов маленькая и идёт на CPU. 4090 нужна с M3 (разметка) и M4 (VLM) — к этому моменту нужны её ОС и список установленного.

## Review Focus

1. **Библиотека из 1–4 разделов.** Медиана и «пик» вырождаются. Ожидание: правило пика пропускается, `z_min` выше на 1. Тест — в T2.4.
2. **Два материала про одно** (конспект и учебник): два раздела одинаково высоко. Ожидание: показ всё равно есть, выбирается раздел с большим весом, затем меньший порядковый номер. Тест — в T2.5.
3. **Сервер моделей упал посреди запроса.** Ожидание: `wait` с причиной `model_error`, без исключения. Тест — в T2.6.
4. **Очень длинный или мусорный текст поста** (10 000 символов, одни эмодзи, пустая строка). Ожидание: текст обрезается до `max_query_words`, пустой — `wait/no_text`. Тест — в T2.6.
5. **Пост на другом языке, чем библиотека.** Ожидание: не падает; словарь молчит, эмбеддинг решает. Случаи с тегом `lang` — в T2.8.

## Структура файлов

```
pyproject.toml  config.toml  .gitignore
data/neutral_posts.en.txt          300 нейтральных постов для фона
src/most/
  __main__.py                      CLI: check | ingest | search | probe | eval | serve
  config.py                        Profile, RoleCfg, EngineParams, load_config
  models/client.py                 ModelClient: embed, chat, stream_chat, describe_image
  models/fake.py                   FakeEmbedder, FakeVlm — для тестов без сервера
  store/db.py                      схема SQLite, миграции
  store/index.py                   VectorIndex: .npy по embed_model_id
  library/pdf.py                   текстовый слой, разделы
  library/chunk.py                 нарезка
  library/terms.py                 словарь и вес термина
  library/background.py            фон разделов
  library/graph.py                 рёбра схожести
  library/ingest.py                конвейер шагов 1–5
  library/markup.py                разметка в фоне (M3)
  engine/types.py                  Post, TermHit, SectionScore, RuleResult, Trace, Decision
  engine/snapshot.py               LibrarySnapshot — библиотека в памяти
  engine/retrieve.py               словарь + эмбеддинг → сходства
  engine/progress.py               веса активных разделов
  engine/score.py                  фон, пик, короткий текст, свидетельство, λ
  engine/recommend/base.py         протокол, вариант 0 (порог)
  engine/recommend/ppr.py, gp.py   варианты 2 и 5 (M5)
  engine/pipeline.py               Engine.evaluate
  eval/cases.py, eval/sessions.py  наборы и метрики
  api/app.py                       FastAPI: REST + WS, отдаёт сборку хаба
hub/                               Vite + React; сборка в hub/dist
tests/unit/  tests/golden/  tests/blackbox/
docs/engine-contract.md  docs/engine-review.md  docs/machine-check.md
```

---

## M0 · Каркас

### T0.1 Репозиторий и окружение
**Files:** `pyproject.toml`, `.gitignore`, `src/most/__init__.py`, `tests/conftest.py`
- [ ] `git init`; `.gitignore`: `.venv`, `node_modules`, `hub/dist`, `*.gguf`, `tests/golden/books/`, `.env`.
- [ ] Зависимости: `openai numpy pymupdf pyahocorasick wordfreq fastapi uvicorn httpx python-multipart`; dev: `pytest hypothesis`.
- [ ] Маркеры pytest: `model` (нужен сервер моделей), `slow`. По умолчанию `pytest` их пропускает.
- [ ] Фикстура `data_dir` (tmp + `MOST_DATA_DIR`). Проверка: `uv run pytest` — 0 тестов, без ошибок.

### T0.2 Конфиг
**Files:** `src/most/config.py`, `config.toml`, `tests/unit/test_config.py`
**Produces:**
```python
@dataclass(frozen=True)
class RoleCfg: model: str; base_url: str | None; timeout_s: float; doc_prefix: str = ""; query_prefix: str = ""
@dataclass(frozen=True)
class Profile: name: str; base_url: str; api_key: str; roles: dict[str, RoleCfg]   # embed, comment, setup, vlm
@dataclass(frozen=True)
class EngineParams:
    z_min: float = 2.5; delta: float = 1.5; lam: float = 0.0; tau_s: float = 180.0
    strong_term: float = 0.6; z_min_term: float = 1.5
    short_words: int = 8; short_bonus: float = 1.0
    w_mid: float = 0.5; w_min: float = 0.1
    sigma_floor: float = 0.02; max_query_words: int = 200; small_library: int = 5
@dataclass(frozen=True)
class Config: profile: Profile; engine: EngineParams
def load_config(path: Path | None = None, profile: str | None = None) -> Config
class ConfigError(Exception)
```
- [ ] Тесты: `MOST_PROFILE` переопределяет профиль; `base_url` роли перекрывает профильный; `api_key = "env:X"` без переменной → `ConfigError`; неизвестный профиль → `ConfigError`; `[engine]` без ключей даёт значения по умолчанию.
- [ ] Значения `EngineParams` — стартовые; итоговые подбирает `most eval sweep` (T2.8).

### T0.3 Клиент моделей и подделки
**Files:** `src/most/models/client.py`, `src/most/models/fake.py`, `tests/unit/test_models.py`
**Produces:**
```python
class Embedder(Protocol):
    model_id: str
    def embed_docs(self, texts: list[str], titles: list[str]) -> np.ndarray: ...   # (n, d) float32, нормированы
    def embed_query(self, text: str) -> np.ndarray: ...                            # (d,)
class ModelClient:   # реализует Embedder
    def __init__(self, profile: Profile, http_client=None)
    def chat(self, role: str, messages: list[dict], **kw) -> str
    def stream_chat(self, role: str, messages: list[dict]) -> Iterator[str]
    def check(self) -> dict[str, RoleStatus]
class ModelError(Exception)
class FakeEmbedder:  # dim=256, мешок слов через hashlib — одинаково между запусками
```
- [ ] Тесты подделки: один текст → один вектор между запусками; норма 1; тексты с общими словами ближе, чем без общих.
- [ ] Тесты клиента (httpx `MockTransport`): префиксы документа и запроса из `RoleCfg` попадают в запрос; таймаут и 5xx → `ModelError`; пачка из 100 текстов режется по 32.

### T0.4 Локальный сервер эмбеддингов
**Files:** `docs/machine-check.md`
- [x] С разрешения владельца поставить `llama.cpp`/Lemonade и модель эмбеддингов. Было: Qwen3-Embedding-4B GGUF, Q8_0/2560, `--embedding --pooling last`; **заменено 2026-12-10: EmbeddingGemma-300M Q8_0, 768** (`scripts/run-embeddinggemma-mac.sh`).
- [ ] `uv run python -m most check` печатает по ролям: доступна ли, размерность, мс на текст. Цифры — в `docs/machine-check.md`.

---

## M1 · Библиотека

### T1.1 Хранилище
**Files:** `src/most/store/db.py`, `tests/unit/test_db.py`
- [ ] Схема — 3-architecture.md, раздел 2. Дополнительно: `material.file_hash`, `material.status` (`loaded|structured|chunked|embedded|ready`), `section.markup` (`none|done`), таблица `job(id, kind, target_id, step, done, total, error)`.
- [ ] `open_db(path) -> sqlite3.Connection`; миграции по `PRAGMA user_version`; внешние ключи включены.
- [ ] Тесты: пустая база создаётся; повторное открытие ничего не ломает; удаление материала каскадно убирает разделы и фрагменты.

### T1.2 PDF: текстовый слой и разделы
**Files:** `src/most/library/pdf.py`, `tests/unit/test_pdf.py`, `tests/unit/pdf_factory.py`
**Produces:**
```python
@dataclass(frozen=True)
class SectionDraft: title: str; level: int; page_from: int; page_to: int; source: str   # toc|headings|pages
def check_text_layer(doc) -> tuple[bool, float]          # (ok, доля пустых страниц); пустая — меньше 50 символов; отказ при доле ≥ 0.30
def extract_sections(doc) -> list[SectionDraft]          # toc → заголовки по размеру шрифта → окна по 5 страниц
NO_TEXT_LAYER = "This PDF has no text layer. Run OCR on it first (e.g. OCRmyPDF) and upload again."
```
- [ ] `pdf_factory.py` собирает тестовые PDF через PyMuPDF: с оглавлением; без оглавления, но с крупными заголовками; сплошной текст; только картинки.
- [ ] Тесты: каждый вид даёт свой `source`; диапазоны страниц покрывают весь документ без дыр и пересечений на одном уровне; «только картинки» → `ok == False`; 2 пустые страницы из 20 → `ok == True`.

### T1.3 Нарезка
**Files:** `src/most/library/chunk.py`, `tests/unit/test_chunk.py`
**Produces:** `chunk_section(pages: list[tuple[int, str]], target: int = 350, overlap: int = 50) -> list[ChunkDraft]`, где `ChunkDraft(page: int, text: str, tokens: int)`.
- [ ] Решение: токены считаются как `слова × 1.3`, без токенизатора. Перенос слова в конце строки (`crypto-\ngraphy`) склеивается.
- [x] Текст раздела — от его заголовка до заголовка следующего, а не страницы целиком (P9, 2026-12-10): `layout.section_bounds` → `lines_within` → `page_texts` → `chunk_section`; так же режутся раздел, вернувшийся из служебных, термины книги и задачи. Старые библиотеки — `most rechunk`.
- [ ] Тесты: каждое слово раздела есть хотя бы в одном фрагменте; размер 100–450 токенов, кроме последнего; соседние фрагменты перекрываются; у фрагмента страница его первого слова; пустые страницы не дают фрагментов.

### T1.4 Индекс векторов
**Files:** `src/most/store/index.py`, `tests/unit/test_index.py`
**Produces:** `VectorIndex(root: Path, model_id: str)` с `save(name, arr)`, `load(name) -> np.ndarray`, `exists(name)`; имена: `chunks`, `sections`, `neutral`, `bg_mu`, `bg_sigma`. Папка — `index/<model_id>/`.
- [ ] Тесты: запись и чтение совпадают; другой `model_id` — другая папка, `exists` → `False`.

### T1.5 Словарь и вес термина
**Files:** `src/most/library/terms.py`, `tests/unit/test_terms.py`
**Produces:**
```python
def title_terms(title: str) -> list[str]                       # 1–3 слова подряд из заголовка, без стоп-слов
def term_weight(term: str, df: int, n_sections: int) -> float  # idf_norm × rarity, в [0, 1]
class Dictionary:
    @classmethod
    def build(cls, rows: list[tuple[str, int]]) -> "Dictionary"   # (термин, section_id)
    def find(self, text: str) -> list[TermHit]
```
- [ ] Формула: `idf_norm = log(n/df) / log(n)`; `rarity = clip((6 − zipf) / 4, 0, 1)`, `zipf` — из `wordfreq`, для словосочетания берётся самое редкое слово.
- [ ] Тесты: «cosine» в 12 из 40 разделов → вес < 0.35; «Parseval's theorem» в 1 из 40 → вес > 0.7; «sin» не находится внутри «single»; из пересекающихся совпадений остаётся самое длинное; регистр не важен; LaTeX и эмодзи не роняют поиск.

### T1.6 Фон разделов
**Files:** `src/most/library/background.py`, `data/neutral_posts.en.txt`, `tests/unit/test_background.py`
**Produces:** `neutral_matrix(embedder, index) -> np.ndarray` (кэш в индексе), `section_background(chunk_embs, chunk_section, neutral, sigma_floor) -> tuple[np.ndarray, np.ndarray]`.
- [ ] `neutral_posts.en.txt`: 300 коротких постов без учебных тем (еда, спорт, путешествия, питомцы, быт, мемы), по одному в строке.
- [ ] Для каждого нейтрального поста сходство раздела — максимум по его фрагментам; `mu`, `sigma` — среднее и разброс по 300 постам.
- [ ] Тесты: формы массивов; `sigma ≥ sigma_floor`; раздел из общих слов получает `mu` выше, чем раздел из редких.

### T1.7 Граф схожести
**Files:** `src/most/library/graph.py`, `tests/unit/test_graph.py`
**Produces:** `sim_edges(section_vecs: np.ndarray, k: int = 5, min_cos: float = 0.3) -> list[tuple[int, int, float]]`.
- [ ] Тесты: нет петель; пара хранится один раз; у вершины не больше `k` своих рёбер.

### T1.8 Конвейер загрузки
**Files:** `src/most/library/ingest.py`, `src/most/__main__.py`, `tests/unit/test_ingest.py`
**Produces:** `ingest_pdf(path, subject, db, embedder, index, on_progress=None) -> int`; CLI `most ingest <pdf> --subject NAME`, `most search "text" [-k 5]`.
- [ ] Шаги 1–5 из 3-architecture.md, раздел 3; после каждого обновляется `material.status`. Вектор раздела — среднее его фрагментов, нормированное.
- [ ] Тесты (FakeEmbedder): PDF из фабрики доходит до `ready`; повторная загрузка того же файла не создаёт дублей; обрыв после нарезки — следующий вызов продолжает с эмбеддингов; PDF из картинок отклоняется с текстом `NO_TEXT_LAYER`; смена `model_id` запускает переиндексацию.
- [ ] **Приёмка M1** (маркер `model`): настоящий открытый учебник загружен; `most search "public key encryption"` — нужная глава в первых трёх.

---

## M2 · Движок

### T2.1 Типы
**Files:** `src/most/engine/types.py`
```python
@dataclass(frozen=True)
class Post: text: str; topic: str = ""; formulas: tuple[str, ...] = (); kind: str = "other"; source: str = "manual"; dwell_s: float = 0.0; ts: float = 0.0
@dataclass(frozen=True)
class TermHit: term: str; section_id: int; weight: float; start: int; end: int
@dataclass(frozen=True)
class SectionScore: section_id: int; title: str; s: float; z: float; w: float; e: float; best_chunk_id: int; page: int; route: str   # embed|term|none
@dataclass(frozen=True)
class RuleResult: name: str; passed: bool; detail: str
@dataclass(frozen=True)
class Trace: query_text: str; term_hits: tuple[TermHit, ...]; top: tuple[SectionScore, ...]; median_z: float; peak: float; rules: tuple[RuleResult, ...]; params: EngineParams
@dataclass(frozen=True)
class Decision: action: str; reason: str; section_id: int | None; chunk_id: int | None; policy: str; prob: float; trace: Trace
```
Коды причин: `ok`, `no_text`, `no_library`, `model_error`, `below_background`, `no_peak`, `short_text`, `weak_term_only`, `all_closed`.

### T2.2 Снимок библиотеки и поиск
**Files:** `src/most/engine/snapshot.py`, `src/most/engine/retrieve.py`, `tests/unit/test_retrieve.py`
**Produces:**
```python
@dataclass(frozen=True)
class LibrarySnapshot: section_ids: np.ndarray; titles: tuple[str, ...]; order: np.ndarray; material_ids: np.ndarray; closed: np.ndarray; chunk_embs: np.ndarray; chunk_section_idx: np.ndarray; chunk_ids: np.ndarray; chunk_pages: np.ndarray; mu: np.ndarray; sigma: np.ndarray; edges: tuple; dictionary: Dictionary
def load_snapshot(db, index) -> LibrarySnapshot
@dataclass(frozen=True)
class Retrieval: query_text: str; s: np.ndarray; best_chunk: np.ndarray; term_hits: tuple[TermHit, ...]; n_words: int
def retrieve(post: Post, snap: LibrarySnapshot, embedder: Embedder, params: EngineParams) -> Retrieval
```
- [ ] `query_text` = `topic` + `text` + формулы, обрезанный до `max_query_words`. Словарь ищет по `text` и формулам.
- [ ] Тесты: `s[a]` равно максимуму косинуса по фрагментам раздела `a`; раздел без фрагментов получает `-inf`; `n_words` считает содержательные слова без стоп-слов.

### T2.3 Веса активных разделов
**Files:** `src/most/engine/progress.py`, `tests/unit/test_progress.py`
**Produces:** `ProgressState(current: int | None, picked: frozenset[int], todo_task_sections: frozenset[int], recent: frozenset[int])`; `active_weights(snap, state, params) -> np.ndarray`.
- [ ] Вес 1: текущий раздел и его соседи по порядку в том же материале, выбранные вручную, разделы с неотмеченными задачами. `w_mid`: читанные за 7 дней. Остальные — `w_min`. Закрытые — 0.
- [ ] Пустое состояние: вес 1 у первого раздела каждого материала, у остальных `w_mid`.
- [ ] Тесты — по одному на каждую строку правила, плюс «закрытый раздел всегда 0».

### T2.4 Оценка
**Files:** `src/most/engine/score.py`, `tests/unit/test_score.py`
**Produces:** `score(r: Retrieval, w: np.ndarray, snap, params, history: Sequence[tuple[float, dict[int, float]]] = (), now: float = 0.0) -> tuple[list[SectionScore], list[RuleResult], float, float]`
- [ ] Правила, по порядку:
  1. `z = (s − mu) / sigma`; `peak = z_best − median(z)` по незакрытым разделам.
  2. Путь `embed`: `z ≥ z_eff` и `peak ≥ delta`.
  3. Путь `term`: у раздела есть совпадение с весом ≥ `strong_term` и `z ≥ z_min_term`.
  4. `z_eff = z_min`; если `n_words < short_words`, то `z_eff += short_bonus`; если разделов меньше `small_library`, то правило пика пропускается и `z_eff += 1`.
  5. Раздел, не прошедший ни один путь: `e = 0`. Прошедший: `e = w · max(0, z − порог своего пути) + lam · Σ e_прошл · exp(−(now − t) / tau_s)`.
  6. Совпадения только со слабыми терминами и ни одного пути → причина `weak_term_only`.
- [ ] Тесты таблицей — по случаю на каждый код причины; граница `z == z_eff` проходит; `lam = 0` — история не влияет; `lam > 0` — старый пост добавляет меньше свежего; библиотека из 3 разделов не требует пика.

### T2.5 Рекомендатель: протокол и вариант 0
**Files:** `src/most/engine/recommend/base.py`, `tests/unit/test_recommend_base.py`
**Produces:** `Choice(action: str, section_idx: int | None, prob: float)`; `class Recommender(Protocol): name: str; def decide(self, scores: list[SectionScore], ctx: dict) -> Choice`; `ThresholdRecommender` (`name = "v0"`).
- [ ] Вариант 0: показать раздел с наибольшим `e`, если `e > 0`; иначе ждать. Ничья: больший `w`, затем меньший порядковый номер. `prob = 1.0`.
- [ ] Тесты: ничья разрешается как описано; два одинаково высоких раздела из разных материалов — показ есть.

### T2.6 Конвейер движка
**Files:** `src/most/engine/pipeline.py`, `src/most/__main__.py`, `tests/unit/test_pipeline.py`
**Produces:** `Engine(snap, embedder, recommender, params)`; `evaluate(post: Post, state: ProgressState, history=(), now=0.0) -> Decision`; `decision_to_json(d: Decision) -> dict`; CLI `most probe "text" [--topic T] [--at TITLE ...] [--json]`.
- [ ] Тесты: пустой текст и одни пробелы → `wait/no_text`; пустая библиотека → `wait/no_library`; эмбеддер бросает `ModelError` → `wait/model_error`; текст в 10 000 символов обрезается; `show` всегда несёт `section_id`, `chunk_id` и причину `ok`; JSON из CLI совпадает с `decision_to_json`.

### T2.7 Свойства движка
**Files:** `tests/unit/test_engine_invariants.py` (hypothesis, FakeEmbedder, случайные библиотеки и посты)
- [ ] `show` никогда не указывает на закрытый раздел или раздел не из библиотеки.
- [ ] `show` ⇒ `e > 0`, причина `ok`, в трассе нет непройденного обязательного правила.
- [ ] Один и тот же вход даёт один и тот же выход.
- [ ] Рост `z_min` никогда не превращает `wait` в `show`.
- [ ] Перестановка разделов в снимке не меняет выбранный раздел.
- [ ] При `lam = 0` история не меняет решение.
- [ ] Любая строка юникода на входе не вызывает исключения.
- [ ] У каждого `wait` причина — из списка кодов, и в трассе есть правило, которое её объясняет.

### T2.8 Набор случаев и подбор порогов
**Files:** `src/most/eval/cases.py`, `tests/golden/cases.toml`, `tests/golden/test_cases.py`
```toml
[[case]]
id = "rsa-meme-no-term"
post = "when you lose your private key and realize math doesn't forgive"
at = ["Public-Key Cryptography"]      # активные разделы, по заголовкам
expect = "Public-Key Cryptography"    # или "none"
tags = ["no_term"]                    # direct | no_term | trap | off_topic | formula | short | lang
```
- [ ] Не меньше 60 случаев на трёх предметах из открытых учебников: 20 `direct`, 10 `no_term`, 15 `trap`, 10 `off_topic`, 5 `formula`.
- [ ] `most eval cases` печатает hit@1, hit@3, долю ложных показов в целом и по тегу `trap`, и таблицу провалов с причинами.
- [ ] `most eval sweep` перебирает `z_min` и `delta` и печатает таблицу; значения по умолчанию в `config.toml` берутся из неё.
- [ ] **Приёмка M2:** ложных показов ≤ 10 % в целом и на ловушках; hit@3 на `direct` ≥ 80 %. Не выходит — причина разбирается по трассам, а не подгонкой порога под случай.

### T2.9 Контракт для второго агента
**Files:** `docs/engine-contract.md`, `docs/engine-review.md`, `tests/blackbox/cases.toml`, `tests/blackbox/test_blackbox.py`
- [ ] Контракт: типы, правила T2.3–T2.5 формулами, коды причин, параметры, схема JSON команды `most probe --json`, формат случаев.
- [ ] Второй агент пишет не меньше 40 своих случаев и список свойств. `test_blackbox.py` прогоняет их тем же раннером.
- [ ] Каждое расхождение — строка в `engine-review.md`: случай, что ожидалось, что вышло, вердикт (ошибка движка / неясный контракт / неверное ожидание), что исправлено.

---

## UI-1 · Стенд, первая версия

### TU1.1 API
**Files:** `src/most/api/app.py`, `tests/unit/test_api.py`
- `GET /health`, `GET /api/capabilities` → `{"vlm": "stub", "recommender": "v0", "comment": "stub", "markup": "stub", "live": "stub", "reader": "stub"}`
- `GET /api/library` — предметы → материалы → разделы со счётчиками и статусом
- `POST /api/materials` (файл, предмет) → `job_id`; `WS /ws` — прогресс задач
- `GET /api/sections/{id}` — фрагменты со страницами, термины с весами, фон
- `GET|PUT /api/state/active` — «где я сейчас»
- `GET|PUT /api/params` — `EngineParams`; `PUT` действует до перезапуска
- `POST /api/probe` `{text, topic?, formulas?, active?, params?}` → JSON решения
- [ ] Тесты (`TestClient`): `/api/probe` отдаёт тот же JSON, что CLI; загрузка доходит до `ready`, прогресс приходит по WS; отклонённый PDF возвращает `NO_TEXT_LAYER`.

### TU1.2 Каркас хаба
**Files:** `hub/` (Vite + React + TS)
- [x] Из набора Implace: `tokens.css`, ночные токены `kit.css`, шрифты, классы стекла, компоненты `Texture` (Dampf) и `Thinking`.
- [x] Каркас: навигация слева, Dampf фоном, стеклянные панели; в подвале — плашки заглушек из `/api/capabilities`.
- [x] `npm run build` → `hub/dist`; `most serve` отдаёт его на `http://127.0.0.1:8765`.

### TU1.3 Экраны
- [x] **Library.** Загрузка PDF с прогрессом по шагам; дерево материал → разделы; у раздела — фрагменты, термины с весами, `mu` и `sigma`; переключатель «I'm here».
- [x] **Probe.** Поле текста поста, необязательные тема и формулы, активные разделы. Результат:
  - решение словами: «Show: *раздел*, p. N» или «Wait: *причина*»;
  - список правил с отметкой «прошло / не прошло»;
  - таблица разделов: `s`, `z`, `w`, `e`, путь;
  - совпавшие термины подсвечены в тексте поста, с весами;
  - лучший фрагмент со страницей;
  - ползунки `z_min`, `delta`, `lam` с мгновенным пересчётом.

### Что потыкать владельцу после UI-1
Запуск: `cd hub && npm install && npm run build`, затем `uv run most serve` → http://127.0.0.1:8765.
1. Загрузить учебник: видны шаги, через минуты — дерево разделов.
2. Загрузить PDF-скан: понятный отказ.
3. Отметить «I'm here» на главе, вставить пост по её теме: «Show», и видно почему.
4. Вставить пост-ловушку (общее слово): «Wait» с причиной.
5. Убрать отметку и повторить пункт 3: видно, как изменился вес.
6. Подвигать `z_min`: видно, когда решение переворачивается.

**Заглушки на этой вехе:** понимание картинки, разметка терминов моделью, варианты 2 и 5, комментарий, живой цикл, ридер.

---

## Порядок вех (решено 2026-12-09)

M0 → M1 → M2 → T0.4 (сервер моделей, эмбеддинги) → UI-1 (+ ридер) → M4 → M6 → M3 → M8 → M5 → M9. Рекомендатели — последними: до них решает вариант 0 (порог). Цель на сегодня-завтра — движок, хаб с ридером и поиск крючка по скриншотам.

**Хаб по варианту B (сделано 2026-12-10).** Каркас, Library, Search, Reader на EmbedPDF, Probe — в виде варианта B (файл 2, «Вид хаба»). Затем переведён на финальный вариант: поиск — всплывающее окно (кнопка с лупой, Ctrl K), стекло `m-lvl` и `m-liq` с оранжево-бирюзовой линзой. `GET /api/search` — поиск фрагментов по смыслу (`src/most/library/search.py`). Ниже — как было в UI-1.

**Ридер в UI-1 (базовый).** pdf.js из npm (`pdfjs-dist`), экран Reader: открыть материал из библиотеки, листать, масштаб; `GET /api/materials/{id}/file` отдаёт PDF; «Open in reader» в Probe открывает страницу лучшего фрагмента и подсвечивает его текст. Без галочек задач и без событий позиции в ядро — это M7.

**M4 раньше M3.** Скриншот → режим (по процессу и заголовку окна; для набора — из имени файла или поля) → OCR локально (Windows OCR, слова с рамками) → блоки → элементы экрана (`Post` + рамка) → движок по каждому элементу → лучший элемент → решение на снимок. VLM подключается тем же интерфейсом (`items[]`), как только появится 4090. В Probe — загрузка скриншота: видны рамки элементов, их текст и оценки, выбранный элемент и решение. Набор снимков — с сетками YouTube и 2–3 постами Instagram/Telegram (файл 3, раздел 4, «Несколько постов на экране»).

## M4 · Глаза: скриншот → посты → движок (разбивка 2026-12-10, владелец ведёт)

Цель — полная «глазная» часть: живой кадр экрана → VLM (на 4090, решение владельца 2026-12-10) или запасной OCR → элементы экрана `items[]` с рамками → движок по каждому → решение на снимок. Кадры только в памяти (файл 2, «Скриншоты утилизируются»). Порядок — «сначала смысл»: ядро + тесты + CLI, потом Probe, потом живой цикл. Код — `src/most/screen/`.

| # | Задача | Что готово, когда |
|---|---|---|
| T4.1 | ✅ **Элементы экрана** (`screen/items.py`): `Box`, `ScreenItem` (`topic`, `text_seen`, `formulas`, `is_educational`, `kind`, `box`), `to_post()`; `parse_items(raw, width, height)` — JSON как есть, в ```-обёртке, список или `{"items": [...]}`; рамки обрезаются по краю снимка; пустые элементы отбрасываются; не JSON / не та схема → `ItemsError` | тесты на все формы ответа и на мусор |
| T4.2 | ✅ **VLM** (`screen/vlm.py`): `describe_screen(client, image, width, height)` — роль `vlm`, картинка `data:` URL в OpenAI-совместимом чате, промпт со схемой; один повтор с текстом ошибки; иначе `ModelError` | тесты на поддельном сервере: запрос с картинкой, повтор, отказ |
| T4.3 | ✅ **OCR** (`screen/ocr.py`): слова с рамками (Windows OCR, языки по очереди — #31); слова → строки → блоки по промежуткам и колонкам; стоп-лист интерфейса (Like, Reply, Subscribe, Share, «views», время); `refine_boxes` — рамка VLM уточняется строками OCR с тем же текстом | тесты на словах-заготовках (без Windows); живой OCR — тест, который пропускается не на Windows |
| T4.4 | ✅ **Кадр целиком** (`screen/analyze.py`): `analyze_frame(image, engine, state, …)` → элементы, источник (`vlm`/`ocr`), решение по экрану, время по шагам; VLM упала или не уложилась → OCR; кэш элементов по нормализованному тексту; поправка порога на число элементов (#26) — ручка с весом 0 | тесты на поддельных VLM и OCR; CLI `most screen <файл>` |
| T4.5 | ✅ **Probe со скриншотом**: `POST /api/probe/screen` (картинка не сохраняется) → элементы с рамками, решение каждого, выбранный; в хабе — бросить скриншот, рамки поверх картинки, оценки | тест API; хаб — тест разметки рамок |
| S10 | ✅ **Спайк: текст карточек из дерева доступности** (UI Automation) в Chrome/Edge на YouTube (главная, поиск, `/watch`) и Instagram: есть ли названия карточек, каналы и рамки; время холодного и повторного обхода, CPU и память браузера | сделано 2026-12-10: Edge — да, Chrome 158 — нет без изменения браузера; рамка содержимого в Chrome — да. Для Chrome остаются OCR/VLM; своё расширение — идея (файл 2) |
| T4.6 | (сделано 2026-12-11 в первом виде: вид экрана `live/kind.py`, триггер и очередь `live/trigger.py`, цикл `live/loop.py` (проверен на подделках), связка с Windows `live/windows.py` — окно впереди, адрес и рамка содержимого через UI Automation с кэшем на окно, кадр окна через `PrintWindow` с обрезкой по содержимому, хук колёсика и клавиш прокрутки; команда `most live [--seconds N] [--ocr-only]`, печатает «глаза открыты/закрыты» и решения. Дальше: живой прогон на лентах владельца, разбор в отдельном потоке, оверлей — M6) **Живой цикл** (`live/`, решение владельца 2026-12-10 «глаза знают приложение»): вид экрана по процессу, заголовку и адресу (видео / сетка / лента / чат); список известных лент (правится), остальное — глаза закрыты; рабочее окно — мгновенно отстать по событию (`SetWinEventHook` смены окна + смена адреса): захват стоп, очередь сброшена, подсказка убрана; кадр по рамке содержимого (без вкладок); триггер по виду: видео — задержка ~2 с, дальше раз в 10–15 с; сетка и лента — прокрутка + ~1 с тишины; хэш кадра; очередь на одно место, побеждает дольше задержанный пост; вопрос к VLM и якоря OCR по виду; кадр только в памяти; `most live` печатает решения | тесты: определение вида по адресам и процессам, отступление на рабочем окне, очередь и тишина на событиях-заготовках; живой прогон — вручную |
| T4.7 | **Набор скриншотов и метрики**: снимки публичных лент (`tests/golden/shots/private/`, вне git) + `labels.toml` (посты: текст, рамка, ожидаемый раздел или «нет»); `most eval screens` — найдены ли посты, рамка (IoU ≥ 0,5), верный раздел, ложные показы на сетках, время на снимок | раннер на наборе-заготовке; настоящий набор — руками |

**Сделано 2026-12-10: T4.1–T4.5** (`src/most/screen/`, `most screen <картинка>`, `POST /api/probe/screen`, блок «Screenshot» в Probe). Живая проверка на синтетической сетке YouTube 3×2: OCR 0,4–0,6 с на 1920×1080, ровно 6 карточек, интерфейс отброшен. Кэш элементов по тексту — в T4.6 (нужен там, где есть история кадров). Решение движка на поддельных эмбеддингах смысла не имеет — проверка качества только на настоящих векторах (4090).

Зависимости `mss`, `dxcam`, `winocr`, `Pillow` в окружении уже есть (спайки), но в `pyproject.toml` не записаны — записать к T4.6 с «да» владельца (для остальных это скачивание). VLM-модель и сервер на 4090 — с «да» владельца на скачивание и доступом по SSH.

## Очередь 2026-12-11 (владелец: «делай по обновлённой очереди»)

Повод: на настоящей сетке YouTube кадр разбирается 13 с, 94 % — VLM печатает ответ (замер, лукошко `vlm` в [test-results.md](test-results.md)). На демо-ноутбуке VLM на встроенной графике в разы медленнее, сетку целиком через VLM вживую не разобрать. Путь «вариант 2»: текст карточек из дерева доступности браузера, VLM — только для того, где текста нет (кадр шортса, мем, формула на картинке).

| # | Задача | Оценка | Статус |
|---|---|---|---|
| 1 | **Спайк Firefox:** текст и рамки карточек YouTube (и Instagram) из дерева доступности точечным запросом с кэшем; время, CPU и память Firefox. Решает, идём ли по варианту 2 | 20–30 мин | ✅ 2026-12-11: текст и полные названия карточек с рамками за 120–230 мс (спайк 10г), №62 |
| 2 | **#61** (рамки Qwen3-VL в 0–1000) + короткий промпт в `screen/vlm.py` + `qwen3-vl-8b-q4` в профиле `remote-4090` (Q4_K_M держит качество Q8 в 1,55 раза быстрее) | ~40 мин | ✅ `a938503`, живая проверка: рамки на своих карточках, VLM 3,7 с |
| 3 | **#50:** переключение роликов (watch, Shorts) начинает новое ожидание — адрес ролика входит в «тот же экран» | ~30 мин | ✅ `e92a926` |
| 4 | **Кнопка «пройдено» у главы** (владелец, 2026-12-11): в библиотеке и ридере, каждая глава отдельно, без каскада и без «книга прочитана», снимается обратно; API `PATCH /api/sections/{id}` со статусом, движок перечитывает снимок. Сейчас закрыть главу нельзя ничем — движок банит `status = 'done'`, но статус никто не ставит | ~1 ч | ✅ API `68689f9`; в библиотеке галочка Done вместо «I'm here» (владелец: «да, замени на Done») |
| 5 | **#26:** замер ложных показов на сетках на настоящих эмбеддингах (Qwen3-Embedding-4B); `grid_bonus` включаем, только если замер докажет пользу (владелец, 2026-12-11) | 30–45 мин | ✅ замер сделан, порог **выключен**: на выдуманных постах 0,25 давал 3/10 → 1/10, на настоящих названиях YouTube бытовых сеток с показом 0/16 и без него, зацепки те же — пользы нет (2026-12-11) |
| 6 | **Развилка по итогам п. 1:** дерево отдаёт текст → вариант 2 (`screen/tree.py` первым источником в `analyze_frame`) и лукошко VLM по вырезкам (4B против 8B Q4); не отдаёт → чистка мусора на 8B Q4 (поле для надписи на превью, вопрос под YouTube, пример в промпте) | часы | вариант 2 ✅ 2026-12-11: сетка YouTube в браузере — из дерева (карточка = ссылка на `/watch`, `/shorts/`), живой Firefox: 10 из 10 карточек, ~1,2 с вместо ~6 с, без VLM и OCR; `most live` снимает дерево вместе с кадром. Лукошко по вырезкам — не начато |
| 7 | **Ридер #52 + #30:** повторный переход в открытой книге, подсветка только на нужной странице | ~1 ч | ✅ 2026-12-11, проверено в хабе на FinalSkript; по ходу найдена и исправлена №70 — подсветка не находила ни одного фрагмента в книге с формулами (0 → 10 из 11) |
| 8 | **Тумблер «I'm here» в Probe:** после равных весов отметки «I'm here» на движок не влияют, а подпись тумблера обещает обратное. Владелец тумблер ещё не видел, согласия на изменение **пока не даёт** (2026-12-11) — показать и решить | — | ждёт владельца |
| 9 | **#62:** адрес и активный документ Firefox — по имени документа = заголовок окна; нужно для варианта 2 | ~30 мин | ✅ 2026-12-11: живой Firefox — главная `/`, а не `/watch`; адресная строка не понадобилась |

Под ковёр до конца хакатона — список из 19 пунктов. #24 — не ошибка (далёкие главы не дискриминируются, файл 2).

## Где остановились (2026-12-10, конец дня — владелец: «замри, отпиши всё в доки»)

**Сделано сегодня по глазам:** T4.1–T4.5 (элементы экрана, VLM, запасной OCR, кадр целиком, скриншот в Probe), часть T4.6 (вид экрана, триггер, очередь), S10 (дерево доступности: адрес и рамка содержимого — во всех трёх браузерах; текст карточек — только Edge), ревью #35–#43 исправлено, панели браузера на вставленных скриншотах отрезаются.

**#44 закоммичено 2026-12-11** (адрес с мусором вокруг, левая колонка YouTube по якорям, бренды «YouTube», короткие формы возраста). После правок Python-кода — **перезапускать `most serve`**.

**4090:** llama.cpp v1.1.1 с CUDA, Qwen3-Embedding-4B Q8_0 (**сменить на EmbeddingGemma-300M Q8_0** — решение владельца, профили `remote-4090*` уже на ней) и Qwen3-VL-8B Q8_0 + mmproj проверены (порты 18307 / 18306, ключ — у владельца в `COGITO_4090_KEY`); серверы по умолчанию выключены, гаснут через 20 мин простоя. Для разметки готовы и проверены gpt-oss-20b (MXFP4, пик 12,4 ГБ, ~250 ток/с) и Qwen4-35B-A3B (UD-IQ4_XS, пик 20,4 ГБ, ~150 ток/с), порт 18308 → 13308, профили `remote-4090-gptoss`, `remote-4090-qwen35`; Qwen3.8-27B (UD-Q4_K_M, пик 18,1 ГБ, ~175 ток/с на 4 запроса) тоже готова. Лукошко разметки (`scripts/bench_markup.py` на трёх моделях) — по «да» владельца, отсюда через туннель (порт 13308). ~~Эмбеддинги на 4090 остаются Qwen3-Embedding-4B: Паша Gemma только проверяет (владелец).~~ Заменено владельцем позже: эмбеддинги библиотеки — EmbeddingGemma-300M везде (файл 2).

**Ждёт владельца:** «да» на SSH-туннель отсюда (`-L 13307:127.0.0.1:18307 -L 13306:127.0.0.1:18306 -L 13308:127.0.0.1:18308`) и запуск серверов; «да» на зависимости живого цикла (`mss`, `dxcam`, `winocr`, Pillow, `uiautomation`) в `pyproject.toml`; скрипты и учебники для большой разметки.

**Дальше по порядку:** закоммитить #60 → туннель и настоящая VLM в Probe на скриншотах владельца → лукошко разметки (`scripts/bench_markup.py` на 27B, gpt-oss, 35B) → T4.6 (захват окна, хуки, сборка цикла) → T4.7 (набор и метрики).

## Большая разметка на 4090 и перенос библиотеки (владелец, 2026-12-10)

1. **Собрать внушительную библиотеку:** наши скрипты (конспекты) и учебники — **учебники даёт владелец сам**, мы ничего не скачиваем.
2. **Загрузить и разметить на 4090:** эмбеддинги — EmbeddingGemma-300M Q8_0 (владелец, 2026-12-10; та же модель и префиксы, что в профиле `mac-m2-library`, иначе векторы несравнимы — `config.toml`, профиль `remote-4090`); разметка — Qwen3.8-27B (основная). **Эксперимент:** та же разметка на 35B (Qwen4-35B-A3B) — только ради сравнения качества, в лукошко она не возвращается.
3. **Забрать готовое** экспортом (`most export`) и **импортировать** сюда и на ноутбук для показа (`most import` или кнопка Import).

Разметка (пересказы, термины, темы, навыки, связи) — это текст в базе: какой моделью она сделана, для переноса и для движка неважно, сравнивать модели можно разметкой одной и той же книги. Эмбеддинги от модели зависят: на целевой машине должна быть та же модель эмбеддингов, иначе векторы пересчитываются там.

## M8 · Комментарий на 4090 (владелец, 2026-12-11)

> Каждая задача — TDD: сначала падающий тест, потом код. После правок Python — перезапустить `most serve`.

**Цель.** Рядом с найденным крючком — 1–2 предложения от модели: чем пост связан с разделом и что в этом разделе становится понятно (пример — `docs/1-product.md`, шаг 3 механики).

**Как устроено.** Решение «показать» приходит как сейчас, и панель появляется сразу с цитатой из раздела. Следом расширение (и стенд Probe) отдельно спрашивает `POST /api/comment`. Пришёл комментарий — он заменяет цитату. Нет роли, туннель лежит, таймаут, пустой ответ — цитата остаётся. Промпт, чистку ответа и кэш держит новый модуль `src/most/engine/comment.py`. Роль `comment` описывается в профилях; хаб честно говорит `comment: real | offline | stub`.

**Модель.** Qwen4-35B-A3B на 4090, тот же сервер, что у роли `setup` (13308), без размышлений. При 4 слотах сервера комментарий во время разметки ждёт своей очереди. Свободные слоты отвечают примерно за 1–2 с (оценка: ~2K токенов промпта и ~50 токенов ответа при ~150 ток/с); проверить замером в TC.6.

### Global Constraints

- Промпт — по файлу 3, раздел 5: постоянная часть идёт первой (кэш префикса на сервере). Затем текст поста, путь раздела, его сводка из разметки и фрагмент, на который пал выбор движка; всего не больше 6000 байт. Инструкция: «1–2 sentences, English, refer only to the given excerpts».
- Номер страницы и раздела модель не пишет: они берутся из данных и уже стоят в крошках панели.
- Роль `comment`: `model = "qwen4-35b-a3b"`, `thinking = false`, `max_tokens = 120`, `timeout_s = 8`.
- Приватность: текст поста из ленты владельца уходит на 4090 по тем же правилам, что кадры для VLM (файл 2, 2026-12-10): сервер с ключом, без логов запросов. Кэш комментариев живёт только в памяти, на диск не пишется. В лог `most serve` текст поста и комментарий не попадают.
- Продукт полезен с первой минуты: без роли `comment` или без туннеля всё работает как сейчас, с цитатой.
- Заглушки видны: `capabilities.comment = "real"` только если сервер роли отвечает с её моделью.

### Review Focus

1. Туннель упал посреди демо: запрос ждёт не дольше `timeout_s`, панель остаётся с цитатой, в консоли страницы нет ошибок.
2. Модель вернула пустоту, `<think>`, кавычки, Markdown или три абзаца. После чистки остаётся не больше 2 предложений и 280 символов, без обёрток; пусто после чистки — цитата.
3. Панель закрыли (Esc, «Not now», 10 с) раньше, чем пришёл комментарий: ответ отбрасывается, поверх страницы ничего не рисуется.
4. Пост английский, фрагмент немецкий (FinalSkript): комментарий по-английски.
5. Тот же пост показан второй раз: ответ из кэша, модель не вызывается.

### TC.1 Ключ у роли и роль `comment` в профилях

**Files:** `src/most/config.py`, `src/most/models/client.py`, `config.toml`, `tests/unit/test_config.py`, `tests/unit/test_models.py`.

**Interfaces.** Produces: `RoleCfg.api_key: str | None`. `None` означает ключ профиля; `env:NAME` раскрывается так же, как у профиля. `ModelClient` (`_post`, `stream_chat`, `probe`) шлёт ключ роли.

**Зачем.** У `demo-local` эмбеддинги свои (ключ `none`), а комментарий идёт через туннель с ключом. Крючки работают без сети, комментарий появляется, когда туннель поднят.

- [ ] Тест `test_role_api_key_overrides_profile`: профиль с ключом `none`, роль `comment` с `api_key = "env:X"`, `X=abc`. Через `httpx.MockTransport`: у запроса `comment` заголовок `Bearer abc`, у `embed` — `Bearer none`. Падает.
- [ ] Тест `test_role_key_env_missing_keeps_profile`: переменной нет — профиль `demo-local` читается (сейчас `_resolve_key` бросает `ConfigError`), роль `comment` отвечает `offline` с причиной «COGITO_4090_KEY is not set», эмбеддинги работают. Падает.
- [ ] Поле и чтение ключа; тесты проходят. Весь `pytest` зелёный.
- [ ] `config.toml`: `[profiles.remote-4090-qwen35.roles.comment]` и `[profiles.demo-local.roles.comment]` с `base_url = "http://127.0.0.1:13308/v1"`; у `demo-local` — `api_key = "env:COGITO_4090_KEY"`. Тест конфига: обе роли читаются, модель `qwen4-35b-a3b`, `thinking = false`.
- [ ] Коммит.

### TC.2 `engine/comment.py`: промпт, чистка, кэш

**Files:** создать `src/most/engine/comment.py`, `tests/unit/test_comment.py`.

**Interfaces.** Produces:
- `comment_prompt(post: str, path: str, summary: str, excerpt: str, max_bytes: int = 6000) -> list[dict]`: system — постоянный текст, user — данные.
- `clean_comment(text: str, max_chars: int = 280) -> str`: пустая строка, если показывать нечего.
- `Comment(text: str, source: Literal["model", "none"], reason: str, ms: int)`.
- `Commenter(client: ModelClient | None, size: int = 256)` с методом `.comment(post: str, path: str, summary: str, excerpt: str, key: tuple) -> Comment`. Кэш — LRU по `key = (section_id, chunk_id, sha1(post))`, только в памяти.

Тесты (сначала все падают):
- [ ] `test_system_message_is_constant`: у двух разных постов `messages[0]` одинаковый.
- [ ] `test_prompt_holds_post_path_summary_excerpt`, `test_prompt_cut_to_max_bytes`: огромный фрагмент режется, пост и путь остаются целиком.
- [ ] `test_clean_strips_think_quotes_markdown`, `test_clean_keeps_two_sentences`, `test_clean_empty_gives_empty`.
- [ ] `test_commenter_caches`: тот же ключ — один вызов модели (поддельный клиент считает вызовы).
- [ ] `test_commenter_model_error_gives_none`: `ModelError` превращается в `source = "none"` с причиной; `test_commenter_without_role`: клиента нет — `"none"`, `"no comment role"`.
- [ ] Код; тесты проходят; весь `pytest` зелёный; коммит.

### TC.3 `POST /api/comment` и честная плашка

**Files:** `src/most/api/app.py`, `tests/unit/test_api.py`.

**Interfaces.** Consumes: `Commenter`, `ModelClient.serves("comment")`. Produces: `POST /api/comment {text, section_id, chunk_id}` → `{text, source, reason, ms}`. Неизвестный раздел — 404, пустой текст — 422. Путь, сводка и фрагмент берутся из базы. `capabilities.comment`: `"stub"` — роли нет, `"real"` — сервер отвечает с моделью роли, `"offline"` — не отвечает.

- [ ] Тесты: `test_comment_endpoint_with_model` (MockTransport с ответом чата) → `source = "model"`; `test_comment_endpoint_without_role` → `"none"`; `test_capabilities_comment_stub_without_role`. Падают.
- [ ] Код; тесты и весь `pytest` зелёные; коммит.

### TC.4 Комментарий в оверлее расширения

**Files:** `extension/chrome/background.js`, `extension/chrome/content.js`, `extension/chrome/cards.js`, `extension/chrome/background.test.js`, `extension/chrome/cards.test.js`.

**Interfaces.** Consumes: `/api/comment` (TC.3). Produces: сообщение фона `{type: "comment", text, section_id, chunk_id}` → ответ `/api/comment` или `{error}`; функция `panelBody(quote: string, reply) -> {text, isComment}` в `cards.js`.

- [ ] Тесты: фон шлёт `POST /api/comment` с этим телом, ошибку сети возвращает как `{error}`; `panelBody`: комментарий при `source = "model"` и непустом тексте, иначе цитата в кавычках. Падают.
- [ ] Код. `content.js` после `show(card)` отправляет запрос; ответ рисуется, только если `overlay === mine` (Review Focus, п. 3). Тесты `node --test` зелёные; коммит. Сказать Паше, что расширение поменялось.
- [ ] Руками на YouTube: с поднятым туннелем комментарий приходит, без туннеля остаётся цитата.

### TC.5 Комментарий на стенде Probe

**Files:** `hub/src/lib/api.ts`, `hub/src/screens/Probe.tsx`, тест рядом.

- [ ] Тест vitest: ответ с `source = "model"` — показан комментарий; `"none"` — показана причина и плашка `stub`/`offline`. Падает.
- [ ] Код: после ответа probe с разделом — `api.comment(...)`, блок Comment под цитатой. `tsc` и vitest зелёные; `npx vite build --emptyOutDir=false`; коммит.

**Статус 2026-12-11:** TC.1–TC.4 сделаны (`1a3117f` и следующий коммит), живая проверка на трёх постах — `docs/test-results.md`, «Комментарий на 4090». TC.5 (Probe) и TC.6 (замер на наборе) не начаты.

### TC.6 Проверка на настоящих данных

- [ ] `scripts/eval_comments.py`: случаи набора (`tests/golden/cases.toml`, публичные посты) с решением «показать» → комментарий и время. В `docs/test-results.md` — медиана и 90-й процентиль времени, доля пустых и упавших, 10 примеров владельцу на глаз. Прогон на 4090 через туннель; посты из ленты владельца в отчёт не попадают.

### Мои решения в этом плане (владелец проверяет)

- **Без потока в первой версии.** Файл 3 говорит «потоком», но на 4090 ответ из 1–2 предложений приходит целиком за ~1–2 с, а поток через сообщения расширения требует порта `chrome.runtime.connect`. Поток нужен на NPU (M9). Цена ошибки: если 4090 под разметкой отвечает дольше 5 с, панель долго висит с цитатой.
- **Цитата вместо шаблона «This is about {term}…»** на таймауте: цитата — настоящий текст книги, и панель уже показывает её. Цена ошибки: нет.
- **Сводка раздела и один фрагмент вместо 3 лучших фрагментов:** не нужен лишний запрос эмбеддинга, и сводка из разметки короче и точнее. Цена ошибки: если модель путает, о чём раздел, добавляем ещё два фрагмента.
- **Ключ у роли, комментарий в `demo-local` через туннель:** крючки на демо не зависят от сети. Цена ошибки: нет.

**Не входит:** подготовка заранее (порог подготовки ниже порога показа), «застрял», смена предмета — остаток M8.

## Дальше — вехи без разбивки на задачи

Каждая разворачивается в задачи того же вида, когда до неё доходит очередь.

| Веха | Смысл | Стенд после неё | Нужно |
|---|---|---|---|
| **M3** Разметка и прогресс | `library/markup.py`: JSON по схеме, один повтор, фоновая очередь, сначала активные разделы; обогащение словаря, векторов, графа и фона; задачи в листках (правило по заголовкам, иначе модель); `ProgressState` из базы | **UI-2:** ход разметки по разделам, правка терминов, вайб, список задач с галочками | 4090 |
| **M4** Понимание поста и сессии | `describe_image` → элементы экрана `items[]` по схеме (рамка в пикселях), повтор, запасной путь через OCR; OCR со словами и рамками, уточнение рамки элемента по строкам OCR; слой экрана: движок оценивает элементы пачкой (один пакетный запрос эмбеддингов, одно матричное умножение), побеждает наибольшее свидетельство, кэш элементов по тексту; нарезка экрана на карточки по пустым полосам и батч вырезок в VLM — если спайк 8 покажет выигрыш; формат сессий, раннер, метрики: точность, ловушки, ложные показы на снимках с несколькими элементами, выбран ли нужный элемент, плотность крючков, время до крючка | **UI-3:** в Probe можно бросить скриншот — видно описание, рамки поверх картинки и решение; экран Sessions с метриками по профилям | 4090 |
| **Спайки риска** | Одноразовые скрипты: оверлей (исключён из захвата, DPI, фокус, Ctrl+W / свернуть), Qt + pywebview в двух процессах, pdf.js на 300+ страницах, хук ввода в Chrome и Telegram, пауза через SMTC | — | начать сразу после UI-1 |
| **M5** Рекомендатели и журнал | Журнал событий; вариант 2 (PageRank); вариант 5 (GP-Thompson, линейное ядро и ядро по эмбеддингам); монетка и теневое решение; импорт синтетического журнала; интервал между показами; предел 1500 событий | **UI-4:** Journal (просмотр, удаление, метрики по вариантам), Graph, в Probe — решения обоих вариантов рядом | синтетика владельца |
| **M6** Живой цикл | Захват, хук ввода → новый пост, режим по окну и заголовку, очередь с победой самого долгого поста, таймер запасной подсказки, оверлей PySide6 и одна кнопка, трей | **UI-5:** экран Live — режим и последние посты с трассами; настройки | спайки |
| **M7** Ридер | EmbedPDF в «голом» режиме со своим интерфейсом (ночь по умолчанию, кнопка «день»), Markdown, события позиции, переход к фрагменту с подсветкой, галочки задач | Ридер и есть оболочка | спайк ридера |
| **M8** Комментарий и остальное | Комментарий LLM потоком, подготовка заранее, «застрял», смена предмета | Комментарий в Probe и в оверлее | — |
| **M9** Перенос на NPU | Профиль `npu`, переиндексация, прогон сессий, проверка порогов | Sessions: сравнение профилей | ноутбук |

## Лукошко моделей (решено владельцем 2026-12-10)

Набрать по каждой роли несколько моделей-кандидатов и проверить их на одинаковых данных, а не брать по памяти. Повод: в списке FastFlowLM (79 моделей, [huggingface.co/FastFlowLM/models](https://huggingface.co/FastFlowLM/models), прочитано 2026-12-10) есть то, чего нет в таблице ролей файла 3: Gemma 4 (E2B, E4B, 12B), Qwen3.5 (0.8–9B), MiniCPM-V-4.7 и MiniCPM-OCR, а Gemma 3 тоже есть под NPU — довод «Qwen3, потому что есть для NPU» больше не решающий.

**Где и как.** На 4090 через SSH-туннель (файл 3, раздел 5): `llama-server` на `127.0.0.1`, веса GGUF в `~/most-hackathon/`, `nvidia-smi` перед запуском, остановка после. Одна модель на роль за раз, если не хватает памяти. На 4090 меряем **качество**; скорость там — верхняя граница, скорость демо мерится на ноутбуке (M9) теми же моделями в сборке FastFlowLM. Поэтому в лукошко для демо-ролей идут только модели, у которых есть NPU- или iGPU-сборка; остальные — только как «потолок» для сравнения.

**Кандидаты** (имена — как в списке FastFlowLM; GGUF-версии для 4090 — с Hugging Face):

| Роль | Кандидаты | Сейчас в файле 3 |
|---|---|---|
| `embed` | EmbeddingGemma-300M (768 и укороченные 256 чисел) — **выбрана владельцем 2026-12-10**, замеры в `docs/test-results.md` | EmbeddingGemma |
| `vlm` | Qwen3-VL-4B (есть под NPU), Qwen3-VL-8B (потолок, только 4090), Gemma4-E4B (если понимает картинки — проверить по карточке), MiniCPM-V-4.7-1B, Qwen2.5-VL-3B; MiniCPM-OCR-1.0 — как замена OCR | Qwen3-VL 8B / 4B |
| `comment` | Qwen3-1.7B, Qwen3.5-2B, Gemma4-E2B, Gemma3-1B, Gemma3-4B, LFM2.5-1.2B | Qwen3 1.7B |
| `setup` | **Qwen3.8-27B** — базовая: на ней Паша уже размечает (ветка `feat/library-embedding`), остальных меряем против неё; gpt-oss-20b (Паша мерил на Mac 16 ГБ, переизмерить на 24 ГБ), Gemma4-12B, Qwen3.5-9B | 8B / 20B с рассуждением |

**Без моделей крупнее 27B (владелец, 2026-12-10):** Qwen4-35B-A3B убрана из лукошка — 35B для нас уже много: на демо-ноутбуке и на Mac 16 ГБ её не запустить, а «потолок» только на 4090 ничего не решает.

Перед скачиванием по каждой модели читаем карточку: лицензия (Gemma Terms, Apache-2.0…), закрыт ли репозиторий (тогда условия принимает владелец сам), размер файла, умеет ли картинки и рамки. Скачивание — только с «да» владельца, со списком файлов и размеров; проигравшие после теста удаляются с 4090.

**Данные — только публичные и тестовые** (личное на общую 4090 не уходит):
- учебники OpenStax (2–3 предмета) — для `embed`, `setup`, `comment`;
- набор снимков экрана с публичными лентами: сетка YouTube 6–12 карточек, 2–3 поста Instagram/Telegram, 20–30 снимков; по каждому вручную — список постов, их текст и рамки (это же набор сессий M4);
- нейтральные посты (`data/neutral_posts.en.txt`) и проверочные случаи движка.

**Чем меряем:**

| Роль | Метрики |
|---|---|
| `embed` | на наборе сессий: верный раздел первым (hit@1), ложные показы на нейтральных постах, насколько крючки отделяются от фона по `z`; время на пакет постов |
| `vlm` | найдено постов из размеченных (полнота), рамка совпала (IoU ≥ 0,5), точность текста (доля ошибочных символов), доля валидного JSON `items[]`, время на снимок, видеопамять |
| `comment` | только по данным фрагментам (без выдумок), 1–2 предложения, английский; время до первого слова; владелец вслепую выбирает лучший из пар на 20 крючках |
| `setup` | термины против ручных на 5 разделах (точность и полнота), доля валидного JSON, время на раздел |

**Порядок:** `embed` (без него ничего не проверить на смысл) → `vlm` → `comment` → `setup`. Каждая роль — отдельный скрипт `most bench <роль>` с выводом таблицы; результаты — в [docs/test-results.md](test-results.md) (модель, квантование, метрики, дата), найденные ошибки — в [docs/bugs.md](bugs.md), победитель — в таблицу ролей файла 3 с датой.

## M3. Приёмка и предложение по интеграции разметки

### Набор для приёмки

- [markup_cases.toml](../tests/golden/library/markup_cases.toml) содержит четыре синтетических раздела и двухстраничный листок. Для каждого раздела заданы факты для summary, ключевые понятия и ожидаемые пререквизиты. Понятия можно выразить синонимами. Вывод модели сверяем с исходным текстом.
- Команда `uv run python tests/golden/library/markup_fixture.py .venv/markup-acceptance` создаёт два PDF. Загружаем их в отдельную тестовую библиотеку через `most ingest` с профилем `fake`. Для каждого из четырёх разделов запускаем `uv run python -m most.library.markup_preview --db PATH_TO_TEST_DB --section SECTION_ID --profile mac-m2-library` на машине с сервером `setup`.
- Листок должен дать `Problem 1` и перенесённый `Exercise 2.1` на первой странице и `Problem 2` на второй. Рамка упражнения охватывает обе строки заголовка; упоминания `Problem 2` внутри текста не создают отдельных задач. Эти проверки и загрузка всех разделов уже выполняются без сервера модели.
- Сквозной офлайн-прогон — `uv run pytest tests/unit/test_markup_pdf_pipeline.py`. Он загружает оба PDF через API, читает фрагмент и позицию для ридера, проверяет поиск с `fake` и извлекает задачи из PDF, отданного API. Ответы `setup` подставляются на уровне HTTP. После двух битых ответов одного раздела остальные доходят до результата; явный повтор обрабатывает один упавший раздел.

**Лист приёмки Qwen**

Записать коммит, модель и квантование, а также имя тестовой базы. Время считать от первого запроса до результата раздела с учётом корректирующего запроса; в графе «Повторы» указать число дополнительных вызовов. Приложить фактический JSON и сверить описание, термины и пререквизиты с `markup_cases.toml`.

| Раздел | Файл фактического JSON | Время, мс | Повторы | Ошибки или итог |
|---|---|---:|---:|---|
| Determinants | — | — | — | — |
| Eigenvalues and Eigenvectors | — | — | — | — |
| Diagonalization | — | — | — | — |
| Orthogonal Projection | — | — | — | — |

### SQLite V2 · предложение на согласование

| Данные | Что есть в V1 | Что предлагается в V2 |
|---|---|---|
| Раздел | `section.summary`, `section.markup` | Добавить `markup_model_id`, `markup_prompt_version`, `markup_updated_at` и `markup_error`. `markup=done` обозначает сохранённый результат; состояние текущей попытки хранится в очереди. |
| Темы и навыки | Нет таблиц | Добавить `section_topic(section_id, topic)`, `skill(id, name)` и `section_skill(section_id, skill_id, q)`. Уникальность тем и связей по составному ключу; `q` заполняет только реализация, которая рассчитывает этот вес. |
| Вопросы | `subject.plan_text`, `subject.vibe` | Добавить `subject_question(id, subject_id, question, answer, status)`. При повторной разметке переносить ответы на совпавшие вопросы. |
| Термины и связи | `term.source`, `edge_sim.kind` | Добавить исходный ключ термина для сопоставления при повторе. Правка термина или веса сохраняет исходный ключ и ставит `source=user`. Заменять можно автоматически созданные термины и связи `prereq` / `same_method`. |
| Задачи | `task` уже хранит страницу, рамку, статус, источник отметки и время выполнения | Добавить ключ импорта задачи с уникальностью в пределах материала. Предлагаемый ключ — страница, нормализованный заголовок и номер его появления на странице. При повторном импорте обновлять координаты, сохраняя ID, статус и пользовательскую отметку. |
| Очередь | `job` уже хранит общий прогресс | Для `kind=markup` цель — материал. Добавить `markup_job_section(job_id, section_id, state, attempts, error)` с составным ключом. Статусы элементов позволяют вычислять ошибки и восстанавливать работу после перезапуска. |

Предлагаемые тесты миграции: открыть реальную V1 с существующими разделами, терминами, задачами и отметками; проверить V2 и повторное открытие; проверить откат при сбое в середине миграции и каскад при удалении материала. При записи одного раздела итоговая разметка и статус очереди сохраняются вместе. Повторный запуск проверяем на сохранение ручного названия термина, его веса и галочки, а также на отсутствие дубликатов.

В `tests/unit/test_markup_migration_contract.py` проверяются переход V1 → V2 и сохранность разметки, ручной правки и выполненной задачи после двух открытий базы. Блок `remarkup` в наборе содержит два валидных ответа, конфликт с вручную переименованным термином, галочку и ожидаемый итог для интеграционного теста записи.

### Согласование Паши (2026-12-10)

V2 принимается в предложенном виде с уточнениями ниже. Анар может начинать миграцию.

1. **Векторы summary в SQLite не хранятся.** Запись разметки кладёт `section.summary` и `markup='done'` одной транзакцией с состоянием в `markup_job_section`. Векторы ведёт индекс: `index/<embed_model_id>/summaries.npy`, `summary_ids.npy`, `summary_digests.npy`.
2. **Стык с векторами — `ingest.refresh_library(db, embedder, index)`**. Вызывать после пачки разметки и при старте приложения. `True` — перезагрузить снимок `Runtime`. `False` — embed-сервер недоступен (на Mac 16 GB он выключен, пока работает `setup`), библиотека не тронута; вызвать снова, когда сервер поднят. Разметка из-за этого не падает и не ждёт.
3. `markup_model_id` — значение `model` роли `setup` из профиля (сейчас `qwen3.8-27b-ud-iq3_xxs`). `markup_prompt_version` — константа в `markup.py`, повышается при любом изменении промпта или схемы.
4. **`edge_sim`.** `embed` пересобирает только `rebuild_library`. `prereq` и `same_method` пишет только разметка; при повторной разметке раздела она заменяет только свои рёбра этого раздела. Направление: `a` — размечаемый раздел, `b` — раздел из `prereq_titles` / `same_method_titles`, вес 1.0. Удалить рёбра разметки `rebuild_library` не может: проверено тестом.
5. **`term.source`.** `title` пересобирает `rebuild_library`, `model` пишет разметка, `book` пишет `book_terms.save_book_terms` при загрузке PDF, смене `section.kind` и в `most book-terms` (2026-12-10), `user` не трогает никто. Колонка исходного ключа — `term.origin`: автоматический текст термина в нижнем регистре, у правки `user` сохраняется. После V2 Паша меняет `rebuild_library`: не вставлять `title`-термин, если у раздела есть `user`-термин с тем же `origin`; иначе исправленный заголовочный термин вернётся дублем.
6. **Файлы.** Анар: `store/db.py` (V2), модуль записи разметки, `markup_jobs.py`, `api/app.py`, хаб. Паша: `library/ingest.py`, `models/client.py`, `config.toml`. `ingest_pdf` не вызывает роль `setup`; очередь разметки создаёт слой API после `ready`, поэтому `ingest.py` для неё не меняется.
7. **Задача на странице с несколькими разделами:** `task.section_id` — раздел, чей текст стоит на месте задачи (границы разделов по заголовкам, `library/layout.py`, P9 2026-12-10): задача над заголовком на общей странице — предыдущему разделу. Без места на странице — последний по `ord` раздел с `page_from <= task.page`.
8. **Смена `embed_model_id`** разметку не повторяет. `ingest_pdf` и `refresh_library` на новом индексе переэмбеддят summary сами.
9. **Служебные разделы** (Index, Contents, Chapter Review… — `pdf.is_service_title`) фрагментов не имеют, поэтому очередь разметки их пропускает: в работу идут только разделы с фрагментами. В V2 добавить `section.kind` (`content` | `service`), по умолчанию по правилу, с правкой из хаба. Когда колонка появится, `ingest.py` читает её вместо правила. **Сделано в V3 (2026-12-10, A2):** `ingest.is_service(kind, title)`, `ingest.set_section_kind(...)`, `PATCH /api/sections/{id}` с `{"kind": "content" | "service" | null}`; `GET` раздела и `/api/library` отдают `kind` и `service`; в хабе — выбор «Section kind» в карточке раздела.
10. **Ускорение разметки (2026-12-10, замеры — `docs/reviews/2026-12-10-markup-speed-bench.md`).** Подход 1 — порядок очереди из `ProgressState` перед каждым разделом (`library/markup_priority.py`, `run_markup_job(prioritize=...)`), сделано. Подход 2 — без размышлений, сделано (P2). Подход 3 — термины книги без модели (`library/book_terms.py`, источник `book`), сделано. Подход 4 — несколько разделов сразу: `run_markup_job(workers=N)`, поле роли `parallel` (на Mac 4), сервер — `MOST_SETUP_PARALLEL`, `MOST_SETUP_CTX`, `MOST_SETUP_KV_TYPE` (по умолчанию 4 слота × 4K, q8_0), сделано. Подход 5 — gpt-oss-20b: профиль `mac-m2-gpt-oss` (`reasoning_effort = low`, `json_output = true`), `scripts/run-gpt-oss-setup-mac.sh` (`MOST_SETUP_CPU_MOE=4` на 16 GB); выбор модели — за владельцем и Тимуром. Дальше по качеству (находки замера): резать фрагменты по положению заголовка, а не по страницам (у 80 % разделов OpenStax начало — чужой текст), и давать модели «скелет» раздела с терминами книги вместо первых 2 KB.

Открыто, но V2 не блокирует; согласуем с Тимуром при общей интеграции:
- `engine/snapshot.py` пересчитывает вес термина и не читает `term.weight`, поэтому правка веса из хаба до движка пока не доходит. Нужно: для `source='user'` брать сохранённый вес.
- Снимок кладёт все виды `edge_sim` в один список без `kind`, а `prereq` — направленное ребро. Рекомендателям нужно их различать.

### Очередь и API · сценарии для реализации

Названия маршрутов и поля ниже предлагаются к согласованию перед изменением `db.py`, `ingest.py` и `api/app.py`.

| Сценарий | Ожидаемое поведение и проверка |
|---|---|
| Материал загружен | После `ready` создаётся очередь. Базовые разделы и фрагменты сразу доступны в `GET /api/sections/{id}`; активные разделы размечаются первыми. |
| Повторный старт | Два запроса `POST /api/materials/{id}/markup` возвращают один ID активной задачи; каждый раздел обрабатывается один раз. |
| Ошибка одного раздела | Битый JSON даёт один корректирующий вызов. При повторной ошибке раздел получает состояние `error`, следующий запускается. `GET /api/markup/jobs/{id}` выдаёт `done`, `failed`, `total` и состояние разделов. Ранее сохранённая разметка остаётся доступной. |
| Явный повтор | `POST /api/markup/jobs/{id}/retry` ставит в работу разделы со сбоями. После успеха их новые результаты видны в API; успешно обработанные разделы не вызывают модель повторно. |
| Перезапуск | Незавершённый `working` возвращается в `queued`, завершённые результаты читаются из базы. Проверяется закрытием процесса и открытием той же БД с подставным клиентом. |
| Правка в Library | `PATCH /api/terms/{id}` принимает название и вес, `PATCH /api/tasks/{id}` сохраняет статус галочки. Повторный `GET /api/sections/{id}` отдаёт правки после перезапуска и после повторной разметки. Неизвестный ID даёт 404, некорректные данные — ошибку валидации. |

API сохраняет очередь и результаты в SQLite V2. Маршрут `POST /api/markup/jobs/{id}/cancel` отменяет оставшиеся разделы без удаления записанных результатов. `POST /api/library/refresh` повторяет обновление индекса, если сервер эмбеддингов был выключен. Для листка без нумерованных заголовков модель вызывается при отметке **Worksheet** во время загрузки. На общих и внешних профилях приёмку разметки запускаем отдельно на тестовых материалах.

## Совершенствование — после основных вех (решено владельцем 2026-12-09)

Не блокирует ни одну веху выше; прикручивается позже. Всё обученное добавляется с весом 0 и включается, только когда на наборе стало лучше, чем без него.

| Что | Смысл | Нужно |
|---|---|---|
| **Детектор карточек** | Маленькая свёрточная сеть находит рамки постов на скриншоте — нарезка экрана для батча в VLM (файл 3, раздел 4). Ручной разметки нет: рамки даёт VLM на наборе снимков, сеть учится их повторять. Обучение — часы, работа — миллисекунды, на ноутбуке тоже. До неё нарезка по пустым полосам (XY-cut) | набор снимков с рамками VLM; спайк 8 показал, что нарезка + батч быстрее |
| **Калибровка «показать / ждать»** | Небольшая модель на признаках движка (`z`, термины, длина поста, число элементов на экране) вместо ручных порогов | размеченные сессии (M4) |
| **LoRA-дообучение VLM** | VLM дообучается отдавать наш JSON (`items[]`, рамки, формулы) точнее и короче. Последним: долго, а 4090 общая | набор снимков с проверенными ответами; свободная 4090 |

**Напоминания (владелец, 2026-12-10).** Не сейчас; вернуться, когда дойдут руки или упрёмся:

| Что | Смысл | Когда |
|---|---|---|
| **Поиск по точным словам рядом с поиском по смыслу** | В окне поиска к косинусам добавить полнотекстовый поиск SQLite (FTS5, BM25): имена, обозначения, формулы, которые эмбеддинги пропускают. Встроено в SQLite, скачивать ничего не надо | когда поиск по смыслу заработает на настоящей модели и станет видно, что он пропускает |
| **Укороченные векторы EmbeddingGemma** | 256 чисел вместо 768 (модель обучена так, что начало вектора — тоже вектор): в 3 раза меньше памяти и времени при небольшой потере качества | только если на демо-ноутбуке не хватит памяти |
| **«save as defaults» переживает перезапуск** | Сейчас `PUT /api/params` меняет пороги только в памяти сервера. Сохранённое со стенда класть в базу (таблица `setting`, где уже лежат отметки «I'm here»); `config.toml` правит только человек | до того, как пороги начнут подбирать всерьёз |
| **Подсветка фрагмента в читалке только на целевой странице** *(оценка со средней уверенностью)* | Сейчас `search.search` гонит регулярку по всей книге (1,54 с на синтетических 350 стр. на Ryzen 5 3500U) вместо уже известной страницы `c.page - 1` (~350×–1000× лишней работы). На демо-ноутбуке Ryzen AI (Zen 5, 16–32 ГБ RAM) память WebView2 (~620–690 МБ) и `Dampf` узким местом не будут, а на лёгких 350 стр. задержка по оценке сократится до ~0,6–0,7 с; но на плотном учебнике OpenStax в 800–1200 стр. полный проход и там может стоить ~1,5–3 с против < 15 мс по одной странице | когда загрузим настоящий большой учебник OpenStax или переедем на демо-ноутбук — если задержка подсветки подтвердится замером |
