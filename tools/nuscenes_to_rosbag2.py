#!/usr/bin/env python3
"""Convert one nuScenes scene into a ROS 2 bag (MCAP) without needing ROS installed.

Reads the nuScenes JSON tables directly (no nuscenes-devkit) and writes:

  /CAM_FRONT/image_rect_compressed   sensor_msgs/CompressedImage   ~12 Hz
  /CAM_FRONT/camera_info             sensor_msgs/CameraInfo        with every image
  /LIDAR_TOP                         sensor_msgs/PointCloud2       ~20 Hz (x, y, z, intensity)
  /tf_static                         base_link -> CAM_FRONT, LIDAR_TOP
  /tf                                map -> base_link (ego pose)

Usage:
  python tools/nuscenes_to_rosbag2.py --dataroot data/nuscenes --scene scene-0061 \
      --out data/bags/scene-0061
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

CAMERA = "CAM_FRONT"
LIDAR = "LIDAR_TOP"
TOPIC_IMAGE = f"/{CAMERA}/image_rect_compressed"
TOPIC_INFO = f"/{CAMERA}/camera_info"
TOPIC_LIDAR = f"/{LIDAR}"

TABLES = ("scene", "sample", "sample_data", "calibrated_sensor", "sensor", "ego_pose")


class NuScenesLite:
    """Just enough of the nuScenes schema to replay one camera and one LiDAR."""

    def __init__(self, dataroot: str | Path, version: str | None = None) -> None:
        self.dataroot = Path(dataroot)
        if version is None:  # the one v1.0-* folder (mini, or a trainval subset)
            found = sorted(p.name for p in self.dataroot.glob("v1.0-*") if p.is_dir())
            version = found[0] if len(found) == 1 else "v1.0-mini"
        meta = self.dataroot / version
        if not meta.is_dir():
            raise FileNotFoundError(f"{meta} not found: is --dataroot/--version right?")
        self.meta = meta
        self.tables = {t: json.loads((meta / f"{t}.json").read_text()) for t in TABLES}
        self.by_token = {t: {r["token"]: r for r in rows} for t, rows in self.tables.items()}

    def get(self, table: str, token: str) -> dict:
        return self.by_token[table][token]

    def channel(self, sample_data: dict) -> str:
        cs = self.get("calibrated_sensor", sample_data["calibrated_sensor_token"])
        return self.get("sensor", cs["sensor_token"])["channel"]

    def scene_names(self) -> list[str]:
        return [s["name"] for s in self.tables["scene"]]

    def scene_sample_data(self, scene_name: str, channels=(CAMERA, LIDAR)) -> list[dict]:
        """All key frames *and* sweeps of ``channels`` in the scene, by timestamp."""
        scenes = [s for s in self.tables["scene"] if s["name"] == scene_name]
        if not scenes:
            raise KeyError(f"scene {scene_name!r} not found; have {self.scene_names()}")
        samples = {s["token"] for s in self.tables["sample"] if s["scene_token"] == scenes[0]["token"]}
        rows = [
            sd for sd in self.tables["sample_data"]
            if sd["sample_token"] in samples and self.channel(sd) in channels
        ]
        return sorted(rows, key=lambda sd: sd["timestamp"])


# --- message builders --------------------------------------------------------

class Msgs:
    def __init__(self) -> None:
        # rosbags is imported lazily: NuScenesLite is also used by
        # calibrate_existence.py inside the ROS image, which does not ship rosbags.
        from rosbags.typesys import Stores, get_typestore

        self.ts = get_typestore(Stores.ROS2_JAZZY)
        self.T = self.ts.types

    def header(self, t_ns: int, frame: str):
        Time = self.T["builtin_interfaces/msg/Time"]
        return self.T["std_msgs/msg/Header"](
            stamp=Time(sec=t_ns // 1_000_000_000, nanosec=t_ns % 1_000_000_000), frame_id=frame
        )

    def transform(self, t_ns: int, parent: str, child: str, translation, rotation_wxyz):
        T = self.T
        w, x, y, z = rotation_wxyz
        return T["geometry_msgs/msg/TransformStamped"](
            header=self.header(t_ns, parent),
            child_frame_id=child,
            transform=T["geometry_msgs/msg/Transform"](
                translation=T["geometry_msgs/msg/Vector3"](
                    x=float(translation[0]), y=float(translation[1]), z=float(translation[2])),
                rotation=T["geometry_msgs/msg/Quaternion"](x=float(x), y=float(y), z=float(z), w=float(w)),
            ),
        )

    def tf(self, transforms):
        return self.T["tf2_msgs/msg/TFMessage"](transforms=list(transforms))

    def compressed_image(self, t_ns: int, jpeg: bytes):
        return self.T["sensor_msgs/msg/CompressedImage"](
            header=self.header(t_ns, CAMERA), format="jpeg",
            data=np.frombuffer(jpeg, dtype=np.uint8))

    def camera_info(self, t_ns: int, K, width: int, height: int):
        T = self.T
        K = np.asarray(K, dtype=np.float64).reshape(3, 3)
        P = np.zeros((3, 4))
        P[:, :3] = K
        return T["sensor_msgs/msg/CameraInfo"](
            header=self.header(t_ns, CAMERA), height=height, width=width,
            distortion_model="plumb_bob", d=np.zeros(5), k=K.flatten(),
            r=np.eye(3).flatten(), p=P.flatten(), binning_x=0, binning_y=0,
            roi=T["sensor_msgs/msg/RegionOfInterest"](
                x_offset=0, y_offset=0, height=0, width=0, do_rectify=False),
        )

    def pointcloud(self, t_ns: int, points_xyzi: np.ndarray):
        T = self.T
        PF = T["sensor_msgs/msg/PointField"]
        pts = np.ascontiguousarray(points_xyzi, dtype=np.float32)
        fields = [PF(name=n, offset=4 * i, datatype=PF.FLOAT32, count=1)
                  for i, n in enumerate(("x", "y", "z", "intensity"))]
        return T["sensor_msgs/msg/PointCloud2"](
            header=self.header(t_ns, LIDAR), height=1, width=len(pts), fields=fields,
            is_bigendian=False, point_step=16, row_step=16 * len(pts),
            data=pts.view(np.uint8).reshape(-1), is_dense=True)


def read_lidar_bin(path: Path) -> np.ndarray:
    """nuScenes .pcd.bin: float32 (x, y, z, intensity, ring) per point."""
    return np.fromfile(path, dtype=np.float32).reshape(-1, 5)[:, :4]


def convert(dataroot, scene: str, out: Path, version: str | None = None, limit: int = 0) -> dict:
    from rosbags.rosbag2 import StoragePlugin, Writer

    ns = NuScenesLite(dataroot, version)
    rows = ns.scene_sample_data(scene)
    if limit:
        rows = rows[:limit]
    if not rows:
        raise RuntimeError(f"no {CAMERA}/{LIDAR} data in {scene}")
    if out.exists():
        raise FileExistsError(f"{out} exists; remove it first")
    out.parent.mkdir(parents=True, exist_ok=True)

    m = Msgs()
    counts = {TOPIC_IMAGE: 0, TOPIC_INFO: 0, TOPIC_LIDAR: 0, "/tf": 0, "/tf_static": 0}
    with Writer(out, version=8, storage_plugin=StoragePlugin.MCAP) as w:
        def conn(topic, msgtype):
            return w.add_connection(topic, msgtype, typestore=m.ts)

        c_img = conn(TOPIC_IMAGE, "sensor_msgs/msg/CompressedImage")
        c_info = conn(TOPIC_INFO, "sensor_msgs/msg/CameraInfo")
        c_pc = conn(TOPIC_LIDAR, "sensor_msgs/msg/PointCloud2")
        c_tf = conn("/tf", "tf2_msgs/msg/TFMessage")
        c_tfs = conn("/tf_static", "tf2_msgs/msg/TFMessage")

        def write(c, t_ns, msg, msgtype):
            w.write(c, t_ns, m.ts.serialize_cdr(msg, msgtype))
            counts[c.topic] += 1

        # Static extrinsics from the first sample of each sensor.
        t0 = rows[0]["timestamp"] * 1000
        static = {}
        for sd in rows:
            ch = ns.channel(sd)
            if ch not in static:
                cs = ns.get("calibrated_sensor", sd["calibrated_sensor_token"])
                static[ch] = m.transform(t0, "base_link", ch, cs["translation"], cs["rotation"])
        write(c_tfs, t0, m.tf(static.values()), "tf2_msgs/msg/TFMessage")

        for sd in rows:
            t_ns = sd["timestamp"] * 1000
            ch = ns.channel(sd)
            ego = ns.get("ego_pose", sd["ego_pose_token"])
            write(c_tf, t_ns, m.tf([m.transform(t_ns, "map", "base_link", ego["translation"],
                                                ego["rotation"])]), "tf2_msgs/msg/TFMessage")
            path = ns.dataroot / sd["filename"]
            if ch == CAMERA:
                cs = ns.get("calibrated_sensor", sd["calibrated_sensor_token"])
                write(c_img, t_ns, m.compressed_image(t_ns, path.read_bytes()),
                      "sensor_msgs/msg/CompressedImage")
                write(c_info, t_ns, m.camera_info(t_ns, cs["camera_intrinsic"], sd["width"],
                                                  sd["height"]), "sensor_msgs/msg/CameraInfo")
            else:
                write(c_pc, t_ns, m.pointcloud(t_ns, read_lidar_bin(path)),
                      "sensor_msgs/msg/PointCloud2")
    return counts


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dataroot", required=True)
    p.add_argument("--version", default=None, help="default: the one v1.0-* folder")
    p.add_argument("--scene", default="scene-0061")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--limit", type=int, default=0, help="only the first N messages (debug)")
    p.add_argument("--list", action="store_true", help="list scenes and exit")
    a = p.parse_args(argv)
    if a.list:
        print("\n".join(NuScenesLite(a.dataroot, a.version).scene_names()))
        return 0
    counts = convert(a.dataroot, a.scene, a.out, a.version, a.limit)
    for topic, n in counts.items():
        print(f"{topic:40s} {n:6d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
