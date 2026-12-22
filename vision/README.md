# guitar-fingering-ai
**Распознавание гитарной аппликатуры по видео с использованием ИИ**

## О проекте

Учебный проект по заданию **ООО «Цифровые решения»**. Сервис принимает видео с игрой на гитаре (файл или ссылку на видеохостинг), распознаёт аппликатуру музыканта и сохраняет результат в виде MIDI-файла.

**Цель:** создать работающее MVP-приложение, которое по видео определяет тип гитары и переводит игру музыканта в нотную форму (MIDI).

## Требования
- Python 3.11+
- pip / poetry / uv

## Установка окружения

1. Клонируйте репозиторий и перейдите в папку модуля:
   git clone <repository_url>
   cd guitar-fingering-ai/vision

2. Создайте и активируйте виртуальное окружение:
   python -m venv .venv
   .venv\Scripts\activate для Windows

3. Установите зависимости:
   pip install -r requirements.txt

4. Скачайте модели:
- `models/neck.pt`: https://drive.google.com/file/d/1s8cEoTl88kWrPJCUaGKeumwDJ1IhCzgQ/view?usp=sharing
- `data/hand_landmarker.task`: https://drive.google.com/file/d/1Gn0teBQqpinfWgsEH3c5G4uVVMpt5vjG/view?usp=sharing
- Положите тестовые видео в папку `data/`.
   
