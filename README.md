# Guitar Fingering AI

**Распознавание гитарной аппликатуры по видео с использованием ИИ.** Загружаешь видео с игрой на гитаре, получаешь MIDI-файл, тип гитары и таблицу нот со струной и ладом для каждой ноты.

Заказчик: ООО «Цифровые решения». Программа 09.03.01/33.03 «Алгоритмы искусственного интеллекта», осенний семестр 2026/2027.

## Быстрый старт

Нужны: **FFmpeg** (вместе с `ffprobe`), **[uv](https://docs.astral.sh/uv/getting-started/installation/)** (сам скачает Python 3.11), **Node.js 18+**.

```bash
# Linux / macOS
./run.sh            # минимальный режим: видео -> MIDI + таблица нот
./run.sh full       # + тип гитары (CLIP) и vision (рука и гриф)

# Windows
run.bat
run.bat full
```

Откройте **http://127.0.0.1:8000**. Первый запуск ставит зависимости (несколько минут). Что именно работает прямо сейчас, показывает `http://127.0.0.1:8000/health`.

Установка FFmpeg: Windows `winget install "FFmpeg (Essentials Build)"`, macOS `brew install ffmpeg`, Linux `sudo apt install ffmpeg`.

### Что включается и что для этого нужно

| Уровень | Что получает пользователь | Что нужно |
|---|---|---|
| **A** (всегда) | `.mid` из звука + таблица нот; струна и лад подбираются по звуку (эвристика) | только FFmpeg, uv, Node |
| **B** | + тип гитары (acoustic / classical / electric / bass), MIDI с подходящим инструментом | `./run.sh full`; при первом запуске скачается CLIP (~1,7 ГБ, нужен интернет). Модель полегче: `CLASSIFIER_MODEL=openai/clip-vit-base-patch32` |
| **C** | + струна и лад по положению пальцев в видео (точнее эвристики) | `./run.sh full` и два файла модели от Катерины, см. ниже |

Файлы для уровня C (в репозитории не хранятся, лежат на Google Drive проекта; ссылки в [vision/README.md](vision/README.md)):

- `vision/data/hand_landmarker.task` — модель рук MediaPipe;
- `vision/models/neck.pt` — веса YOLO-seg для грифа (обучены командой).

Если файла нет, сервис работает на уровне A/B, а в ответе и в интерфейсе честно написано, что положение пальцев не использовалось.

На Linux `uv` по умолчанию ставит PyTorch с CUDA (несколько ГБ). Для CPU: `UV_TORCH_BACKEND=cpu ./run.sh full`.

## Как это работает

```mermaid
flowchart LR
  UI[Страница<br/>React + Vite] -->|POST /upload| API[FastAPI<br/>очередь, статусы]
  API --> FF[ffmpeg<br/>звук из видео]
  FF --> BP[Basic Pitch<br/>ноты: высота, начало, конец]
  API --> CL[CLIP<br/>тип гитары]
  API --> VI[MediaPipe + YOLO<br/>рука и гриф]
  BP --> FU[Fusion<br/>струна и лад для каждой ноты]
  CL --> FU
  VI --> FU
  FU --> OUT[.mid + notes.json]
  OUT -->|GET /result, /notes| UI
```

Звук даёт высоту ноты, а одна и та же нота обычно играется на 2–4 разных струнах и ладах. Vision выбирает из них вариант, ближайший к кончикам пальцев; без vision выбор делается по всей последовательности нот (низкие лады, плавные переходы руки). Подробности и формат данных: [docs/note_format.md](docs/note_format.md).

Три тяжёлых модуля (Basic Pitch, CLIP, vision) работают параллельно в отдельных процессах. Классификатор и vision необязательны: если модуль недоступен или упал, задача всё равно завершается, а причина записывается в `modules` ответа `/notes`.

## API

| Метод | Адрес | Назначение |
|---|---|---|
| POST | `/upload` | поле `file` (mp4/mov, до 500 МБ, до 10 минут), необязательное `head_side` = `left`/`right` (где гриф на видео) → 202, `task_id` |
| POST | `/upload/url` | JSON `{"url": "...", "head_side": "left"}` (YouTube, RuTube, VK) → 202, `task_id` |
| GET | `/status/{id}` | `status`: `queued` / `processing` / `completed` / `failed`; `stage`, `message`, `error` |
| GET | `/result/{id}` | файл `.mid` |
| GET | `/notes/{id}` | JSON: тип гитары, ноты (`pitch`, `start`, `end`, `string`, `fret`, `confidence`, `method`), состояние модулей |
| GET | `/health` | какие модули работают |
| GET | `/docs` | интерактивная документация Swagger |

Результаты хранятся 1 час, состояние задач в памяти (backend запускается одним процессом).

Пример без интерфейса:

```bash
curl -F "file=@clip.mp4;type=video/mp4" -F head_side=left http://127.0.0.1:8000/upload
curl http://127.0.0.1:8000/status/<task_id>
curl -o clip.mid http://127.0.0.1:8000/result/<task_id>
curl http://127.0.0.1:8000/notes/<task_id>
```

Настройки (лимиты, модели, порт) задаются переменными окружения или файлом `backend/.env`.

## Режим разработки

```bash
cd backend && uv sync --group dev && uv run python -m src.main     # API на :8000
cd frontend && npm install && npm run dev                          # страница на :5173, запросы к API идут через прокси Vite
cd backend && uv run pytest                                        # тесты (-m "not e2e" без тяжёлых)
```

## Структура

```
backend/    API, очередь, конвейер, fusion, тесты      (Горлов; тип гитары: Коробейников)
vision/     рука и гриф: MediaPipe + YOLO-seg           (Кривелева)
frontend/   интерфейс на React + Vite                   (Лобова)
data/       набор данных в data/data (meta.csv, MIDI, baseline), eval, скрипты (Пополитова); скрипты запускаются из этой папки
tools/      исходный скрипт классификатора с оценкой по guitar_type.txt (Коробейников)
docs/       формат данных и импорт по ссылке
```

## Ограничения

mp4 и mov, а также ссылки YouTube, RuTube и VK; до 10 минут и 500 МБ; 6-струнные гитары и 4-струнный бас в стандартном строю; без квантизации по сетке, темпа и аккордов; зажимающая рука определяется только для головки грифа слева или справа в кадре; состояние в памяти (после перезапуска задачи теряются). Docker и CI отсутствуют.

## Команда

| Участник | Роль |
|---|---|
| Селихова Таисия | тимлид, аналитик |
| Кривелева Катерина | компьютерное зрение (vision) |
| Горлов Вячеслав | аудио, MIDI, backend, fusion |
| Коробейников Артём | тип гитары, MLOps |
| Пополитова Тегора | данные и метрики |
| Лобова Кристина | интерфейс, дизайн |
