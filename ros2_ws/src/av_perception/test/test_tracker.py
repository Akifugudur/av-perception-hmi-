import math

import pytest

from av_perception.core.geometry import RangeEstimate
from av_perception.core.tracker import Detection, Tracker, TrackerConfig, iou


def test_iou():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert iou((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(50 / 150)


def det(x, label="person", score=0.8, rng=None):
    est = RangeEstimate(range_m=rng, std_m=0.1, lateral_m=0.0, n_points=20) if rng else None
    return Detection(box=(x, 100, x + 50, 200), label=label, score=score, range_est=est)


def test_track_confirmed_after_min_hits_and_keeps_id():
    tr = Tracker(TrackerConfig(min_hits=3))
    assert tr.update([det(100)], 0.0) == []
    assert tr.update([det(102)], 0.1) == []
    out = tr.update([det(104)], 0.2)
    assert len(out) == 1
    tid = out[0].id
    assert tr.update([det(106)], 0.3)[0].id == tid


def test_labels_are_not_mixed():
    tr = Tracker(TrackerConfig(min_hits=1))
    tr.update([det(100, "person")], 0.0)
    tr.update([det(100, "car")], 0.1)
    assert len(tr.tracks) == 2


def test_track_dies_after_max_misses():
    tr = Tracker(TrackerConfig(min_hits=1, max_misses=2))
    tr.update([det(100)], 0.0)
    for i in range(3):
        tr.update([], 0.1 * (i + 1))
    assert tr.tracks == []


def test_range_rate_and_ttc_converge():
    """Object approaching at 5 m/s from 30 m, observed at 10 Hz."""
    tr = Tracker(TrackerConfig(min_hits=1))
    for k in range(40):
        t = 0.1 * k
        out = tr.update([det(100, rng=30.0 - 5.0 * t)], t)
    track = out[0]
    assert track.range_rate == pytest.approx(-5.0, abs=0.3)
    assert track.range_m == pytest.approx(30.0 - 5.0 * 3.9, abs=0.3)
    assert track.ttc_s == pytest.approx(track.range_m / 5.0, rel=0.1)


def test_single_missed_frame_does_not_drop_track():
    """A confirmed pedestrian must not vanish from the output for one missed detection."""
    tr = Tracker(TrackerConfig(min_hits=3, max_coast=2))
    for k in range(10):
        tr.update([det(100, rng=20.0 - 1.0 * k)], 0.1 * k)
    before = tr.confirmed()[0]
    r_before = before.range_m
    out = tr.update([], 1.0)  # detector missed this frame
    assert [t.id for t in out] == [before.id]
    assert out[0].range_m < r_before  # range coasted forward, still closing
    tr.update([], 1.1)
    assert tr.update([], 1.2) == []  # beyond max_coast: no longer reported


def test_static_object_has_infinite_ttc():
    tr = Tracker(TrackerConfig(min_hits=1))
    for k in range(10):
        out = tr.update([det(100, rng=15.0)], 0.1 * k)
    assert math.isinf(out[0].ttc_s)
