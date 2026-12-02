"""SORT-style multi-object tracker with an alpha-beta range filter.

Association is greedy IoU matching within a class *group* (good enough at camera frame
rate and dependency-free). Each track also filters the LiDAR range with an alpha-beta
filter, which yields the range rate needed for time-to-collision.

Why groups: on real nuScenes footage YOLO often calls the same van "car" in one frame
and "truck" in the next. Matching strictly per class spawned a second track on the
same vehicle, so the HMI drew two overlapping boxes with different ids. Vehicles now
match each other, and a track's label is the majority vote of its detections.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional, Sequence

from .geometry import RangeEstimate

LABEL_GROUPS = {
    "car": "vehicle", "truck": "vehicle", "bus": "vehicle",
    "motorcycle": "two_wheeler", "bicycle": "two_wheeler",
    "person": "person",
}


def label_group(label: str) -> str:
    return LABEL_GROUPS.get(label, label)


@dataclass
class Detection:
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 (pixels)
    label: str
    score: float
    range_est: Optional[RangeEstimate] = None


def iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter == 0.0:
        return 0.0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / (area_a + area_b - inter)


@dataclass
class Track:
    id: int
    label: str
    box: tuple[float, float, float, float]
    score: float  # EMA of detector scores
    first_t: float
    last_t: float
    hits: int = 1
    misses: int = 0  # consecutive frames without a matching detection
    range_m: Optional[float] = None
    range_rate: float = 0.0  # m/s, negative = closing
    range_std_m: float = 0.0
    lateral_m: Optional[float] = None
    range_points: int = 0
    range_updates: int = 0
    _range_t: Optional[float] = field(default=None, repr=False)
    _label_votes: Counter = field(default_factory=Counter, repr=False)

    def vote_label(self, label: str) -> None:
        self._label_votes[label] += 1
        top = max(self._label_votes.values())
        # Keep the current label on a tie, so the label does not flicker.
        if self._label_votes[self.label] < top:
            self.label = self._label_votes.most_common(1)[0][0]

    @property
    def age_s(self) -> float:
        return self.last_t - self.first_t

    @property
    def ttc_s(self) -> float:
        """Time to collision under constant range rate; ``inf`` if not closing."""
        if self.range_m is None or self.range_updates < 2 or self.range_rate > -0.1:
            return math.inf
        return self.range_m / -self.range_rate


@dataclass
class TrackerConfig:
    iou_threshold: float = 0.3
    min_hits: int = 3  # frames before a track is reported (suppresses flicker)
    max_misses: int = 5  # frames a track survives without detections
    # Frames a confirmed track is still *reported* (coasting on its predicted range)
    # after a missed detection. Without this, one missed frame makes a pedestrian
    # vanish from the decision and the HMI flickers to CRUISE.
    max_coast: int = 2
    score_alpha: float = 0.4  # EMA weight of the newest detector score
    range_alpha: float = 0.5  # alpha-beta filter gains
    range_beta: float = 0.2
    max_range_rate: float = 30.0  # m/s clamp against association glitches
    time_jump_reset_s: float = 0.5  # drop all tracks if time goes back by more than this


class Tracker:
    def __init__(self, config: Optional[TrackerConfig] = None) -> None:
        self.cfg = config or TrackerConfig()
        self.tracks: list[Track] = []
        self._next_id = 1
        self._last_t: Optional[float] = None

    def update(self, detections: Sequence[Detection], t: float) -> list[Track]:
        """Advance the tracker to time ``t`` (seconds). Returns confirmed tracks."""
        if self._last_t is not None and t < self._last_t - self.cfg.time_jump_reset_s:
            # Time went backwards (a looping bag restarted): old tracks belong to another
            # moment and must not be matched with new boxes. IDs keep increasing.
            self.tracks = []
        self._last_t = t
        matches, unmatched_dets = self._associate(detections)
        matched_tracks = set()
        for ti, di in matches:
            self._update_track(self.tracks[ti], detections[di], t)
            matched_tracks.add(ti)

        for ti, track in enumerate(self.tracks):
            if ti not in matched_tracks:
                track.misses += 1
                self._predict_range(track, t)

        for di in unmatched_dets:
            d = detections[di]
            track = Track(
                id=self._next_id, label=d.label, box=d.box, score=d.score, first_t=t, last_t=t
            )
            self._next_id += 1
            track.vote_label(d.label)
            self._update_range(track, d.range_est, t)
            self.tracks.append(track)

        self.tracks = [tr for tr in self.tracks if tr.misses <= self.cfg.max_misses]
        return self.confirmed()

    def confirmed(self) -> list[Track]:
        return [
            tr for tr in self.tracks
            if tr.hits >= self.cfg.min_hits and tr.misses <= self.cfg.max_coast
        ]

    @staticmethod
    def _predict_range(tr: Track, t: float) -> None:
        """Coast the range forward at constant range rate (no measurement)."""
        if tr.range_m is not None and tr._range_t is not None and t > tr._range_t:
            tr.range_m = max(0.0, tr.range_m + tr.range_rate * (t - tr._range_t))
            tr._range_t = t

    # -- internals ---------------------------------------------------------
    def _associate(self, detections: Sequence[Detection]):
        pairs = []
        for ti, tr in enumerate(self.tracks):
            for di, d in enumerate(detections):
                if label_group(d.label) != label_group(tr.label):
                    continue
                score = iou(tr.box, d.box)
                if score >= self.cfg.iou_threshold:
                    pairs.append((score, ti, di))
        pairs.sort(reverse=True)
        used_t, used_d, matches = set(), set(), []
        for _, ti, di in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            matches.append((ti, di))
        unmatched = [di for di in range(len(detections)) if di not in used_d]
        return matches, unmatched

    def _update_track(self, tr: Track, d: Detection, t: float) -> None:
        a = self.cfg.score_alpha
        tr.box = d.box
        tr.vote_label(d.label)
        tr.score = a * d.score + (1 - a) * tr.score
        tr.hits += 1
        tr.misses = 0
        tr.last_t = t
        self._update_range(tr, d.range_est, t)

    def _update_range(self, tr: Track, r: Optional[RangeEstimate], t: float) -> None:
        if r is None:
            return
        tr.lateral_m = r.lateral_m
        tr.range_std_m = r.std_m
        tr.range_points = r.n_points
        if tr.range_m is None or tr._range_t is None:
            tr.range_m = r.range_m
            tr._range_t = t
            tr.range_updates = 1
            return
        dt = t - tr._range_t
        if dt <= 0:
            return
        predicted = tr.range_m + tr.range_rate * dt
        residual = r.range_m - predicted
        tr.range_m = predicted + self.cfg.range_alpha * residual
        rate = tr.range_rate + self.cfg.range_beta * residual / dt
        tr.range_rate = max(-self.cfg.max_range_rate, min(self.cfg.max_range_rate, rate))
        tr._range_t = t
        tr.range_updates += 1
