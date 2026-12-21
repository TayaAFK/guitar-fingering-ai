"""Заглушки модулей для интеграционных тестов (должны быть на верхнем уровне: pickle для spawn)."""
import json
from pathlib import Path

TRUTH = json.loads((Path(__file__).parent / "demo_truth.json").read_text())


def fake_classify(video, model, frames):
    return {"type": "electric", "confidence": 0.91}


def fake_vision(video, vision_dir, head_side, fps_step):
    frames = []
    for g in TRUTH:
        for dt in (-0.05, 0.0, 0.05):
            frames.append({
                "t": g["start"] + dt, "neck": True, "hand": True, "conf": 0.8,
                "fingers": {"index": {"fret_est": g["fret"], "string_est": g["string"]}},
            })
    return {"video": "x", "fps": 30, "frames": frames, "head_side_seen": head_side}


def broken_vision(video, vision_dir, head_side, fps_step):
    raise RuntimeError("boom")
