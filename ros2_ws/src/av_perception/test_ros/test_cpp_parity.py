"""The C++ core (av_perception_cpp) must compute exactly what the Python core does.

Random scenarios with several objects, missed detections, car/truck label flips,
ghost boxes, objects without LiDAR support and a bag-loop time jump go through the
Python core and through the C++ ``tracker_replay`` driver (projection, range
estimation, tracker, existence confidence). Every reported field must agree.

Needs a built workspace:  source ros2_ws/install/setup.bash
"""
import math
import subprocess
from pathlib import Path

import numpy as np
import pytest

from av_perception.core.confidence import PlattCalibrator, existence_logit
from av_perception.core.geometry import estimate_box_range, project_points
from av_perception.core.tracker import Detection, Tracker

K = np.array([[1266.0, 0.0, 816.0], [0.0, 1266.0, 491.0], [0.0, 0.0, 1.0]])
CAL = PlattCalibrator(a=0.7594342125376733, b=-0.4520216931019666)
CAM_H = 1.5


def cpp_executable(name: str) -> Path:
    ament = pytest.importorskip("ament_index_python.packages")
    try:
        prefix = ament.get_package_prefix("av_perception_cpp")
    except ament.PackageNotFoundError:
        pytest.skip("av_perception_cpp is not built")
    return Path(prefix) / "lib" / "av_perception_cpp" / name


def scenario(seed: int, n_frames: int = 150):
    rng = np.random.default_rng(seed)
    objects = []
    for _ in range(7):
        label = rng.choice(["person", "car", "bicycle"])
        w, h = {"person": (0.6, 1.75), "car": (1.9, 1.5), "bicycle": (0.7, 1.7)}[label]
        objects.append(dict(label=label, w=w, h=h, lat=rng.uniform(-6, 6), z0=rng.uniform(8, 45),
                            vz=rng.uniform(-8, 1), score=rng.uniform(0.3, 0.95),
                            start=int(rng.integers(0, 60)), end=int(rng.integers(70, n_frames)),
                            lidar=rng.random() > 0.15))
    frames = []
    for k in range(n_frames):
        # At k = 100 the "bag" loops: time jumps back and the tracker must reset.
        t = 1000.0 + 0.1 * k if k < 100 else 500.0 + 0.1 * (k - 100)
        dets, pts = [], []
        for o in objects:
            if not o["start"] <= k < o["end"]:
                continue
            z = o["z0"] + o["vz"] * 0.1 * (k - o["start"])
            if z < 3.0:
                continue
            if o["lidar"]:
                n = int(rng.integers(0, 40))
                pts += np.column_stack([o["lat"] + rng.uniform(-0.4, 0.4, n) * o["w"],
                                        CAM_H - rng.uniform(0.1, 0.9, n) * o["h"],
                                        z + rng.normal(0, 0.08, n)]).tolist()
            if rng.random() < 0.15:
                continue  # missed detection
            u1, u2 = K[0, 0] * (o["lat"] - o["w"] / 2) / z + K[0, 2], K[0, 0] * (o["lat"] + o["w"] / 2) / z + K[0, 2]
            v1, v2 = K[1, 1] * (CAM_H - o["h"]) / z + K[1, 2], K[1, 1] * CAM_H / z + K[1, 2]
            box = tuple(float(v + rng.normal(0, 2.5)) for v in (u1, v1, u2, v2))
            label = o["label"]
            if label == "car":
                label = "truck" if rng.random() < 0.3 else "car"
            score = float(np.clip(o["score"] + rng.normal(0, 0.05), 0.05, 0.99))
            dets.append((box, str(label), score))
        if rng.random() < 0.2:  # ghost box
            x, y = rng.uniform(0, 1500), rng.uniform(0, 800)
            dets.append(((x, y, x + rng.uniform(10, 100), y + rng.uniform(10, 100)), "person",
                         float(rng.uniform(0.25, 0.4))))
        pts += np.column_stack([rng.uniform(-20, 20, 300), rng.uniform(-2, 2, 300),
                                rng.uniform(-10, 80, 300)]).tolist()  # background, some behind
        frames.append((t, dets, pts))
    return frames


def run_python(frames):
    tracker, out = Tracker(), []
    for t, dets, pts in frames:
        uv, _, xyz = project_points(K, np.array(pts, dtype=float).reshape(-1, 3))
        tracks = tracker.update([Detection(box=b, label=lab, score=s, range_est=estimate_box_range(uv, xyz, b))
                                 for b, lab, s in dets], t)
        rows = []
        for tr in tracks:
            has_range = tr.range_m is not None and tr.lateral_m is not None
            rows.append(dict(id=tr.id, label=tr.label, hits=tr.hits, misses=tr.misses, has_range=has_range,
                             nums=[tr.score, *tr.box, tr.range_m if has_range else -1.0, tr.range_rate,
                                   tr.range_std_m, tr.lateral_m if has_range else 0.0, tr.ttc_s,
                                   CAL(existence_logit(tr))]))
        out.append((t, rows))
    return out


def run_cpp(frames):
    lines = [f"calib {CAL.a!r} {CAL.b!r}", "K " + " ".join(repr(float(v)) for v in K.ravel())]
    for t, dets, pts in frames:
        lines.append(f"frame {t!r} {len(dets)} {len(pts)}")
        lines += [f"det {b[0]!r} {b[1]!r} {b[2]!r} {b[3]!r} {lab} {s!r}" for b, lab, s in dets]
        lines += [f"pt {x!r} {y!r} {z!r}" for x, y, z in pts]
    res = subprocess.run([str(cpp_executable("tracker_replay"))], input="\n".join(lines) + "\n",
                         capture_output=True, text=True, check=True, timeout=60)
    out, rows = [], None
    for line in res.stdout.splitlines():
        f = line.split()
        if f[0] == "frame":
            rows = []
            out.append((float(f[1]), rows))
        else:
            rows.append(dict(id=int(f[1]), label=f[2], hits=int(f[8]), misses=int(f[9]), has_range=f[10] == "1",
                             nums=[float(v) for v in f[3:8] + f[11:]]))
    return out


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_cpp_core_matches_python_core(seed):
    frames = scenario(seed)
    py, cpp = run_python(frames), run_cpp(frames)
    assert len(py) == len(cpp) == len(frames)
    reported = with_range = 0
    for (t_py, rows_py), (t_cpp, rows_cpp) in zip(py, cpp):
        assert t_py == t_cpp
        assert [(r["id"], r["label"], r["hits"], r["misses"], r["has_range"]) for r in rows_py] == \
               [(r["id"], r["label"], r["hits"], r["misses"], r["has_range"]) for r in rows_cpp], f"t={t_py}"
        for a, b in zip(rows_py, rows_cpp):
            for x, y in zip(a["nums"], b["nums"]):
                assert (math.isinf(x) and x == y) or x == pytest.approx(y, rel=1e-9, abs=1e-9), f"t={t_py} id={a['id']}"
        reported += len(rows_py)
        with_range += sum(r["has_range"] for r in rows_py)
    # The scenario must actually exercise tracking and LiDAR ranging.
    assert reported > 100 and with_range > 50
