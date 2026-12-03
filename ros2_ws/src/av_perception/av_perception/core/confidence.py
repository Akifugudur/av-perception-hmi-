"""Confidence: track existence probability, calibration and calibration metrics.

A raw YOLO score is *not* a probability: a 0.6 box is not right 60% of the time.
For trust calibration the HMI must show a number that means what it says, so:

1. ``existence_logit`` combines evidence that a track is a real object
   (detector score, how long it has been tracked, LiDAR support).
2. ``PlattCalibrator`` maps that logit to a probability, fitted offline against
   ground truth (nuScenes annotations) instead of hand-tuned.
3. ``expected_calibration_error`` / ``reliability_curve`` measure how well
   stated confidence matches observed accuracy.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from .tracker import Track


def sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def logit(p: float, eps: float = 1e-6) -> float:
    p = min(max(p, eps), 1 - eps)
    return math.log(p / (1 - p))


def existence_logit(track: Track) -> float:
    """Evidence (in logit units) that ``track`` is a real object.

    Prior weights; the calibrator rescales this, so only the ordering must be sane.
    """
    z = logit(track.score)  # detector evidence
    z += 0.6 * math.log1p(max(track.hits - 1, 0)) - 0.6  # persistence over frames
    if track.range_points >= 3:  # independent LiDAR confirmation
        z += 0.5
    z -= 0.8 * track.misses
    return z


@dataclass
class PlattCalibrator:
    """``p = sigmoid(a * z + b)``. Identity mapping (a=1, b=0) until fitted."""

    a: float = 1.0
    b: float = 0.0

    def __call__(self, z: float) -> float:
        return sigmoid(self.a * z + self.b)

    def fit(self, z: Sequence[float], y: Sequence[int], iters: int = 100, l2: float = 1e-3):
        """Damped Newton's method on the (lightly L2-regularised) log-loss.

        Plain Newton diverges when the start is far off, e.g. logits that are 3x too
        confident: the saturated sigmoid makes the Hessian tiny and the step huge. A
        backtracking line search keeps every step a descent step.
        """
        z = np.asarray(z, dtype=float)
        y = np.asarray(y, dtype=float)
        if z.shape != y.shape or z.size == 0:
            raise ValueError("z and y must be non-empty and the same length")
        X = np.stack([z, np.ones_like(z)], axis=1)

        def loss(w):
            s = X @ w  # log(1 + e^s) - y*s, computed stably
            return float(np.sum(np.logaddexp(0.0, s) - y * s) + 0.5 * l2 * w @ w)

        w = np.array([self.a, self.b], dtype=float)
        f = loss(w)
        for _ in range(iters):
            p = 0.5 * (1.0 + np.tanh(0.5 * (X @ w)))  # sigmoid without overflow
            grad = X.T @ (p - y) + l2 * w
            H = (X * (p * (1 - p))[:, None]).T @ X + l2 * np.eye(2)
            step = np.linalg.solve(H, grad)
            t = 1.0
            while t > 1e-10:
                w_new = w - t * step
                f_new = loss(w_new)
                if f_new <= f - 1e-4 * t * grad @ step:
                    break
                t *= 0.5
            w, f = w_new, f_new
            if np.max(np.abs(t * step)) < 1e-9:
                break
        self.a, self.b = float(w[0]), float(w[1])
        return self

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def load(cls, path: str | Path) -> "PlattCalibrator":
        return cls(**json.loads(Path(path).read_text()))


def reliability_curve(probs: Sequence[float], labels: Sequence[int], n_bins: int = 10):
    """Per-bin (mean confidence, accuracy, count) for a reliability diagram."""
    probs = np.asarray(probs, dtype=float)
    labels = np.asarray(labels, dtype=float)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins = np.clip(np.digitize(probs, edges[1:-1]), 0, n_bins - 1)
    out = []
    for b in range(n_bins):
        m = bins == b
        if m.any():
            out.append((float(probs[m].mean()), float(labels[m].mean()), int(m.sum())))
        else:
            out.append((float("nan"), float("nan"), 0))
    return out


def expected_calibration_error(
    probs: Sequence[float], labels: Sequence[int], n_bins: int = 10
) -> float:
    """ECE: count-weighted mean |confidence - accuracy| over equal-width bins."""
    total = len(probs)
    if total == 0:
        return 0.0
    ece = 0.0
    for conf, acc, n in reliability_curve(probs, labels, n_bins):
        if n:
            ece += n / total * abs(conf - acc)
    return ece
