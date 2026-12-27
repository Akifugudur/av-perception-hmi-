#!/usr/bin/env python3
"""Turn a recorded nuScenes scene into an HMI replay: real camera, real pipeline output.

Replays the cached YOLO detections (``calibrate_existence.py detect``) of one scene
through fusion, tracker, calibrated existence, decision and the 1 s alert hold, exactly
as the ROS nodes do, and writes what the HMI would have received at every CAM_FRONT
frame, plus the camera images:

  <out>/<scene>.json      demo-file format (see hmi/src/useFrames.ts), with images
  <out>/<scene>/NNNN.jpg  CAM_FRONT frames, copied from the dataset

Open it with ``?demo=replay/<scene>.json``. The output stays out of git (nuScenes
images may not be redistributed); ``tools/record_hmi_gif.py`` turns it into a GIF.

  python tools/make_replay_sequence.py --dataroot data/nuscenes --summary
  python tools/make_replay_sequence.py --dataroot data/nuscenes --scene scene-0553
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from pathlib import Path

from calibrate_existence import DEFAULT_OUT, REPO, replay_tracks
from decision_flicker import to_states
from make_demo_sequence import decision_msg, track_msg
from nuscenes_to_rosbag2 import NuScenesLite

from av_perception.core.confidence import PlattCalibrator
from av_perception.core.decision import DecisionConfig, DecisionStabilizer, decide


def ego_speeds(ts: list[float], xy: list[tuple[float, float]], half_s: float = 0.5) -> list[float]:
    """Speed of the car (m/s) at every frame from its recorded positions, over +-half_s."""
    out = []
    for t in ts:
        near = [i for i, u in enumerate(ts) if abs(u - t) <= half_s]
        a, b = near[0], near[-1]
        out.append(math.dist(xy[a], xy[b]) / (ts[b] - ts[a]) if b > a else 0.0)
    return out


def replay(ns: NuScenesLite, scene: str, frames: list[dict], cal: PlattCalibrator,
           image_dir: str | None = None) -> dict:
    """The HMI view of one scene: tracks and held decision per camera frame."""
    cfg = DecisionConfig()
    stabilizer = DecisionStabilizer()
    out, ts, xy = [], [], []
    for i, (sd, _, tracks) in enumerate(replay_tracks(ns, scene, frames)):
        t = sd["timestamp"] * 1e-6
        states = to_states(tracks, cal)
        d = decide(states, cfg)
        frame = {
            "tracks": [track_msg(tr, s.existence_prob) for tr, s in zip(tracks, states)],
            "decision": decision_msg(d, stabilizer.update(d.action, t), t, cfg),
        }
        if image_dir is not None:
            frame["image"] = f"{image_dir}/{i:04d}.jpg"
            frame["source_file"] = sd["filename"]
        out.append(frame)
        ts.append(t)
        xy.append(tuple(ns.get("ego_pose", sd["ego_pose_token"])["translation"][:2]))
    # Display only: the HMI must not say "driving" while the car stands still. The
    # decision does not use the car's own speed.
    for frame, v in zip(out, ego_speeds(ts, xy)):
        frame["ego_speed_mps"] = round(v, 2)
    fps = round((len(ts) - 1) / (ts[-1] - ts[0])) if len(ts) > 1 else 10
    return {"width": 1600, "height": 900, "fps": fps, "source": f"nuScenes {scene} replay",
            "frames": out}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataroot", required=True)
    p.add_argument("--scene", default="scene-0553")
    p.add_argument("--summary", action="store_true", help="only print the shown actions per scene")
    p.add_argument("--cache", type=Path, default=REPO / "data/calibration/detections.json")
    p.add_argument("--calibrator", type=Path, default=DEFAULT_OUT)
    p.add_argument("--out", type=Path, default=REPO / "hmi/public/replay")
    p.add_argument("--loso", type=Path, default=None,
                   help="per-scene held-out calibrators (calibrate_existence.py fit --loso-out); "
                        "use for study clips so no clip is shown with a calibrator fitted on it")
    a = p.parse_args(argv)

    ns = NuScenesLite(a.dataroot)
    cal = PlattCalibrator.load(a.calibrator)
    scenes = json.loads(a.cache.read_text())["scenes"]
    if a.summary:
        for scene, frames in scenes.items():
            shown = [f["decision"]["action"] for f in replay(ns, scene, frames, cal)["frames"]]
            print(f"{scene}: " + " ".join(f"{x}={shown.count(x)}" for x in ("CRUISE", "CAUTION", "BRAKE")))
        return 0
    if a.scene not in scenes:
        p.error(f"{a.scene} is not in {a.cache}; detected scenes: {', '.join(scenes)}")

    if a.loso is not None:
        fit = json.loads(a.loso.read_text())[a.scene]
        cal = PlattCalibrator(a=fit["a"], b=fit["b"])
        print(f"held-out calibrator for {a.scene}: a={cal.a:.3f} b={cal.b:.3f}")
    seq = replay(ns, a.scene, scenes[a.scene], cal, image_dir=f"replay/{a.scene}")
    img_dir = a.out / a.scene
    img_dir.mkdir(parents=True, exist_ok=True)
    for f in seq["frames"]:
        shutil.copyfile(Path(a.dataroot) / f.pop("source_file"), a.out / f["image"].split("/", 1)[1])
    (a.out / f"{a.scene}.json").write_text(json.dumps(seq, separators=(",", ":")))
    shown = [f["decision"]["action"] for f in seq["frames"]]
    print(f"wrote {a.out / a.scene}.json and {len(shown)} images at {seq['fps']} fps: "
          + " ".join(f"{x}={shown.count(x)}" for x in ("CRUISE", "CAUTION", "BRAKE")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
