#!/usr/bin/env python3
"""How much does the shown decision flicker on real data, and what does a hold cost?

Replays the cached YOLO detections (from ``calibrate_existence.py detect``) through
fusion, tracker, calibrated existence and the decision, for every nuScenes mini
scene, and compares the raw argmax with the asymmetric ``DecisionStabilizer`` at
several hold times.

  python tools/decision_flicker.py --dataroot data/nuscenes
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Sequence

from calibrate_existence import DEFAULT_OUT, REPO, replay_tracks
from nuscenes_to_rosbag2 import NuScenesLite

from av_perception.core.confidence import PlattCalibrator, existence_logit
from av_perception.core.decision import (
    SEVERITY,
    DecisionStabilizer,
    ObjectState,
    StabilizerConfig,
    decide,
)

SHORT_S = 1.0  # an alert state shown for less than this is counted as a "blink"


def to_states(tracks, cal: PlattCalibrator) -> list[ObjectState]:
    out = []
    for tr in tracks:
        has_range = tr.range_m is not None and tr.lateral_m is not None
        out.append(ObjectState(
            id=tr.id, label=tr.label, existence_prob=cal(existence_logit(tr)),
            range_m=tr.range_m if has_range else None, range_std_m=tr.range_std_m,
            lateral_m=tr.lateral_m if has_range else None,
            range_rate_mps=tr.range_rate, ttc_s=tr.ttc_s))
    return out


def episodes(ts: Sequence[float], actions: Sequence[str]):
    """(action, start, end) runs; the last run ends at the last frame."""
    runs, start = [], 0
    for i in range(1, len(actions) + 1):
        if i == len(actions) or actions[i] != actions[start]:
            end = ts[i] if i < len(actions) else ts[-1]
            runs.append((actions[start], ts[start], end))
            start = i
    return runs


def flicker_metrics(scenes: dict[str, tuple[list[float], list[str]]], shown_by_scene) -> dict:
    """Switches/min, blinks/min, escalation delay and held fraction of a shown sequence."""
    minutes = switches = blinks = held = n = 0
    esc_delays = []
    for scene, (ts, raw) in scenes.items():
        shown = shown_by_scene[scene]
        minutes += (ts[-1] - ts[0]) / 60
        runs = episodes(ts, shown)
        switches += len(runs) - 1
        # an alert (non-CRUISE) episode that ends within SHORT_S, not at the scene end
        blinks += sum(1 for a, s, e in runs[:-1] if a != "CRUISE" and e - s < SHORT_S)
        held += sum(1 for r, s in zip(raw, shown) if SEVERITY[s] > SEVERITY[r])
        n += len(raw)
        for i in range(1, len(raw)):
            if SEVERITY[raw[i]] > SEVERITY[raw[i - 1]]:  # raw escalates at frame i
                j = i
                while j < len(raw) and SEVERITY[shown[j]] < SEVERITY[raw[i]]:
                    j += 1
                esc_delays.append((ts[j] - ts[i]) if j < len(raw) else math.inf)
    return {
        "switches_per_min": switches / minutes,
        "blinks_per_min": blinks / minutes,
        "max_escalation_delay_s": max(esc_delays) if esc_delays else 0.0,
        "held_frames_pct": 100 * held / n,
        "minutes": minutes,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataroot", required=True)
    p.add_argument("--cache", type=Path, default=REPO / "data/calibration/detections.json")
    p.add_argument("--calibrator", type=Path, default=DEFAULT_OUT)
    p.add_argument("--holds", type=float, nargs="*", default=[0.0, 0.5, 1.0, 1.5, 2.0])
    p.add_argument("--report", type=Path, default=None)
    a = p.parse_args(argv)

    ns = NuScenesLite(a.dataroot)
    cal = PlattCalibrator.load(a.calibrator)
    data = json.loads(a.cache.read_text())
    scenes = {}
    for scene, frames in data["scenes"].items():
        ts, raw = [], []
        for sd, _, tracks in replay_tracks(ns, scene, frames):
            ts.append(sd["timestamp"] * 1e-6)
            raw.append(decide(to_states(tracks, cal)).action)
        scenes[scene] = (ts, raw)
        print(f"{scene}: " + " ".join(f"{x}={raw.count(x)}" for x in ("CRUISE", "CAUTION", "BRAKE")))

    report = {}
    print(f"\n{'hold':>5s} {'switch/min':>10s} {'blinks/min':>10s} {'max esc. delay':>14s} {'held %':>7s}")
    for hold in a.holds:
        shown = {}
        for scene, (ts, raw) in scenes.items():
            st = DecisionStabilizer(StabilizerConfig(hold_s=hold))
            shown[scene] = [st.update(r, t) for r, t in zip(raw, ts)]
        m = flicker_metrics(scenes, shown)
        report[str(hold)] = m
        print(f"{hold:5.1f} {m['switches_per_min']:10.1f} {m['blinks_per_min']:10.1f} "
              f"{m['max_escalation_delay_s']:13.2f}s {m['held_frames_pct']:6.1f}%")
    print(f"\n{next(iter(report.values()))['minutes']:.1f} minutes of driving")
    if a.report:
        a.report.write_text(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
