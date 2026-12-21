"""Тип гитары по видео (CLIP zero-shot). Автор исходного скрипта: Коробейников Артём.

Классы: acoustic, classical, electric, bass.
Тяжёлые библиотеки (torch, transformers) импортируются только внутри дочернего
процесса, поэтому backend запускается и без них - тогда классификатор помечается
как недоступный, а остальной конвейер работает.
"""

from __future__ import annotations

import importlib.util
from functools import lru_cache
from pathlib import Path

DEFAULT_MODEL = "openai/clip-vit-large-patch14"  # лучше по качеству; base-patch32 втрое меньше и быстрее

PROMPT_TEMPLATES = {
    "acoustic": [
        "a photo of a steel-string acoustic guitar with a large hollow wooden body and a round soundhole",
        "a person strumming a dreadnought acoustic guitar with a pick and a pickguard",
        "a wooden acoustic guitar with six metal strings and a visible soundhole",
        "an acoustic guitar being played with a pick, showing a large body and a pickguard",
        "a close-up of a steel-string acoustic guitar body with a soundhole and a pickguard",
    ],
    "classical": [
        "a photo of a classical Spanish guitar with a round soundhole and no pickguard",
        "a musician playing a nylon-string classical guitar fingerstyle",
        "a traditional wooden classical guitar with a slotted headstock and a wide neck",
        "a classical guitar with nylon strings, a wide fretboard and no pickguard",
        "a close-up of a classical guitar body with a round soundhole and no pickguard",
    ],
    "electric": [
        "a photo of a solid-body electric guitar like a Stratocaster or Les Paul",
        "a guitarist playing a thin solid-body electric guitar with magnetic pickups",
        "a close-up of an electric guitar body with volume knobs and a metal bridge",
        "an electric guitar with a solid body, magnetic pickups and no soundhole",
        "a person playing a electric guitar with a thin body and visible pickups",
        "a solid-body electric guitar with six thin strings and magnetic pickups",
    ],
    "bass": [
        "a photo of a bass guitar with exactly four thick metal strings",
        "a close-up of a bass guitar fretboard with four very thick strings, wider spacing than a guitar",
        "a musician playing a four-string electric bass with a very long scale length",
        "a bass guitar with four thick strings and large tuning pegs, distinctly larger than an electric guitar",
        "a photo of a bass guitar body with a single long pickup and four strings",
    ],
}
ALL_PROMPTS = [p for ps in PROMPT_TEMPLATES.values() for p in ps]
PROMPT_TO_CLASS = [cls for cls, ps in PROMPT_TEMPLATES.items() for _ in ps]


def check_available() -> tuple[bool, str]:
    """Дёшево (без импорта torch) проверяет, что зависимости установлены."""
    for mod in ("torch", "transformers", "cv2", "PIL"):
        if importlib.util.find_spec(mod) is None:
            return False, f"python package '{mod}' is not installed (uv sync --extra classifier)"
    return True, "ok"


@lru_cache(maxsize=1)
def _load(model_name: str):
    """Модель и текстовые эмбеддинги считаются один раз на процесс."""
    import torch
    import torch.nn.functional as F
    from transformers import CLIPModel, CLIPProcessor

    model = CLIPModel.from_pretrained(model_name).eval()
    processor = CLIPProcessor.from_pretrained(model_name)
    with torch.no_grad():
        inputs = processor(text=ALL_PROMPTS, return_tensors="pt", padding=True, truncation=True)
        out = model.text_model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"])
        text_embeds = F.normalize(model.text_projection(out.pooler_output), dim=-1)
    return model, processor, text_embeds


def warmup(model_name: str) -> None:
    _load(model_name)


def _extract_frames(video_path: str | Path, num_frames: int):
    import cv2
    import numpy as np
    from PIL import Image

    path = Path(video_path)
    if not path.is_file():
        raise FileNotFoundError(f"Видеофайл не найден: {video_path}")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"Не удалось открыть видеофайл: {video_path}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total < num_frames:
        num_frames = max(1, total)
    indices = np.linspace(int(total * 0.1), max(int(total * 0.9) - 1, 0), num_frames, dtype=int)
    frames = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = cap.read()
        if ok:
            frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
    cap.release()
    if not frames:
        raise ValueError(f"Не удалось извлечь кадры из видео: {video_path}")
    return frames


def classify_video(
    path: str | Path,
    model_name: str = DEFAULT_MODEL,
    num_frames: int = 12,
    top_k: int = 4,
) -> dict[str, str | float]:
    """-> {"type": "electric", "confidence": 0.87}.

    Кадры (с отражением как TTA) -> эмбеддинги CLIP -> сходство с промптами ->
    top-k по кадрам -> softmax по промптам -> сумма вероятностей по классам.
    """
    import torch
    import torch.nn.functional as F
    from PIL import Image

    model, processor, text_embeds = _load(model_name)
    frames = _extract_frames(path, num_frames)

    embeds = []
    with torch.no_grad():
        for frame in frames:
            per_aug = []
            for img in (frame, frame.transpose(Image.FLIP_LEFT_RIGHT)):
                pix = processor(images=[img], return_tensors="pt")["pixel_values"]
                emb = model.visual_projection(model.vision_model(pixel_values=pix).pooler_output)
                per_aug.append(F.normalize(emb, dim=-1))
            embeds.append(torch.stack(per_aug, 0).mean(0).squeeze(0))
        frame_embeds = torch.stack(embeds, 0)

        sim = (frame_embeds @ text_embeds.T) * model.logit_scale.exp()
        k = min(top_k, sim.size(0))
        probs = torch.topk(sim, k=k, dim=0).values.mean(dim=0).softmax(dim=-1)

    scores: dict[str, float] = {}
    for p, cls in zip(probs.tolist(), PROMPT_TO_CLASS):
        scores[cls] = scores.get(cls, 0.0) + p
    best = max(scores, key=scores.get)
    return {"type": best, "confidence": round(scores[best] / sum(scores.values()), 2)}
