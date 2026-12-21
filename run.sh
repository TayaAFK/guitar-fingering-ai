#!/usr/bin/env bash
# Запуск всего проекта одной командой: ./run.sh           (звук -> MIDI, + vision, если есть модели)
#                                      ./run.sh full      (дополнительно ставит тип гитары CLIP и vision)
set -euo pipefail
cd "$(dirname "$0")"

# Чтобы окно не закрывалось сразу и ошибку можно было прочитать
trap 'code=$?; if [ $code -ne 0 ] && [ -t 0 ]; then echo; read -rp "Запуск не удался (код $code). Нажмите Enter..." _; fi' EXIT

need() { command -v "$1" >/dev/null 2>&1 || { echo "Не найдено: $1. $2"; exit 1; }; }
need ffmpeg  "Установите FFmpeg (см. README, раздел «Установка»)."
need ffprobe "Установите FFmpeg (ffprobe идёт вместе с ним)."
need uv      "Установите uv: https://docs.astral.sh/uv/getting-started/installation/"
need npm     "Установите Node.js 18 или новее: https://nodejs.org"

if [ ! -d frontend/dist ]; then
  echo "== Сборка интерфейса"
  (cd frontend && npm install --no-audit --no-fund && npm run build)
fi

EXTRAS=""
if [ "${1:-}" = "full" ]; then EXTRAS="--extra classifier --extra vision"; fi

echo "== Установка зависимостей backend (первый раз занимает несколько минут)"
(cd backend && uv sync $EXTRAS)

echo "== Запуск: http://127.0.0.1:8000  (состояние модулей: http://127.0.0.1:8000/health)"
cd backend && uv run python -m src.main
