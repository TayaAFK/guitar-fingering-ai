"""Мост между backend и модулем vision (рука + гриф, автор: Кривелева Катерина).

Модуль vision лежит в <repo>/vision и не является пакетом backend, поэтому его
папка добавляется в sys.path внутри дочернего процесса. Для работы нужны:
  vision/data/hand_landmarker.task  - модель рук MediaPipe
  vision/models/neck.pt             - веса YOLO-seg для грифа
  pip-пакеты mediapipe, opencv-python, ultralytics (uv sync --extra vision)
Если чего-то нет, vision помечается недоступным, а конвейер работает без него.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HAND_MODEL = Path("data") / "hand_landmarker.task"
NECK_MODEL = Path("models") / "neck.pt"


def check_available(vision_dir: Path) -> tuple[bool, str]:
    if not (vision_dir / "vision" / "processor.py").is_file():
        return False, f"vision module not found in {vision_dir}"
    for rel in (HAND_MODEL, NECK_MODEL):
        if not (vision_dir / rel).is_file():
            return False, f"missing model file {vision_dir / rel}"
    for mod in ("cv2", "mediapipe", "ultralytics"):
        if importlib.util.find_spec(mod) is None:
            return False, f"python package '{mod}' is not installed (uv sync --extra vision)"
    return True, "ok"


def analyze(video_path: str, vision_dir: str, head_side: str, fps_step: int) -> dict:
    """Работает в дочернем процессе. -> {"video", "fps", "frames": [...]}."""
    root = Path(vision_dir)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from vision.processor import analyze_video

    result = analyze_video(
        video_path,
        fps_step=fps_step,
        head_side=head_side,
        model_path=root / HAND_MODEL,
        neck_model_path=root / NECK_MODEL,
    )
    return result


def summarize(result: dict) -> dict:
    frames = result.get("frames", [])
    n = len(frames) or 1
    return {
        "frames": len(frames),
        "neck_found_pct": round(100 * sum(bool(f.get("neck")) for f in frames) / n),
        "hand_found_pct": round(100 * sum(bool(f.get("hand")) for f in frames) / n),
    }
