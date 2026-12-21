@echo off
chcp 65001 >nul
rem Запуск всего проекта: run.bat          (звук -> MIDI)
rem                       run.bat full     (дополнительно тип гитары CLIP и vision)
setlocal
cd /d "%~dp0"

where ffmpeg >nul 2>nul || (echo Не найден ffmpeg. Установите FFmpeg, см. README. & goto fail)
where uv >nul 2>nul || (echo Не найден uv. https://docs.astral.sh/uv/getting-started/installation/ & goto fail)
where npm >nul 2>nul || (echo Не найден npm. Установите Node.js 18+ https://nodejs.org & goto fail)

if not exist frontend\dist (
  echo == Сборка интерфейса
  pushd frontend
  call npm install --no-audit --no-fund || goto fail
  call npm run build || goto fail
  popd
)

set EXTRAS=
if /i "%1"=="full" set EXTRAS=--extra classifier --extra vision

echo == Установка зависимостей backend (первый раз занимает несколько минут)
pushd backend
uv sync %EXTRAS% || goto fail

echo == Запуск: http://127.0.0.1:8000  (состояние модулей: http://127.0.0.1:8000/health)
uv run python -m src.main
popd
echo.
echo Сервер остановлен.
pause
exit /b 0

:fail
echo.
echo Запуск не удался. Причина написана выше.
pause
exit /b 1
