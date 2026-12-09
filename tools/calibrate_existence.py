#!/usr/bin/env python3
"""Fit the existence-probability calibrator against nuScenes ground truth.

The HMI shows "Fairly sure, 84%". For trust calibration that number has to be right
84% of the time, so the Platt calibrator in ``core/confidence.py`` is fitted here,
offline, on nuScenes annotations instead of being hand-tuned.

Two stages, so YOLO runs only once:

  detect  YOLO on every CAM_FRONT frame of the chosen scenes (same settings as the
          detector node) -> a JSON cache of boxes. Needs ultralytics.
  fit     Replays the cache through the *real* fusion code (LiDAR range) and tracker,
          then labels every reported track at the 2 Hz key frames:
            y = 1  the track's box matches a projected ground-truth box
                   (IoU >= 0.5, compatible class, one-to-one), else y = 0.
          Platt is evaluated with leave-one-scene-out cross-validation, so every
          reported number comes from scenes the calibrator never saw. The final
          calibrator is then fitted on all scenes and saved. Needs only numpy.

  docker compose --profile tools run --rm calibrate
  # or, step by step:
  python tools/calibrate_existence.py detect --dataroot data/nuscenes --cache data/calibration/detections.json
  python tools/calibrate_existence.py fit    --dataroot data/nuscenes --cache data/calibration/detections.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "ros2_ws/src/av_perception"))
sys.path.insert(0, str(REPO / "tools"))

from av_perception.core.confidence import (  # noqa: E402
    PlattCalibrator,
    expected_calibration_error,
    existence_logit,
    reliability_curve,
    sigmoid,
)
from av_perception.core.decision import RELEVANT_LABELS  # noqa: E402
from av_perception.core.geometry import (  # noqa: E402
    estimate_box_range,
    make_transform,
    project_points,
    quat_to_rot,
    transform_points,
)
from av_perception.core.tracker import Detection, Tracker, iou, label_group  # noqa: E402
from nuscenes_to_rosbag2 import CAMERA, LIDAR, NuScenesLite, read_lidar_bin  # noqa: E402

IMG_W, IMG_H = 1600, 900
IOU_MATCH = 0.5
DEFAULT_OUT = REPO / "ros2_ws/src/av_perception/config/existence_platt.json"
DEFAULT_SVG = REPO / "docs/reliability.svg"


# --- ground truth ------------------------------------------------------------

def gt_group(category: str) -> Optional[str]:
    """nuScenes category -> tracker label group (None: not something we detect)."""
    if category.startswith("human.pedestrian"):
        return "person"
    if category in ("vehicle.bicycle", "vehicle.motorcycle"):
        return "two_wheeler"
    if category.startswith("vehicle."):
        return "vehicle"  # car, truck, bus, trailer, construction, emergency
    return None


def compatible(track_label: str, gt: str) -> bool:
    g = label_group(track_label)
    # nuScenes annotates a cyclist as the bicycle (rider is an attribute), while
    # YOLO usually boxes the rider as "person": both describe the same road user.
    return g == gt or {g, gt} == {"person", "two_wheeler"}


def wxyz_transform(rotation_wxyz, translation) -> np.ndarray:
    w, x, y, z = rotation_wxyz
    return make_transform(quat_to_rot(x, y, z, w), translation)


def box_corners(size_wlh, rotation_wxyz, translation) -> np.ndarray:
    """The 8 corners (8, 3) of a nuScenes box in its parent frame."""
    w, l, h = size_wlh
    x = np.array([1, 1, 1, 1, -1, -1, -1, -1]) * l / 2
    y = np.array([1, -1, -1, 1, 1, -1, -1, 1]) * w / 2
    z = np.array([1, 1, -1, -1, 1, 1, -1, -1]) * h / 2
    return transform_points(wxyz_transform(rotation_wxyz, translation), np.stack([x, y, z], 1))


_EDGES = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
          (0, 4), (1, 5), (2, 6), (3, 7)]


def project_box_2d(corners_cam: np.ndarray, K: np.ndarray, near: float = 0.5,
                   width: int = IMG_W, height: int = IMG_H):
    """Image-plane bounding box of a 3D box given in camera coordinates.

    Edges that cross the near plane are clipped there, so a car half beside the ego
    vehicle still gets the part of its box that is in view. Returns None if the box
    is behind the camera or entirely outside the image.
    """
    pts = [c for c in corners_cam if c[2] >= near]
    for i, j in _EDGES:
        a, b = corners_cam[i], corners_cam[j]
        if (a[2] - near) * (b[2] - near) < 0:
            t = (near - a[2]) / (b[2] - a[2])
            pts.append(a + t * (b - a))
    if not pts:
        return None
    uv, _, _ = project_points(K, np.array(pts), min_depth=near - 1e-6)
    x1, y1 = np.clip(uv.min(0), 0, [width, height])
    x2, y2 = np.clip(uv.max(0), 0, [width, height])
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return (float(x1), float(y1), float(x2), float(y2))


def match_tracks(track_boxes: Sequence, track_labels: Sequence[str],
                 gt_boxes: Sequence, gt_groups: Sequence[str], thr: float = IOU_MATCH):
    """Greedy one-to-one matching by IoU; returns y (1 = real object) per track.

    One-to-one: a second track on an already matched object is a duplicate, i.e. a
    box that does not correspond to a distinct real object, so it counts as 0.
    """
    pairs = sorted(
        ((iou(tb, gb), ti, gi)
         for ti, (tb, tl) in enumerate(zip(track_boxes, track_labels))
         for gi, (gb, gg) in enumerate(zip(gt_boxes, gt_groups))
         if compatible(tl, gg)),
        reverse=True)
    y = [0] * len(track_boxes)
    used_g = set()
    for s, ti, gi in pairs:
        if s < thr:
            break
        if y[ti] or gi in used_g:
            continue
        y[ti] = 1
        used_g.add(gi)
    return y


class GroundTruth:
    def __init__(self, ns: NuScenesLite) -> None:
        meta = ns.dataroot / "v1.0-mini"
        load = lambda t: json.loads((meta / f"{t}.json").read_text())  # noqa: E731
        cats = {c["token"]: c["name"] for c in load("category")}
        inst = {i["token"]: cats[i["category_token"]] for i in load("instance")}
        self.by_sample: dict[str, list[dict]] = {}
        for a in load("sample_annotation"):
            g = gt_group(inst[a["instance_token"]])
            if g is not None:
                self.by_sample.setdefault(a["sample_token"], []).append({**a, "group": g})
        self.ns = ns

    def boxes(self, cam_sd: dict, K: np.ndarray):
        """Projected 2D boxes and groups of all annotated road users in a key frame."""
        ns = self.ns
        ego = ns.get("ego_pose", cam_sd["ego_pose_token"])
        cs = ns.get("calibrated_sensor", cam_sd["calibrated_sensor_token"])
        T_cam_global = np.linalg.inv(wxyz_transform(ego["rotation"], ego["translation"])
                                     @ wxyz_transform(cs["rotation"], cs["translation"]))
        out_boxes, out_groups = [], []
        for a in self.by_sample.get(cam_sd["sample_token"], []):
            corners = transform_points(T_cam_global,
                                       box_corners(a["size"], a["rotation"], a["translation"]))
            b = project_box_2d(corners, K)
            if b is not None:
                out_boxes.append(b)
                out_groups.append(a["group"])
        return out_boxes, out_groups


# --- stage 1: detect ------------------------------------------------------------

def default_scenes(ns: NuScenesLite) -> list[str]:
    return ns.scene_names()


def detect(dataroot: str, cache: Path, scenes: Sequence[str], model: str, device: str,
           conf: float) -> None:
    import cv2  # noqa: F401  (ultralytics needs it; fail early with a clear error)
    from ultralytics import YOLO

    ns = NuScenesLite(dataroot)
    yolo = YOLO(model)
    out = {"model": model, "conf": conf, "agnostic_nms": True, "scenes": {}}
    for scene in scenes:
        frames = []
        for sd in ns.scene_sample_data(scene, channels=(CAMERA,)):
            r = yolo.predict(str(ns.dataroot / sd["filename"]), conf=conf, device=device or None,
                             agnostic_nms=True, verbose=False)[0]
            dets = []
            for xyxy, cls, score in zip(r.boxes.xyxy.cpu().numpy(),
                                        r.boxes.cls.cpu().numpy().astype(int),
                                        r.boxes.conf.cpu().numpy()):
                label = r.names[int(cls)]
                if label in RELEVANT_LABELS:
                    dets.append([*(round(float(v), 1) for v in xyxy), round(float(score), 4), label])
            frames.append({"token": sd["token"], "dets": dets})
        out["scenes"][scene] = frames
        print(f"{scene}: {len(frames)} frames", flush=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out))


# --- stage 2: replay + label -----------------------------------------------------

@dataclass
class Sample:
    scene: str
    z: float  # existence logit
    score: float  # tracker's smoothed detector score
    y: int


def replay_tracks(ns: NuScenesLite, scene: str, frames: list[dict]):
    """Run fusion + tracker over a scene exactly like the ROS node.

    Yields ``(camera sample_data, K, reported tracks)`` for every camera frame.
    """
    lidar = [sd for sd in ns.scene_sample_data(scene, channels=(LIDAR,))]
    lidar_t = np.array([sd["timestamp"] for sd in lidar])
    tracker = Tracker()
    T_cam_lidar = K = None
    for f in frames:
        sd = ns.get("sample_data", f["token"])
        if K is None:
            cs_cam = ns.get("calibrated_sensor", sd["calibrated_sensor_token"])
            K = np.array(cs_cam["camera_intrinsic"], dtype=float)
            cs_lid = ns.get("calibrated_sensor", lidar[0]["calibrated_sensor_token"])
            # Static extrinsics, as in the node (base_link -> sensor from /tf_static).
            T_cam_lidar = (np.linalg.inv(wxyz_transform(cs_cam["rotation"], cs_cam["translation"]))
                           @ wxyz_transform(cs_lid["rotation"], cs_lid["translation"]))
        li = int(np.argmin(np.abs(lidar_t - sd["timestamp"])))
        pts = read_lidar_bin(ns.dataroot / lidar[li]["filename"])[:, :3]
        uv, _, xyz = project_points(K, transform_points(T_cam_lidar, pts))
        dets = [Detection(box=tuple(d[:4]), label=d[5], score=d[4],
                          range_est=estimate_box_range(uv, xyz, d[:4]))
                for d in f["dets"]]
        yield sd, K, tracker.update(dets, sd["timestamp"] * 1e-6)


def replay_scene(ns: NuScenesLite, gt: GroundTruth, scene: str, frames: list[dict]) -> list[Sample]:
    """Replay a scene and label every reported track at the annotated key frames."""
    samples: list[Sample] = []
    for sd, K, tracks in replay_tracks(ns, scene, frames):
        if not sd["is_key_frame"] or not tracks:
            continue
        gt_boxes, gt_groups = gt.boxes(sd, K)
        ys = match_tracks([t.box for t in tracks], [t.label for t in tracks], gt_boxes, gt_groups)
        samples += [Sample(scene, existence_logit(t), t.score, y) for t, y in zip(tracks, ys)]
    return samples


# --- metrics + report --------------------------------------------------------------

def metrics(p: np.ndarray, y: np.ndarray) -> dict:
    pc = np.clip(p, 1e-6, 1 - 1e-6)
    return {
        "ece": expected_calibration_error(p, y),
        "brier": float(np.mean((p - y) ** 2)),
        "nll": float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc))),
    }


def loso_fits(samples: list[Sample]) -> dict[str, PlattCalibrator]:
    """One calibrator per scene, fitted on all *other* scenes (held-out use of a scene)."""
    z = np.array([s.z for s in samples])
    y = np.array([s.y for s in samples])
    sc = np.array([s.scene for s in samples])
    return {held: PlattCalibrator().fit(z[sc != held], y[sc != held]) for held in sorted(set(sc))}


def loso_platt(samples: list[Sample]) -> np.ndarray:
    """Out-of-fold calibrated probabilities: each scene predicted by a fit on the others."""
    fits = loso_fits(samples)
    return np.array([fits[s.scene](s.z) for s in samples])


def reliability_svg(curves: dict[str, tuple[str, list]], path: Path) -> None:
    """A dependency-free reliability diagram (renders on GitHub)."""
    W, H, M = 420, 440, 50
    S = W - 2 * M  # plot side

    def xy(conf, acc):
        return M + conf * S, M + (1 - acc) * S

    el = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
          'font-family="Helvetica,Arial,sans-serif" font-size="12">',
          f'<rect width="{W}" height="{H}" fill="#fff"/>']
    for i in range(6):
        v = i / 5
        x, _ = xy(v, 0)
        _, yy = xy(0, v)
        el.append(f'<line x1="{x}" y1="{M}" x2="{x}" y2="{M + S}" stroke="#eee"/>')
        el.append(f'<line x1="{M}" y1="{yy}" x2="{M + S}" y2="{yy}" stroke="#eee"/>')
        el.append(f'<text x="{x}" y="{M + S + 16}" text-anchor="middle" fill="#555">{v:.1f}</text>')
        el.append(f'<text x="{M - 8}" y="{yy + 4}" text-anchor="end" fill="#555">{v:.1f}</text>')
    el.append(f'<rect x="{M}" y="{M}" width="{S}" height="{S}" fill="none" stroke="#999"/>')
    el.append(f'<line x1="{M}" y1="{M + S}" x2="{M + S}" y2="{M}" stroke="#999" '
              'stroke-dasharray="4 4"/>')
    for k, (name, (color, curve)) in enumerate(curves.items()):
        pts = [xy(c, a) for c, a, n in curve if n >= 10]
        if pts:
            el.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="'
                      + " ".join(f"{x:.1f},{yy:.1f}" for x, yy in pts) + '"/>')
            el += [f'<circle cx="{x:.1f}" cy="{yy:.1f}" r="3.5" fill="{color}"/>' for x, yy in pts]
        ly = M + 14 + 18 * k
        el.append(f'<rect x="{M + 10}" y="{ly - 9}" width="14" height="4" fill="{color}"/>')
        el.append(f'<text x="{M + 30}" y="{ly - 3}" fill="#222">{name}</text>')
    el.append(f'<text x="{M + S / 2}" y="{M + S + 36}" text-anchor="middle" fill="#222">'
              'Shown confidence</text>')
    el.append(f'<text transform="translate(14 {M + S / 2}) rotate(-90)" text-anchor="middle" '
              'fill="#222">Fraction that are real objects</text>')
    el.append(f'<text x="{M}" y="{M - 16}" fill="#222" font-weight="bold">'
              'Track existence: reliability on nuScenes mini</text>')
    el.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(el) + "\n")


def fit(dataroot: str, cache: Path, out: Path, svg: Optional[Path],
        loso_out: Optional[Path] = None) -> dict:
    data = json.loads(cache.read_text())
    ns = NuScenesLite(dataroot)
    gt = GroundTruth(ns)
    samples: list[Sample] = []
    for scene, frames in data["scenes"].items():
        s = replay_scene(ns, gt, scene, frames)
        print(f"{scene}: {len(s):4d} track samples, {sum(x.y for x in s):4d} real", flush=True)
        samples += s
    if len({s.scene for s in samples}) < 2:
        raise SystemExit("need at least two scenes for leave-one-scene-out evaluation")

    y = np.array([s.y for s in samples], dtype=float)
    z = np.array([s.z for s in samples])
    methods = {
        "YOLO score as is": np.array([s.score for s in samples]),
        "Existence logit, uncalibrated": np.array([sigmoid(v) for v in z]),
        "Platt (leave-one-scene-out)": loso_platt(samples),
    }
    report = {"n": len(samples), "scenes": len({s.scene for s in samples}),
              "base_rate": float(y.mean()), "methods": {}}
    print(f"\n{len(samples)} labelled track samples, {y.mean():.0%} real objects\n")
    print(f"{'method':32s} {'ECE':>6s} {'Brier':>6s} {'NLL':>6s}")
    for name, p in methods.items():
        m = metrics(p, y)
        report["methods"][name] = m
        print(f"{name:32s} {m['ece']:6.3f} {m['brier']:6.3f} {m['nll']:6.3f}")

    if loso_out is not None:
        # For study clips taken from these scenes: each clip is replayed with the
        # calibrator that never saw its scene (no calibration leakage).
        fits = loso_fits(samples)
        loso_out.write_text(json.dumps({s: {"a": c.a, "b": c.b} for s, c in fits.items()}, indent=2))
        print(f"held-out calibrators per scene -> {loso_out}")

    final = PlattCalibrator().fit(z, y)
    final.save(out)
    report["calibrator"] = {"a": final.a, "b": final.b}
    print(f"\ncalibrator a={final.a:.3f} b={final.b:.3f} -> {out}")

    if svg is not None:
        colors = ["#9aa0a6", "#e8710a", "#1a73e8"]
        reliability_svg({name: (c, reliability_curve(p, y))
                         for (name, p), c in zip(methods.items(), colors)}, svg)
        print(f"reliability diagram -> {svg}")
    return report


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("detect", "fit"):
        s = sub.add_parser(name)
        s.add_argument("--dataroot", required=True)
        s.add_argument("--cache", type=Path, default=REPO / "data/calibration/detections.json")
    d = sub.choices["detect"]
    d.add_argument("--scenes", nargs="*", help="default: all scenes in the dataset")
    d.add_argument("--model", default="yolo11n.pt")
    d.add_argument("--device", default="")
    d.add_argument("--conf", type=float, default=0.25)
    f = sub.choices["fit"]
    f.add_argument("--out", type=Path, default=DEFAULT_OUT)
    f.add_argument("--svg", type=Path, default=DEFAULT_SVG)
    f.add_argument("--report", type=Path, default=None, help="write the metrics as JSON")
    f.add_argument("--loso-out", type=Path, default=None,
                   help="also write one held-out calibrator per scene (for study clips)")
    a = p.parse_args(argv)
    if a.cmd == "detect":
        ns = NuScenesLite(a.dataroot)
        detect(a.dataroot, a.cache, a.scenes or default_scenes(ns), a.model, a.device, a.conf)
    else:
        report = fit(a.dataroot, a.cache, a.out, a.svg, a.loso_out)
        if a.report:
            a.report.write_text(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
