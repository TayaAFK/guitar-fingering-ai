# backend

FastAPI-сервис: приём видео, очередь, конвейер (ffmpeg → Basic Pitch → тип гитары → vision → fusion), выдача .mid и JSON с нотами.
Запуск и описание проекта: см. [README в корне репозитория](../README.md). Формат данных: [docs/note_format.md](../docs/note_format.md).

```
src/api/         маршруты и схемы (/upload, /upload/url, /status, /result, /notes, /health)
src/services/    очередь задач, воркеры, конвейер (processor.py), очистка по TTL
src/media/       ffmpeg, Basic Pitch, пул процессов, мосты к vision
src/instrument/  классификатор типа гитары (CLIP)
src/fusion/      выбор струны и лада для каждой ноты
tests/           pytest (uv run pytest; без тяжёлых тестов: -m "not e2e")
```
