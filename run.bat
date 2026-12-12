@echo off
rem Запуск всего проекта: run.bat          (звук -> MIDI)
rem                       run.bat full     (дополнительно тип гитары CLIP и vision)
setlocal
cd /d "%~dp0"

where ffmpeg >nul 2>nul || (echo Не найден ffmpeg. Установите FFmpeg, см. README. & exit /b 1)
where uv >nul 2>nul || (echo Не найден uv. https://docs.astral.sh/uv/getting-started/installation/ & exit /b 1)
where npm >nul 2>nul || (echo Не найден npm. Установите Node.js 18+ https://nodejs.org & exit /b 1)

if not exist frontend\dist (
  echo == Сборка интерфейса
  pushd frontend
  call npm install --no-audit --no-fund || exit /b 1
  call npm run build || exit /b 1
  popd
)

set EXTRAS=
if /i "%1"=="full" set EXTRAS=--extra classifier --extra vision

echo == Установка зависимостей backend (первый раз занимает несколько минут)
pushd backend
uv sync %EXTRAS% || exit /b 1

echo == Запуск: http://127.0.0.1:8000  (состояние модулей: http://127.0.0.1:8000/health)
uv run python -m src.main
popd
