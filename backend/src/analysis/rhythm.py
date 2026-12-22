import math

import numpy as np

MIN_BPM = 55.0
MAX_BPM = 185.0
BPM_STEP = 0.5
GRID_HZ = 100
KERNEL = np.array([0.25, 0.5, 0.25])
PRIOR_CENTER = 115.0
PRIOR_SIGMA = 0.6


def _default():
    return {"tempo_bpm": 120.0, "time_signature": "4/4", "source": "default"}


def estimate_rhythm(notes):
    onsets = sorted({round(float(note["start"]), 3) for note in notes})
    if len(onsets) < 4 or onsets[-1] - onsets[0] < 1.0:
        return _default()

    duration = onsets[-1] - onsets[0]
    grid = np.zeros(int(duration * GRID_HZ) + 5, dtype=float)
    for onset in onsets:
        grid[int(round((onset - onsets[0]) * GRID_HZ))] += 1.0
    grid = np.convolve(grid, KERNEL, mode="same")
    grid -= grid.mean()

    size = 1 << (2 * len(grid) - 1).bit_length()
    spectrum = np.fft.rfft(grid, size)
    ac = np.fft.irfft(spectrum * np.conj(spectrum), size)[: len(grid)]
    if ac[0] <= 0:
        return _default()
    ac /= ac[0]

    def sample(multiple, bpm):
        lag = 60.0 / bpm * multiple * GRID_HZ
        idx = int(round(lag))
        if idx < 1 or idx >= len(ac) - 1:
            return 0.0
        y0, y1, y2 = ac[idx - 1], ac[idx], ac[idx + 1]
        denom = y0 - 2 * y1 + y2
        if abs(denom) > 1e-12:
            offset = 0.5 * (y0 - y2) / denom
            if -1.0 < offset < 1.0:
                return float(y1 - 0.25 * (y0 - y2) * offset)
        return float(y1)

    best_score = None
    best_bpm = 120.0
    for bpm in np.arange(MIN_BPM, MAX_BPM + 0.01, BPM_STEP):
        score = sample(1, bpm) + 0.6 * sample(2, bpm) + 0.4 * sample(4, bpm)
        prior = math.exp(-0.5 * (math.log2(bpm / PRIOR_CENTER) / PRIOR_SIGMA) ** 2)
        total = score * prior
        if best_score is None or total > best_score:
            best_score = total
            best_bpm = float(bpm)

    return {
        "tempo_bpm": round(best_bpm, 1),
        "time_signature": "4/4",
        "source": "onset_autocorrelation",
    }
