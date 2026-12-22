# Frontend: видео → MIDI

React + Vite. Загрузил видео или вставил ссылку → увидел прогресс → скачал `.mid`.
Работает только с настоящим backend (папка `../backend`); запуск обеих частей описан в корневом `README.md`.

## Запуск

```bash
npm install
npm run dev        # http://localhost:5173, backend должен быть на http://127.0.0.1:8000
npm run build      # сборка в dist/, её отдаёт backend
```

Нужен Node.js 18 или новее. Другой адрес backend для dev-прокси: `VITE_PROXY_TARGET` в `.env`.

Весь код общения с backend — в `src/api.js`: `uploadVideo`, `uploadVideoUrl`, `getStatus`, `getNotes`, `downloadResult`.

## Проверка

- любой `.mp4` / `.mov` или ссылка на YouTube, RuTube, VK → загрузка → этапы обработки → «Результат готов!» → скачивается `.mid`;
- другой формат или файл больше 500 МБ → баннер ошибки на странице загрузки;
- видео без звука или не видео → ошибка обработки с понятным текстом;
- остановленный backend → «Нет соединения с сервером».
