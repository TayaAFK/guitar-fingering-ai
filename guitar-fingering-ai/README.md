# guitar-fingering-ai
**Распознавание гитарной аппликатуры по видео с использованием ИИ**

Учебный проект по заданию ООО «Цифровые решения». Пользователь загружает видео с игрой на гитаре, сервис извлекает звук, превращает его в ноты и отдаёт MIDI-файл.

```
backend/    FastAPI: POST /upload, GET /status/{id}, GET /result/{id}
frontend/   React + Vite: загрузка видео → прогресс → скачивание .mid
```

## Требования

- Python 3.11 и [uv](https://docs.astral.sh/uv/)
- ffmpeg в `PATH` (backend не стартует без него)
- Node.js 18 или новее

## Запуск для разработки (два терминала)

```bash
# терминал 1 — backend, http://127.0.0.1:8000
cd backend
uv run python -m src.main

# терминал 2 — frontend, http://localhost:5173
cd frontend
npm install
npm run dev
```

Открывай http://localhost:5173. Запросы к `/upload`, `/status`, `/result` Vite сам пересылает на backend (прокси в `frontend/vite.config.js`), поэтому CORS настраивать не нужно.

## Запуск одним процессом (как в проде)

```bash
cd frontend && npm install && npm run build   # собирает frontend/dist
cd ../backend && uv run python -m src.main    # http://127.0.0.1:8000
```

Если папка `frontend/dist` существует, backend сам отдаёт страницу и API на одном адресе. Без неё работает как чистый API.

## Настройки

- `backend/.env.example` — лимиты загрузки и длительности видео, число воркеров, время хранения результата. Скопируй в `backend/.env`, если нужно изменить.
- `frontend/.env.example` — `VITE_API_URL` (нужен, только если frontend и backend на разных адресах) и `VITE_PROXY_TARGET` для dev-прокси.

Ограничения согласованы между частями: только `.mp4` и `.mov`, до 500 МБ (`frontend/src/validate.js` и `UPLOAD_BYTES_LIMIT` в backend), видео до 10 минут (`VIDEO_DURATION_LIMIT`). Готовый результат хранится на сервере около часа.
