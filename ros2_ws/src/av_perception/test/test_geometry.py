import numpy as np
import pytest

from av_perception.core.geometry import (
    estimate_box_range,
    make_transform,
    project_points,
    quat_to_rot,
    transform_points,
)

K = np.array([[1000.0, 0, 800], [0, 1000.0, 450], [0, 0, 1]])


def test_identity_quaternion():
    np.testing.assert_allclose(quat_to_rot(0, 0, 0, 1), np.eye(3))


def test_quaternion_90deg_about_z():
    s = np.sqrt(0.5)
    R = quat_to_rot(0, 0, s, s)
    np.testing.assert_allclose(R @ [1, 0, 0], [0, 1, 0], atol=1e-12)


def test_transform_points_roundtrip():
    T = make_transform(quat_to_rot(0.1, 0.2, 0.3, 0.9), [1, -2, 3])
    pts = np.random.default_rng(0).normal(size=(10, 3))
    back = transform_points(np.linalg.inv(T), transform_points(T, pts))
    np.testing.assert_allclose(back, pts, atol=1e-12)


def test_projection_drops_points_behind_camera():
    pts = np.array([[0, 0, 10.0], [0, 0, -5.0], [1, 0, 0.5]])
    uv, depth, kept = project_points(K, pts)
    assert len(uv) == 1
    np.testing.assert_allclose(uv[0], [800, 450])
    assert depth[0] == 10.0


def _object_with_background(obj_depth=8.0, bg_depth=30.0):
    """Points on an object (in front) plus road/background points behind it."""
    rng = np.random.default_rng(1)
    obj = np.column_stack(
        [rng.uniform(-0.3, 0.3, 40), rng.uniform(-0.8, 0.8, 40), obj_depth + rng.normal(0, 0.05, 40)]
    )
    bg = np.column_stack(
        [rng.uniform(-1.5, 1.5, 80), rng.uniform(-1.5, 1.5, 80), bg_depth + rng.normal(0, 0.5, 80)]
    )
    return np.vstack([obj, bg])


def test_box_range_picks_object_not_background():
    uv, _, xyz = project_points(K, _object_with_background())
    box = (800 - 60, 450 - 140, 800 + 60, 450 + 140)
    r = estimate_box_range(uv, xyz, box)
    assert r is not None
    assert r.range_m == pytest.approx(8.0, abs=0.1)
    assert abs(r.lateral_m) < 0.2


def test_box_range_ignores_single_stray_point():
    pts = np.vstack([_object_with_background(), [[0.0, 0.0, 2.0]]])  # one noise point
    uv, _, xyz = project_points(K, pts)
    r = estimate_box_range(uv, xyz, (740, 310, 860, 590))
    assert r.range_m == pytest.approx(8.0, abs=0.1)


def test_box_range_none_without_support():
    uv, _, xyz = project_points(K, _object_with_background())
    assert estimate_box_range(uv, xyz, (0, 0, 50, 50)) is None
    assert estimate_box_range(uv, xyz, (10, 10, 5, 5)) is None
