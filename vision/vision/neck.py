from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Optional

import cv2
import numpy as np

NUM_STRINGS = 6
RECT_W, RECT_H = 480, 64
_RECT = np.float32([[0, 0], [RECT_W, 0], [RECT_W, RECT_H], [0, RECT_H]])


def _k(visible_frets: float) -> float:
    return 1.0 - 2.0 ** (-visible_frets / 12.0)


def fret_from_u(u: float, visible_frets: float = 12) -> float:
    u = min(max(u, 0.0), 1.0)
    return max(0.0, -12.0 * math.log2(1.0 - u * _k(visible_frets)))


def u_from_fret(n, visible_frets: float = 12):
    return (1.0 - 2.0 ** (-np.asarray(n, dtype=float) / 12.0)) / _k(visible_frets)


def string_from_v(v_thin: float) -> float:
    s = v_thin * NUM_STRINGS + 0.5
    return min(max(s, 1.0), float(NUM_STRINGS))


def fret_conf_from_peaks(peaks: int) -> float:
    if peaks < 4:
        return 0.25
    return 0.6 + 0.4 * min(1.0, (peaks - 4) / 4.0)


@dataclass
class Neck:
    p0: np.ndarray
    p1: np.ndarray
    w0: float
    w1: float
    conf: float
    fret_conf: float = 1.0
    visible_frets: int = 12

    @property
    def length(self) -> float:
        return float(np.hypot(*(self.p1 - self.p0)))

    def corners(self) -> np.ndarray:
        d = self.p1 - self.p0
        n = np.array([-d[1], d[0]]) / max(self.length, 1e-6)
        if n[1] < 0:
            n = -n
        return np.array([self.p0 - n * self.w0 / 2, self.p1 - n * self.w1 / 2,
                         self.p1 + n * self.w1 / 2, self.p0 + n * self.w0 / 2], dtype=np.float32)

    def rect_matrix(self) -> np.ndarray:
        return cv2.getPerspectiveTransform(self.corners(), _RECT)

    def to_rect(self, pts) -> np.ndarray:
        pts = np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(pts, self.rect_matrix()).reshape(-1, 2)

    def from_rect(self, pts) -> np.ndarray:
        pts = np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2)
        inv = cv2.getPerspectiveTransform(_RECT, self.corners())
        return cv2.perspectiveTransform(pts, inv).reshape(-1, 2)

    def project(self, pt, thin_side: str = "top"):
        x, y = self.to_rect(np.asarray(pt, dtype=float).reshape(1, 2))[0]
        u = float(x) / RECT_W
        v_down = float(y) / RECT_H
        v_thin = v_down if thin_side == "top" else 1.0 - v_down
        return u, v_thin

    def string_lines(self, thin_side: str = "top"):
        out = []
        for i in range(1, NUM_STRINGS + 1):
            v_thin = (i - 0.5) / NUM_STRINGS
            v_down = v_thin if thin_side == "top" else 1.0 - v_thin
            y = RECT_H * v_down
            out.append(tuple(self.from_rect([(0, y), (RECT_W, y)])))
        return out

    def fret_lines(self):
        out = []
        for n in range(1, self.visible_frets + 1):
            x = RECT_W * float(u_from_fret(n, self.visible_frets))
            out.append((n, tuple(self.from_rect([(x, 0), (x, RECT_H)]))))
        return out

    def blended(self, new: "Neck", alpha: float = 0.5) -> "Neck":
        return replace(new,
                       p0=self.p0 * (1 - alpha) + new.p0 * alpha,
                       p1=self.p1 * (1 - alpha) + new.p1 * alpha,
                       w0=self.w0 * (1 - alpha) + new.w0 * alpha,
                       w1=self.w1 * (1 - alpha) + new.w1 * alpha)


def neck_from_quad(quad, head_side: str = "left", conf: float = 1.0,
                   visible_frets: int = 12) -> Optional[Neck]:
    q = np.asarray(quad, dtype=float).reshape(4, 2)
    edges = [((q[i] + q[(i + 1) % 4]) / 2, float(np.linalg.norm(q[i] - q[(i + 1) % 4])))
             for i in range(4)]
    ends = edges[0::2] if edges[0][1] + edges[2][1] < edges[1][1] + edges[3][1] else edges[1::2]
    direction = np.array([-1.0, 0.0]) if head_side == "left" else np.array([1.0, 0.0])
    (m_a, w_a), (m_b, w_b) = sorted(ends, key=lambda e: -float(e[0] @ direction))
    neck = Neck(p0=m_a, p1=m_b, w0=max(w_a, 1.0), w1=max(w_b, 1.0),
                conf=float(conf), visible_frets=visible_frets)
    if neck.length < 2.0 * max(neck.w0, neck.w1):
        return None
    return neck


def fret_peaks(gray: np.ndarray, neck: Neck, min_gap: int = 10) -> np.ndarray:
    warped = cv2.warpPerspective(gray, neck.rect_matrix(), (RECT_W, RECT_H))
    prof = np.abs(cv2.Sobel(warped, cv2.CV_32F, 1, 0, ksize=3)).mean(axis=0)
    prof = np.convolve(prof, np.ones(5) / 5, mode="same")
    thr = max(prof.mean() + 0.5 * prof.std(), 30.0)
    peaks, last = [], -100
    for i in range(1, len(prof) - 1):
        if prof[i] > thr and prof[i] >= prof[i - 1] and prof[i] > prof[i + 1] and i - last >= min_gap:
            peaks.append(float(i))
            last = i
    return np.array(peaks)


def fit_visible_frets(peaks: np.ndarray, default: int, n_min: int = 5, n_max: int = 24) -> tuple[int, float]:
    if len(peaks) < 4:
        return default, math.inf
    best_n, best_err = default, math.inf
    for n_frets in range(n_min, n_max + 1):
        pred = RECT_W * u_from_fret(np.arange(1, n_frets + 1), n_frets)
        d = np.minimum(np.abs(peaks[:, None] - pred[None, :]), 6.0)
        err = 0.5 * float(d.min(axis=1).mean() + d.min(axis=0).mean())
        if err < best_err:
            best_n, best_err = n_frets, err
    return best_n, best_err
