"""Camera/LiDAR geometry: transforms, projection and per-box range estimation.

Conventions
-----------
* Camera frame is the optical frame: x right, y down, z forward (nuScenes/ROS optical).
* Transforms are 4x4 homogeneous matrices ``T_target_source`` that map points
  expressed in ``source`` into ``target``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np


def quat_to_rot(x: float, y: float, z: float, w: float) -> np.ndarray:
    """Unit quaternion (x, y, z, w) -> 3x3 rotation matrix."""
    n = np.sqrt(x * x + y * y + z * z + w * w)
    if n == 0.0:
        raise ValueError("zero-norm quaternion")
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def make_transform(rotation: np.ndarray, translation: Sequence[float]) -> np.ndarray:
    T = np.eye(4)
    T[:3, :3] = rotation
    T[:3, 3] = np.asarray(translation, dtype=float)
    return T


def transform_points(T: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Apply a 4x4 transform to an (N, 3) array of points."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    return points @ T[:3, :3].T + T[:3, 3]


def project_points(
    K: np.ndarray, points_cam: np.ndarray, min_depth: float = 1.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Project camera-frame points with intrinsics ``K``.

    Returns ``(uv, depth, kept_xyz)`` for points in front of the camera
    (``z > min_depth``); points behind the camera are dropped.
    """
    points_cam = np.asarray(points_cam, dtype=float).reshape(-1, 3)
    keep = points_cam[:, 2] > min_depth
    pts = points_cam[keep]
    if pts.size == 0:
        return np.zeros((0, 2)), np.zeros(0), np.zeros((0, 3))
    uvw = pts @ np.asarray(K, dtype=float).reshape(3, 3).T
    uv = uvw[:, :2] / uvw[:, 2:3]
    return uv, pts[:, 2], pts


class StaticTransformTree:
    """Minimal static TF tree: ``add`` parent->child transforms, ``lookup`` any pair.

    Stands in for tf2's buffer for the static extrinsics only, so the fusion node does
    not have to listen to the dynamic /tf (whose timestamps jump back each time a
    looping bag restarts).
    """

    def __init__(self) -> None:
        self._parent: dict[str, tuple[str, np.ndarray]] = {}  # child -> (parent, T_parent_child)

    def add(self, parent: str, child: str, T_parent_child: np.ndarray) -> None:
        self._parent[child] = (parent, np.asarray(T_parent_child, dtype=float))

    def _to_root(self, frame: str) -> tuple[str, np.ndarray]:
        T = np.eye(4)
        seen = set()
        while frame in self._parent:
            if frame in seen:
                raise ValueError(f"cycle in transform tree at {frame!r}")
            seen.add(frame)
            parent, T_pc = self._parent[frame]
            T = T_pc @ T
            frame = parent
        return frame, T

    def lookup(self, target: str, source: str) -> Optional[np.ndarray]:
        """``T_target_source``, or ``None`` if the frames are not connected (yet)."""
        root_t, T_root_target = self._to_root(target)
        root_s, T_root_source = self._to_root(source)
        if root_t != root_s:
            return None
        return np.linalg.inv(T_root_target) @ T_root_source


@dataclass(frozen=True)
class RangeEstimate:
    """Distance to an object, measured from LiDAR points inside its image box."""

    range_m: float  # longitudinal distance along the camera axis (z)
    std_m: float  # spread of the supporting points: a crude measurement uncertainty
    lateral_m: float  # signed lateral offset of the object's centre (x, + = right)
    n_points: int


def _first_dense_cluster(depths: np.ndarray, gap_m: float, min_points: int) -> np.ndarray:
    """Indices (into sorted order) of the nearest cluster with >= ``min_points``.

    A box around a pedestrian also contains road and background points behind it.
    Taking the nearest *dense* cluster (rather than the median of everything) picks
    the object itself, while a single stray point in front cannot win on its own.
    """
    order = np.argsort(depths)
    d = depths[order]
    start = 0
    for i in range(1, len(d) + 1):
        if i == len(d) or d[i] - d[i - 1] > gap_m:
            if i - start >= min_points:
                return order[start:i]
            start = i
    return np.zeros(0, dtype=int)


def estimate_box_range(
    uv: np.ndarray,
    xyz: np.ndarray,
    box: Sequence[float],
    shrink: float = 0.2,
    min_points: int = 3,
    gap_m: float = 1.0,
) -> Optional[RangeEstimate]:
    """Estimate the distance of the object inside ``box`` = (x1, y1, x2, y2).

    The box is shrunk by ``shrink`` (fraction of its size, per side) so that edge
    points that belong to the background are less likely to be used.
    """
    x1, y1, x2, y2 = (float(v) for v in box)
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0 or len(uv) == 0:
        return None
    sx, sy = w * shrink, h * shrink
    inside = (
        (uv[:, 0] >= x1 + sx)
        & (uv[:, 0] <= x2 - sx)
        & (uv[:, 1] >= y1 + sy)
        & (uv[:, 1] <= y2 - sy)
    )
    pts = xyz[inside]
    if len(pts) < min_points:
        return None
    idx = _first_dense_cluster(pts[:, 2], gap_m=gap_m, min_points=min_points)
    if len(idx) == 0:
        return None
    cluster = pts[idx]
    return RangeEstimate(
        range_m=float(np.median(cluster[:, 2])),
        std_m=float(np.std(cluster[:, 2])),
        lateral_m=float(np.median(cluster[:, 0])),
        n_points=int(len(cluster)),
    )
