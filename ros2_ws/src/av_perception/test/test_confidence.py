import numpy as np
import pytest

from av_perception.core.confidence import (
    PlattCalibrator,
    expected_calibration_error,
    existence_logit,
    reliability_curve,
    sigmoid,
)
from av_perception.core.tracker import Track


def make_track(score=0.7, hits=5, misses=0, points=10):
    return Track(id=1, label="person", box=(0, 0, 1, 1), score=score, first_t=0, last_t=1,
                 hits=hits, misses=misses, range_points=points)


def test_existence_monotonic_in_evidence():
    base = existence_logit(make_track())
    assert existence_logit(make_track(score=0.9)) > base
    assert existence_logit(make_track(hits=20)) > base
    assert existence_logit(make_track(points=0)) < base
    assert existence_logit(make_track(misses=2)) < base


def test_ece_perfect_and_overconfident():
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 1, 20000)
    y = (rng.uniform(0, 1, p.size) < p).astype(int)
    assert expected_calibration_error(p, y) < 0.02
    # Claim 95% on everything while being right 60% of the time.
    over = np.full(1000, 0.95)
    y_over = (np.arange(1000) < 600).astype(int)
    assert expected_calibration_error(over, y_over) == pytest.approx(0.35)


def test_reliability_curve_shape():
    curve = reliability_curve([0.05, 0.95], [0, 1], n_bins=10)
    assert len(curve) == 10
    assert curve[0][2] == 1 and curve[9][2] == 1


def test_platt_recovers_true_scaling_and_reduces_ece():
    rng = np.random.default_rng(42)
    z = rng.normal(0, 2, 5000)
    y = (rng.uniform(0, 1, z.size) < 1 / (1 + np.exp(-(0.5 * z - 1.0)))).astype(int)
    raw_ece = expected_calibration_error([sigmoid(v) for v in z], y)
    cal = PlattCalibrator().fit(z, y)
    assert cal.a == pytest.approx(0.5, abs=0.1)
    assert cal.b == pytest.approx(-1.0, abs=0.15)
    cal_ece = expected_calibration_error([cal(v) for v in z], y)
    assert cal_ece < raw_ece
    assert cal_ece < 0.03


def test_platt_save_load(tmp_path):
    c = PlattCalibrator(a=0.7, b=-0.2)
    c.save(tmp_path / "c.json")
    assert PlattCalibrator.load(tmp_path / "c.json") == c


def test_platt_fit_converges_from_far_off_start():
    """Regression: plain Newton diverged (a ~ 1e6) on logits that are 3x overconfident."""
    rng = np.random.default_rng(0)
    true_z = rng.normal(0.5, 1.5, 1500)
    y = (rng.random(1500) < 1 / (1 + np.exp(-true_z))).astype(int)
    cal = PlattCalibrator().fit(3 * true_z, y)
    assert cal.a == pytest.approx(1 / 3, abs=0.05)
    assert abs(cal.b) < 0.2
