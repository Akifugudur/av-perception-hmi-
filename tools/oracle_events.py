#!/usr/bin/env python3
"""Where is the system right and where is it wrong? Error episodes per scene.

The reference ("oracle") is the *same* decision rules applied to the nuScenes
ground-truth objects instead of perception output: every annotated road user that
is visible in CAM_FRONT (visibility >= 40 %, LiDAR points > 0), with its true
distance (nearest box face), lateral offset, range rate (from the previous key
frame) and existence = 1. Differences between the oracle and what the HMI showed
(with the 1 s hold) are perception errors, not rule choices. Compared at the
annotated key frames (2 Hz).

Error episodes (>= --min-s long):
  missed       oracle CAUTION/BRAKE, HMI CRUISE
  false_alarm  oracle CRUISE, HMI CAUTION/BRAKE
  over_brake   HMI BRAKE, oracle lower
Not counted as errors (reported separately):
  warmup       a miss in the first second (the tracker needs 3 frames)
  onset_delay  a miss of <= --min-s right where the oracle hazard starts
  hold_tail    an alert of <= --min-s + 0.5 s right after the oracle hazard ended

The oracle shares the decision's straight-ahead path model, so at turns and
intersections some episodes are artefacts: every episode must be checked on the
video before a clip is used (study/clips.md).

  python tools/oracle_events.py --dataroot data/nuscenes --report events.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

from calibrate_existence import DEFAULT_OUT, REPO, box_corners, project_box_2d, replay_tracks, wxyz_transform
from decision_flicker import to_states
from nuscenes_to_rosbag2 import NuScenesLite

from av_perception.core.confidence import PlattCalibrator
from av_perception.core.decision import SEVERITY, DecisionStabilizer, ObjectState, decide
from av_perception.core.geometry import transform_points

MIN_VISIBILITY = 2  # nuScenes visibility token: 1 = 0-40 %, 2 = 40-60 %, 3 = 60-80 %, 4 = 80-100 %
KEYFRAME_DT = 0.5


def oracle_label(category: str):
    """nuScenes category -> the detector label the decision rules expect (None = ignore)."""
    if category.startswith("human.pedestrian"):
        return "person"
    if category == "vehicle.bicycle":
        return "bicycle"
    if category == "vehicle.motorcycle":
        return "motorcycle"
    if category.startswith("vehicle.") and "trailer" not in category:
        return "truck" if any(k in category for k in ("truck", "bus", "construction")) else "car"
    return None


class Oracle:
    def __init__(self, ns: NuScenesLite) -> None:
        meta = ns.dataroot / "v1.0-mini"
        load = lambda t: json.loads((meta / f"{t}.json").read_text())  # noqa: E731
        cats = {c["token"]: c["name"] for c in load("category")}
        inst = {i["token"]: cats[i["category_token"]] for i in load("instance")}
        self.by_sample: dict[str, list[dict]] = {}
        for a in load("sample_annotation"):
            label = oracle_label(inst[a["instance_token"]])
            if label and int(a["visibility_token"]) >= MIN_VISIBILITY and a["num_lidar_pts"] > 0:
                self.by_sample.setdefault(a["sample_token"], []).append({**a, "label": label})
        self.ns = ns
        self.prev: dict[str, tuple[float, float]] = {}  # instance -> (t, range)

    def states(self, cam_sd: dict, K: np.ndarray) -> list[ObjectState]:
        """Ground-truth objects of a key frame as decision inputs; ``id`` indexes by_sample."""
        ns = self.ns
        ego = ns.get("ego_pose", cam_sd["ego_pose_token"])
        cs = ns.get("calibrated_sensor", cam_sd["calibrated_sensor_token"])
        T = np.linalg.inv(wxyz_transform(ego["rotation"], ego["translation"])
                          @ wxyz_transform(cs["rotation"], cs["translation"]))
        t = cam_sd["timestamp"] * 1e-6
        out = []
        for i, a in enumerate(self.by_sample.get(cam_sd["sample_token"], [])):
            corners = transform_points(T, box_corners(a["size"], a["rotation"], a["translation"]))
            if project_box_2d(corners, K) is None or corners[:, 2].max() <= 0:
                continue
            rng = float(corners[corners[:, 2] > 0, 2].min())  # nearest face, like the LiDAR cluster
            lat = float(transform_points(T, np.array([a["translation"]]))[0, 0])
            rate = 0.0
            if a["instance_token"] in self.prev:
                t0, r0 = self.prev[a["instance_token"]]
                if 0 < t - t0 < 1.5:
                    rate = (rng - r0) / (t - t0)
            self.prev[a["instance_token"]] = (t, rng)
            ttc = rng / -rate if rate < -0.1 else math.inf
            out.append(ObjectState(id=i, label=a["label"], existence_prob=1.0, range_m=rng,
                                   range_std_m=0.0, lateral_m=lat, range_rate_mps=rate, ttc_s=ttc))
        return out


def runs(flags):
    """(start index, length) of every run of True."""
    out, n = [], 0
    for i, f in enumerate(list(flags) + [False]):
        if f:
            n += 1
        elif n:
            out.append((i - n, n))
            n = 0
    return out


def events(ts, oracle, shown, min_s: float = 1.0, warmup_s: float = 1.0) -> dict:
    """Error episodes of the shown actions against the oracle, at key frames ``ts``."""
    o = [SEVERITY[a] for a in oracle]
    s = [SEVERITY[a] for a in shown]
    min_n = max(1, round(min_s / KEYFRAME_DT))
    ep = lambda i, n: {"t": round(ts[i] - ts[0], 1), "dur_s": n * KEYFRAME_DT}  # noqa: E731
    out = {"keyframes": len(ts), "agree_pct": round(100 * float(np.mean([a == b for a, b in zip(o, s)])), 1),
           "missed": [], "false_alarm": [], "over_brake": [], "warmup": 0, "onset_delay": 0, "hold_tail": 0}
    for i, n in runs([a > 0 and b == 0 for a, b in zip(o, s)]):
        if ts[i] - ts[0] < warmup_s:
            out["warmup"] += 1
        elif n <= min_n and i > 0 and o[i - 1] == 0:
            out["onset_delay"] += 1
        elif n >= min_n:
            out["missed"].append(ep(i, n))
    for i, n in runs([a == 0 and b > 0 for a, b in zip(o, s)]):
        if n <= min_n + 1 and i > 0 and o[i - 1] > 0:
            out["hold_tail"] += 1
        elif n >= min_n:
            out["false_alarm"].append(ep(i, n))
    for i, n in runs([b == 2 and a < 2 for a, b in zip(o, s)]):
        if n >= min_n:
            out["over_brake"].append(ep(i, n))
    return out


def scene_timeline(ns, oracle: Oracle, scene: str, frames: list[dict], cal: PlattCalibrator):
    st = DecisionStabilizer()
    ts, o_act, s_act = [], [], []
    for sd, K, tracks in replay_tracks(ns, scene, frames):
        t = sd["timestamp"] * 1e-6
        shown = st.update(decide(to_states(tracks, cal)).action, t)
        if sd["is_key_frame"]:
            ts.append(t)
            o_act.append(decide(oracle.states(sd, K)).action)
            s_act.append(shown)
    return ts, o_act, s_act


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataroot", required=True)
    p.add_argument("--cache", type=Path, default=REPO / "data/calibration/detections.json")
    p.add_argument("--calibrator", type=Path, default=DEFAULT_OUT)
    p.add_argument("--min-s", type=float, default=1.0, help="shortest error episode counted (s)")
    p.add_argument("--report", type=Path, default=None)
    a = p.parse_args(argv)

    ns = NuScenesLite(a.dataroot)
    cal = PlattCalibrator.load(a.calibrator)
    data = json.loads(a.cache.read_text())["scenes"]
    desc = {s["name"]: s["description"] for s in ns.tables["scene"]}
    fmt = lambda eps: ",".join(f"{e['t']:.0f}s/{e['dur_s']:.1f}" for e in eps) or "-"  # noqa: E731
    report = {}
    print(f"{'scene':11s} {'agree':>5s}  {'missed':16s} {'false alarm':16s} {'over-brake':16s} onset/tail/warmup")
    for scene, frames in data.items():
        ts, o, s = scene_timeline(ns, Oracle(ns), scene, frames, cal)
        e = events(ts, o, s, a.min_s)
        e["description"] = desc[scene]
        e["timeline"] = [{"t": round(t - ts[0], 2), "oracle": x, "shown": y} for t, x, y in zip(ts, o, s)]
        report[scene] = e
        print(f"{scene:11s} {e['agree_pct']:4.0f}%  {fmt(e['missed']):16s} {fmt(e['false_alarm']):16s} "
              f"{fmt(e['over_brake']):16s} {e['onset_delay']}/{e['hold_tail']}/{e['warmup']}")
    if a.report:
        a.report.write_text(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
