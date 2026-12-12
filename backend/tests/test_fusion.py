import json
import random
from pathlib import Path

from src.fusion import candidates_for, fuse, program_for
from src.fusion.fusion import TUNINGS

TRUTH = json.loads((Path(__file__).parent / "demo_truth.json").read_text())


def _notes(truth):
    return [{"pitch": g["pitch"], "start": g["start"], "end": g["start"] + 0.7} for g in truth]


def test_candidates_cover_all_valid_positions():
    cs = {(c.string, c.fret) for c in candidates_for(64)}
    assert (1, 0) in cs and (2, 5) in cs and (3, 9) in cs
    assert all(TUNINGS["guitar"][s - 1] + f == 64 for s, f in cs)


def test_out_of_range_pitch_gets_no_position():
    out = fuse([{"pitch": 30, "start": 0, "end": 1}, {"pitch": 100, "start": 1, "end": 2}])
    assert all(n["string"] is None and n["method"] == "out_of_range" for n in out)


def test_bass_uses_four_strings_and_low_octave():
    out = fuse([{"pitch": 28, "start": 0, "end": 1}, {"pitch": 33, "start": 1, "end": 2}], "bass")
    assert (out[0]["string"], out[0]["fret"]) == (4, 0)  # E1 = самая толстая из 4 струн
    assert out[1]["string"] in (3, 4)


def test_without_vision_prefers_low_frets_and_is_deterministic():
    out = fuse(_notes(TRUTH))
    assert [n["method"] for n in out].count("vision") == 0
    assert out == fuse(list(reversed(_notes(TRUTH))))  # порядок входа не важен
    exact = sum(
        (n["string"], n["fret"]) == (g["string"], g["fret"]) for n, g in zip(out, TRUTH)
    )
    assert exact >= 11  # эвристика без vision: известный базовый уровень (12 из 16)


def _fake_vision(truth, noise, rng):
    frames = []
    for g in truth:
        for dt in (-0.06, 0.0, 0.06):
            f = {
                "index": {"fret_est": g["fret"] + rng.gauss(0, noise), "string_est": g["string"] + rng.gauss(0, noise)},
                "middle": {}, "ring": {}, "pinky": {},
            }
            frames.append({"t": g["start"] + dt, "neck": True, "hand": True, "conf": 0.8, "fingers": f})
    return {"video": "x.mp4", "fps": 30, "frames": frames}


def test_vision_resolves_ambiguity_better_than_heuristic():
    rng = random.Random(1)
    notes = _notes(TRUTH)
    base = fuse(notes)
    withv = fuse(notes, "electric", _fake_vision(TRUTH, 0.4, rng))
    acc = lambda out: sum((n["string"], n["fret"]) == (g["string"], g["fret"]) for n, g in zip(out, TRUTH))
    assert acc(withv) > acc(base)
    assert acc(withv) >= 15
    assert any(n["method"] == "vision" for n in withv)


def test_vision_without_hand_falls_back_to_heuristic():
    vision = {"frames": [{"t": 0.5, "neck": True, "hand": False, "conf": 0.0, "fingers": None}]}
    out = fuse(_notes(TRUTH), None, vision)
    assert all(n["method"] != "vision" for n in out)


def test_same_string_not_used_for_overlapping_notes():
    # одновременно берутся E3 и A3: на одной струне (D, лады 2 и 5) их не сыграть
    out = fuse([{"pitch": 52, "start": 0.0, "end": 1.0}, {"pitch": 57, "start": 0.01, "end": 1.0}])
    assert out[0]["string"] != out[1]["string"]


def test_program_by_instrument():
    assert program_for("bass") == 33 and program_for("electric") == 27
    assert program_for("classical") == 24 and program_for("acoustic") == 25
    assert program_for(None) == 25


# ---------------------------------------------------------------- filter_notes

from src.fusion import filter_notes


def test_filter_drops_background_notes_keeps_guitar():
    rng = random.Random(2)
    guitar = _notes(TRUTH)
    # «фоновая музыка»: ноты в те же моменты, но на другой высоте, не там, где пальцы
    background = [{"pitch": g["pitch"] + 7, "start": g["start"] + 0.01, "end": g["start"] + 0.5,
                   "confidence": 0.8} for g in TRUTH if g["fret"] > 0]
    vision = _fake_vision(TRUTH, 0.2, rng)
    kept, stats = filter_notes(
        [dict(n, confidence=0.8) for n in guitar] + background, "electric", vision
    )
    kept_pitches = {(n["start"], n["pitch"]) for n in kept}
    assert all((g["start"], g["pitch"]) in kept_pitches for g in TRUTH)  # гитара не потеряна
    assert stats["dropped_by_vision"] >= len(background) // 2
    assert stats["vision_reliable"]


def test_filter_without_vision_only_uses_range_and_confidence():
    notes = [
        {"pitch": 64, "start": 0, "end": 1, "confidence": 0.8},
        {"pitch": 64, "start": 1, "end": 2, "confidence": 0.05},  # тихая
        {"pitch": 100, "start": 2, "end": 3, "confidence": 0.9},  # вне диапазона
    ]
    kept, stats = filter_notes(notes, None, None)
    assert [n["start"] for n in kept] == [0]
    assert not stats["vision_reliable"]


def test_filter_unseen_note_needs_high_confidence():
    vision = {"frames": [{"t": 0.0, "neck": True, "hand": True, "conf": 0.8,
                          "fingers": {"index": {"fret_est": 5, "string_est": 2}}}]}
    notes = [
        {"pitch": 69, "start": 10.0, "end": 10.5, "confidence": 0.4},  # руки рядом нет, звук слабый
        {"pitch": 69, "start": 11.0, "end": 11.5, "confidence": 0.9},  # руки нет, но звук сильный
    ]
    kept, stats = filter_notes(notes, "electric", vision)
    assert [n["start"] for n in kept] == [11.0]
    assert stats["dropped_unseen"] == 1


def test_filter_keeps_open_string_when_hand_visible():
    vision = {"frames": [{"t": 1.0, "neck": True, "hand": True, "conf": 0.8,
                          "fingers": {"index": {"fret_est": 9, "string_est": 6}}}]}
    kept, _ = filter_notes([{"pitch": 64, "start": 1.0, "end": 1.5, "confidence": 0.7}], "electric", vision)
    assert len(kept) == 1  # открытая 1-я струна не требует пальца


# ---------------------------------------------------------------- сдвиг высоты (каподастр)

from src.fusion import estimate_pitch_offset


def test_capo_detected_and_notes_not_dropped():
    rng = random.Random(5)
    capo = 3
    vision = _fake_vision(TRUTH, 0.2, rng)
    heard = [{"pitch": g["pitch"] + capo, "start": g["start"], "end": g["start"] + 0.7,
              "confidence": 0.8} for g in TRUTH]
    k, info = estimate_pitch_offset(heard, "electric", vision)
    assert k == capo and info["used_vision"]
    kept, _ = filter_notes(heard, "electric", vision, pitch_offset=k)
    assert len(kept) >= len(TRUTH) - 1
    out = fuse(kept, "electric", vision, k)
    assert all(n["pitch"] == n["audio_pitch"] - capo for n in out)
    exact = sum((n["string"], n["fret"]) == (g["string"], g["fret"]) for n, g in zip(out, TRUTH))
    assert exact >= 14


def test_no_offset_without_vision_or_when_not_needed():
    notes = [{"pitch": g["pitch"], "start": g["start"], "end": g["start"] + 0.7, "confidence": 0.8}
             for g in TRUTH]
    assert estimate_pitch_offset(notes, "electric", None)[0] == 0
    assert estimate_pitch_offset(notes, "electric", _fake_vision(TRUTH, 0.2, random.Random(6)))[0] == 0
