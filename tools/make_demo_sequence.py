#!/usr/bin/env python3
"""Generate hmi/public/demo.json: a closed-loop synthetic scenario run through the real core.

Only perception is simulated (noisy boxes, ranges, detector scores). Tracking,
range filtering, TTC, existence confidence and the decision all come from
``av_perception.core``, and the simulated ego vehicle reacts to the decision
(brakes on BRAKE, coasts on CAUTION). The HMI demo mode replays the result, so the
HMI can be shown and studied without ROS, a GPU or the dataset.

Scenario: ego at 8 m/s; a pedestrian on the right kerb starts crossing; a parked
car on the right; an unreliable far-left detection that flickers.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ros2_ws/src/av_perception"))

from av_perception.core.confidence import PlattCalibrator, existence_logit  # noqa: E402
from av_perception.core.decision import (  # noqa: E402
    BRAKE,
    CAUTION,
    DecisionConfig,
    DecisionStabilizer,
    ObjectState,
    decide,
)
from av_perception.core.geometry import RangeEstimate  # noqa: E402
from av_perception.core.tracker import Detection, Tracker  # noqa: E402

W, H = 1600, 900
FX, CX, CY = 1266.0, 816.0, 491.0
CAM_HEIGHT = 1.5
SIZES = {"person": (0.6, 1.75), "car": (1.9, 1.5)}


def track_msg(tr, existence_prob: float) -> dict:
    """A tracker track as an av_interfaces/TrackedObject dict (as rosbridge sends it)."""
    has_range = tr.range_m is not None and tr.lateral_m is not None
    return {
        "id": tr.id, "label": tr.label, "score": round(tr.score, 3),
        "existence_prob": round(existence_prob, 3), "bbox": [round(v, 1) for v in tr.box],
        "has_range": has_range,
        "range_m": round(tr.range_m, 2) if has_range else -1.0,
        "range_std_m": round(tr.range_std_m, 2),
        "lateral_m": round(tr.lateral_m, 2) if has_range else 0.0,
        "range_rate_mps": round(tr.range_rate, 2),
        "ttc_s": -1.0 if math.isinf(tr.ttc_s) else round(tr.ttc_s, 2),
        "hits": tr.hits,
    }


def decision_msg(d, action: str, t: float, cfg: DecisionConfig) -> dict:
    """A decision as an av_interfaces/Decision dict; ``action`` is the shown (held) one."""
    probs = {"CRUISE": d.p_cruise, "CAUTION": d.p_caution, "BRAKE": d.p_brake}
    stamp = {"sec": int(t), "nanosec": int(round((t - int(t)) * 1e9))}
    return {
        "header": {"stamp": stamp, "frame_id": "CAM_FRONT"},
        "action": action, "raw_action": d.action,
        "confidence": round(probs[action], 3),
        "p_cruise": round(d.p_cruise, 3), "p_caution": round(d.p_caution, 3),
        "p_brake": round(d.p_brake, 3),
        "primary_track_id": d.primary.id if d.primary else -1,
        "reasons": d.reasons,
        "range_m": round(d.range_m, 2) if d.range_m is not None else -1.0,
        "ttc_s": -1.0 if math.isinf(d.ttc_s) else round(d.ttc_s, 2),
        "predicted_range_m": round(d.predicted_range_m, 2)
        if d.predicted_range_m is not None else -1.0,
        "horizon_s": cfg.projection_horizon_s,
    }


def project_box(lat: float, rng: float, label: str):
    w, h = SIZES[label]
    if rng < 1.0:
        return None
    u1, u2 = FX * (lat - w / 2) / rng + CX, FX * (lat + w / 2) / rng + CX
    v1, v2 = FX * (CAM_HEIGHT - h) / rng + CY, FX * CAM_HEIGHT / rng + CY
    x1, y1, x2, y2 = max(u1, 0), max(v1, 0), min(u2, W), min(v2, H)
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    return (x1, y1, x2, y2)


def simulate(seconds: float = 16.0, fps: int = 10, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    dt = 1.0 / fps
    tracker = Tracker()
    cal = PlattCalibrator()
    cfg = DecisionConfig()
    stabilizer = DecisionStabilizer()

    v_ego, v_max = 10.0, 10.0
    # World objects: range/lateral relative to the ego camera.
    ped = {"label": "person", "range": 58.0, "lat": 4.5, "score": 0.85}
    car = {"label": "car", "range": 30.0, "lat": 4.2, "score": 0.9}
    ghost = {"label": "person", "range": 28.0, "lat": -6.5, "score": 0.38}
    action = "CRUISE"
    frames = []

    for k in range(int(seconds * fps)):
        t = k * dt
        # Ego reacts to the previous decision.
        accel = -6.0 if action == BRAKE else (-0.5 if action == CAUTION else 1.2)
        v_ego = min(v_max, max(0.0, v_ego + accel * dt))
        for o in (ped, car, ghost):
            o["range"] -= v_ego * dt
        if t >= 2.0:
            ped["lat"] -= 1.3 * dt  # walks right -> left across the road

        dets = []
        for o, p_seen in ((ped, 0.97), (car, 0.95), (ghost, 0.55)):
            box = project_box(o["lat"], o["range"], o["label"])
            if box is None or rng.uniform() > p_seen:
                continue
            noisy = tuple(float(v + rng.normal(0, 2.0)) for v in box)
            measured = RangeEstimate(
                range_m=float(o["range"] + rng.normal(0, 0.15)),
                std_m=0.15,
                lateral_m=float(o["lat"] + rng.normal(0, 0.08)),
                n_points=int(np.clip(400 / max(o["range"], 1), 0, 60)),
            )
            score = float(np.clip(o["score"] + rng.normal(0, 0.05), 0.05, 0.99))
            dets.append(Detection(box=noisy, label=o["label"], score=score,
                                  range_est=measured if measured.n_points >= 3 else None))

        tracks = tracker.update(dets, t)
        states, track_msgs = [], []
        for tr in tracks:
            p = cal(existence_logit(tr))
            has_range = tr.range_m is not None and tr.lateral_m is not None
            states.append(ObjectState(
                id=tr.id, label=tr.label, existence_prob=p,
                range_m=tr.range_m if has_range else None, range_std_m=tr.range_std_m,
                lateral_m=tr.lateral_m if has_range else None,
                range_rate_mps=tr.range_rate, ttc_s=tr.ttc_s))
            track_msgs.append(track_msg(tr, p))
        d = decide(states, cfg)
        action = stabilizer.update(d.action, t)  # the simulated car follows the held action
        frames.append({
            "tracks": track_msgs,
            "decision": decision_msg(d, action, t, cfg),
            "ego_speed_mps": round(v_ego, 2),
        })
    return {"width": W, "height": H, "fps": fps, "frames": frames}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path,
                   default=Path(__file__).resolve().parents[1] / "hmi/public/demo.json")
    a = p.parse_args()
    seq = simulate()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(seq, separators=(",", ":")))
    actions = [f["decision"]["action"] for f in seq["frames"]]
    raw = [f["decision"]["raw_action"] for f in seq["frames"]]
    print(f"  {sum(a != r for a, r in zip(actions, raw))} frames held above the raw action")
    print(f"wrote {a.out} ({len(actions)} frames)")
    for name in ("CRUISE", "CAUTION", "BRAKE"):
        print(f"  {name:8s} {actions.count(name):4d} frames")
    return 0


if __name__ == "__main__":
    sys.exit(main())
