"""Converter test on a tiny synthetic dataset with the real nuScenes table layout."""
import json

import numpy as np
import pytest
from rosbags.rosbag2 import Reader
from rosbags.typesys import Stores, get_typestore

from nuscenes_to_rosbag2 import convert

TS = get_typestore(Stores.ROS2_JAZZY)
K = [[1266.4, 0.0, 816.3], [0.0, 1266.4, 491.5], [0.0, 0.0, 1.0]]


@pytest.fixture
def dataroot(tmp_path):
    root = tmp_path / "nuscenes"
    meta = root / "v1.0-mini"
    meta.mkdir(parents=True)
    tables = {
        "scene": [{"token": "sc1", "name": "scene-0001"}, {"token": "sc2", "name": "scene-0002"}],
        "sample": [{"token": "s1", "scene_token": "sc1"}, {"token": "s2", "scene_token": "sc1"},
                   {"token": "s3", "scene_token": "sc2"}],
        "sensor": [{"token": "cam", "channel": "CAM_FRONT"}, {"token": "lid", "channel": "LIDAR_TOP"},
                   {"token": "back", "channel": "CAM_BACK"}],
        "calibrated_sensor": [
            {"token": "cs_cam", "sensor_token": "cam", "translation": [1.7, 0.0, 1.5],
             "rotation": [0.5, -0.5, 0.5, -0.5], "camera_intrinsic": K},
            {"token": "cs_lid", "sensor_token": "lid", "translation": [0.9, 0.0, 1.8],
             "rotation": [0.7071, 0.0, 0.0, -0.7071], "camera_intrinsic": []},
            {"token": "cs_back", "sensor_token": "back", "translation": [0, 0, 0],
             "rotation": [1, 0, 0, 0], "camera_intrinsic": K},
        ],
        "ego_pose": [{"token": f"e{i}", "translation": [i, 0, 0], "rotation": [1, 0, 0, 0]}
                     for i in range(7)],
        "sample_data": [],
    }
    def add(i, sample, cs, ts, kind):
        fname = f"sweeps/{kind}/{i}.{'jpg' if kind != 'LIDAR_TOP' else 'pcd.bin'}"
        (root / fname).parent.mkdir(parents=True, exist_ok=True)
        if kind == "LIDAR_TOP":
            np.arange(5 * 4, dtype=np.float32).reshape(4, 5).tofile(root / fname)
        else:
            (root / fname).write_bytes(b"\xff\xd8fakejpeg\xff\xd9")
        tables["sample_data"].append({
            "token": f"sd{i}", "sample_token": sample, "ego_pose_token": f"e{i}",
            "calibrated_sensor_token": cs, "timestamp": ts, "filename": fname,
            "width": 1600, "height": 900})
    # Deliberately out of time order; one sensor (CAM_BACK) and one scene to ignore.
    add(0, "s1", "cs_lid", 1_000_050_000, "LIDAR_TOP")
    add(1, "s1", "cs_cam", 1_000_000_000, "CAM_FRONT")
    add(2, "s2", "cs_lid", 1_000_100_000, "LIDAR_TOP")
    add(3, "s2", "cs_cam", 1_000_083_000, "CAM_FRONT")
    add(4, "s2", "cs_back", 1_000_090_000, "CAM_BACK")
    add(5, "s3", "cs_cam", 2_000_000_000, "CAM_FRONT")
    add(6, "s2", "cs_lid", 1_000_150_000, "LIDAR_TOP")
    for name, rows in tables.items():
        (meta / f"{name}.json").write_text(json.dumps(rows))
    return root


def read_all(path):
    out = {}
    with Reader(path) as r:
        for conn, t, raw in r.messages():
            out.setdefault(conn.topic, []).append((t, TS.deserialize_cdr(raw, conn.msgtype)))
    return out


def test_convert_scene(dataroot, tmp_path):
    bag = tmp_path / "bag"
    counts = convert(dataroot, "scene-0001", bag)
    assert counts["/CAM_FRONT/image_rect_compressed"] == 2
    assert counts["/LIDAR_TOP"] == 3
    assert counts["/tf_static"] == 1

    msgs = read_all(bag)
    times = [t for t, _ in msgs["/CAM_FRONT/image_rect_compressed"]]
    assert times == sorted(times) and times[0] == 1_000_000_000_000

    img = msgs["/CAM_FRONT/image_rect_compressed"][0][1]
    assert img.header.frame_id == "CAM_FRONT" and img.format == "jpeg"
    assert bytes(img.data).startswith(b"\xff\xd8")

    info = msgs["/CAM_FRONT/camera_info"][0][1]
    np.testing.assert_allclose(info.k.reshape(3, 3), K)

    pc = msgs["/LIDAR_TOP"][0][1]
    pts = np.frombuffer(bytes(pc.data), dtype=np.float32).reshape(-1, 4)
    np.testing.assert_array_equal(pts, np.arange(20, dtype=np.float32).reshape(4, 5)[:, :4])

    static = {tr.child_frame_id: tr for tr in msgs["/tf_static"][0][1].transforms}
    assert set(static) == {"CAM_FRONT", "LIDAR_TOP"}
    q = static["CAM_FRONT"].transform.rotation  # nuScenes stores w, x, y, z
    assert (q.w, q.x, q.y, q.z) == (0.5, -0.5, 0.5, -0.5)


def test_unknown_scene(dataroot, tmp_path):
    with pytest.raises(KeyError):
        convert(dataroot, "scene-9999", tmp_path / "bag")
