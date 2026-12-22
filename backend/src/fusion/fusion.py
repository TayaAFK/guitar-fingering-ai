from __future__ import annotations

import bisect
import statistics
from dataclasses import dataclass

TUNINGS: dict[str, list[int]] = {
    "guitar": [64, 59, 55, 50, 45, 40],
    "bass": [43, 38, 33, 28],
}
MAX_FRET = {"guitar": 22, "bass": 20}

INSTRUMENT_PROGRAM = {
    "acoustic": 25,
    "classical": 24,
    "electric": 27,
    "bass": 33,
}
DEFAULT_PROGRAM = 25

W_FRET_PRIOR = 0.08
W_VISION = 1.0
W_STRING_DIST = 0.6
OPEN_COST = 1.2
W_FRET_JUMP = 0.15
W_STRING_JUMP = 0.05
SAME_STRING_OVERLAP_COST = 5.0
VISION_WINDOW = 0.12

FILTER_WINDOW_BEFORE = 0.25
FILTER_WINDOW_AFTER = 0.10
MAX_FINGER_DIST = 2.0
MIN_VISION_COVERAGE = 0.3
UNSEEN_MIN_CONF = 0.6
MIN_AUDIO_CONF = 0.2


@dataclass(frozen=True)
class Candidate:
    string: int
    fret: int


def tuning_kind(instrument_type: str | None) -> str:
    return "bass" if instrument_type == "bass" else "guitar"


def program_for(instrument_type: str | None) -> int:
    return INSTRUMENT_PROGRAM.get(instrument_type or "", DEFAULT_PROGRAM)


def candidates_for(pitch: int, kind: str = "guitar") -> list[Candidate]:
    out = []
    for i, open_pitch in enumerate(TUNINGS[kind]):
        fret = pitch - open_pitch
        if 0 <= fret <= MAX_FRET[kind]:
            out.append(Candidate(string=i + 1, fret=fret))
    return out


@dataclass(frozen=True)
class _Frame:
    t: float
    conf: float
    fingers: tuple[tuple[float, float], ...]


def _usable_frames(vision: dict | None) -> list[_Frame]:
    if not vision:
        return []
    frames = []
    for f in vision.get("frames", []):
        if not (f.get("neck") and f.get("hand") and f.get("fingers")):
            continue
        fingers = tuple(
            (float(v["fret_est"]), float(v["string_est"]))
            for v in f["fingers"].values()
            if v and v.get("fret_est") is not None and v.get("string_est") is not None
        )
        if fingers:
            frames.append(_Frame(float(f["t"]), float(f.get("conf", 0.5)), fingers))
    frames.sort(key=lambda fr: fr.t)
    return frames


def _string_to_vision_scale(string: int, kind: str) -> float:
    n = len(TUNINGS[kind])
    if n == 6:
        return float(string)
    return 1.0 + (string - 1) * (5.0 / (n - 1))


def _vision_cost(cand: Candidate, frames: list[_Frame], kind: str) -> tuple[float, float] | None:
    if not frames:
        return None
    s = _string_to_vision_scale(cand.string, kind)
    per_frame = []
    for fr in frames:
        d = min(abs(cand.fret - f) + W_STRING_DIST * abs(s - st) for f, st in fr.fingers)
        per_frame.append(d)
    return statistics.median(per_frame), statistics.fmean(fr.conf for fr in frames)


def fuse(
    notes: list[dict],
    instrument_type: str | None = None,
    vision: dict | None = None,
    pitch_offset: int = 0,
) -> list[dict]:
    kind = tuning_kind(instrument_type)
    frames = _usable_frames(vision)
    starts = [fr.t for fr in frames]
    ordered = sorted(
        ({**n, "pitch": int(n["pitch"]) - pitch_offset, "audio_pitch": int(n["pitch"])} for n in notes),
        key=lambda n: (n["start"], n["pitch"]),
    )

    cands: list[list[Candidate]] = []
    unary: list[list[float]] = []
    vis_info: list[list[tuple[float, float] | None]] = []
    for n in ordered:
        cs = candidates_for(int(n["pitch"]), kind)
        cands.append(cs)
        lo = bisect.bisect_left(starts, n["start"] - VISION_WINDOW)
        hi = bisect.bisect_right(starts, n["start"] + VISION_WINDOW)
        window = frames[lo:hi]
        costs, infos = [], []
        for c in cs:
            cost = W_FRET_PRIOR * c.fret
            vc = _vision_cost(c, window, kind) if window else None
            infos.append(vc)
            if vc is not None:
                dist, vconf = vc
                if c.fret == 0:
                    cost += OPEN_COST * (0.5 + vconf)
                else:
                    cost += W_VISION * dist * (0.5 + vconf)
            costs.append(cost)
        unary.append(costs)
        vis_info.append(infos)

    idx = [i for i, cs in enumerate(cands) if cs]
    chosen: dict[int, int] = {}
    if idx:
        prev_cost = list(unary[idx[0]])
        back: list[list[int]] = [[-1] * len(cands[idx[0]])]
        hand_pos = [c.fret for c in cands[idx[0]]]
        for k in range(1, len(idx)):
            i, j = idx[k], idx[k - 1]
            cur_cost, cur_back, cur_pos = [], [], []
            for ci, c in enumerate(cands[i]):
                best, best_p = None, 0
                for pi, p in enumerate(cands[j]):
                    t = prev_cost[pi]
                    pos_prev = hand_pos[pi]
                    if c.fret > 0:
                        t += W_FRET_JUMP * abs(c.fret - pos_prev)
                    t += W_STRING_JUMP * abs(c.string - p.string)
                    if p.string == c.string and ordered[j]["end"] > ordered[i]["start"] + 0.03:
                        t += SAME_STRING_OVERLAP_COST
                    if best is None or t < best:
                        best, best_p = t, pi
                cur_cost.append(best + unary[i][ci])
                cur_back.append(best_p)
                cur_pos.append(c.fret if c.fret > 0 else hand_pos[best_p])
            back.append(cur_back)
            prev_cost, hand_pos = cur_cost, cur_pos
        state = min(range(len(prev_cost)), key=prev_cost.__getitem__)
        for k in range(len(idx) - 1, -1, -1):
            chosen[idx[k]] = state
            state = back[k][state]

    out = []
    for i, n in enumerate(ordered):
        audio_conf = float(n.get("confidence", 0.7))
        item = {
            "pitch": int(n["pitch"]),
            "audio_pitch": n["audio_pitch"],
            "start": round(float(n["start"]), 3),
            "end": round(float(n["end"]), 3),
            "string": None,
            "fret": None,
            "confidence": round(audio_conf, 2),
            "velocity": int(n.get("velocity", 80)),
            "method": "out_of_range",
        }
        if i in chosen:
            c = cands[i][chosen[i]]
            item["string"], item["fret"] = c.string, c.fret
            vc = vis_info[i][chosen[i]]
            if len(cands[i]) == 1:
                item["method"] = "unambiguous"
            elif vc is not None:
                dist, vconf = vc
                match = max(0.0, 1.0 - dist / 3.0) * vconf
                item["confidence"] = round(0.5 * audio_conf + 0.5 * match, 2)
                item["method"] = "vision"
            else:
                item["confidence"] = round(audio_conf * 0.6, 2)
                item["method"] = "heuristic"
        out.append(item)
    return out


def filter_notes(
    notes: list[dict],
    instrument_type: str | None = None,
    vision: dict | None = None,
    *,
    max_finger_dist: float = MAX_FINGER_DIST,
    min_conf: float = MIN_AUDIO_CONF,
    unseen_min_conf: float = UNSEEN_MIN_CONF,
    min_coverage: float = MIN_VISION_COVERAGE,
    pitch_offset: int = 0,
) -> tuple[list[dict], dict]:
    kind = tuning_kind(instrument_type)
    frames = _usable_frames(vision)
    total_frames = len((vision or {}).get("frames", []))
    coverage = len(frames) / total_frames if total_frames else 0.0
    reliable = coverage >= min_coverage
    starts = [fr.t for fr in frames]

    stats = {
        "input": len(notes), "kept": 0, "pitch_offset": pitch_offset, "vision_reliable": reliable,
        "vision_coverage": round(coverage, 2),
        "dropped_out_of_range": 0, "dropped_low_confidence": 0,
        "dropped_by_vision": 0, "dropped_unseen": 0,
    }
    kept: list[dict] = []
    for n in notes:
        cands = candidates_for(int(n["pitch"]) - pitch_offset, kind)
        conf = float(n.get("confidence", 0.7))
        if not cands:
            stats["dropped_out_of_range"] += 1
            continue
        if conf < min_conf:
            stats["dropped_low_confidence"] += 1
            continue
        if reliable:
            lo = bisect.bisect_left(starts, n["start"] - FILTER_WINDOW_BEFORE)
            hi = bisect.bisect_right(starts, n["start"] + FILTER_WINDOW_AFTER)
            window = frames[lo:hi]
            if not window:
                if conf < unseen_min_conf:
                    stats["dropped_unseen"] += 1
                    continue
            elif not any(c.fret == 0 for c in cands):
                best = min(
                    abs(c.fret - f) + W_STRING_DIST * abs(_string_to_vision_scale(c.string, kind) - st)
                    for c in cands
                    for fr in window
                    for f, st in fr.fingers
                )
                if best > max_finger_dist:
                    stats["dropped_by_vision"] += 1
                    continue
        kept.append(n)
    stats["kept"] = len(kept)
    return kept, stats


PITCH_OFFSET_RANGE = range(-3, 8)
OFFSET_MIN_GAIN = 3.0
OFFSET_MIN_RATIO = 1.5


def estimate_pitch_offset(
    notes: list[dict],
    instrument_type: str | None = None,
    vision: dict | None = None,
    *,
    min_coverage: float = MIN_VISION_COVERAGE,
    max_dist: float = 1.5,
) -> tuple[int, dict]:
    kind = tuning_kind(instrument_type)
    frames = _usable_frames(vision)
    total = len((vision or {}).get("frames", []))
    info = {"used_vision": False, "scores": {}}
    if not frames or len(frames) / total < min_coverage or not notes:
        return 0, info
    info["used_vision"] = True
    starts = [fr.t for fr in frames]

    windows = []
    for n in notes:
        lo = bisect.bisect_left(starts, n["start"] - FILTER_WINDOW_BEFORE)
        hi = bisect.bisect_right(starts, n["start"] + FILTER_WINDOW_AFTER)
        windows.append(frames[lo:hi])

    scores: dict[int, float] = {}
    for k in PITCH_OFFSET_RANGE:
        total_score = 0.0
        for n, window in zip(notes, windows):
            if not window:
                continue
            cands = [c for c in candidates_for(int(n["pitch"]) - k, kind) if c.fret > 0]
            if not cands:
                continue
            best = min(
                abs(c.fret - f) + W_STRING_DIST * abs(_string_to_vision_scale(c.string, kind) - st)
                for c in cands
                for fr in window
                for f, st in fr.fingers
            )
            if best < max_dist:
                total_score += float(n.get("confidence", 0.7)) * (1.0 - best / max_dist)
        scores[k] = round(total_score, 2)
    info["scores"] = scores

    best_k = max(scores, key=lambda k: (scores[k], k == 0))
    base = scores[0]
    if best_k != 0 and scores[best_k] - base >= OFFSET_MIN_GAIN and scores[best_k] >= base * OFFSET_MIN_RATIO:
        return best_k, info
    return 0, info
