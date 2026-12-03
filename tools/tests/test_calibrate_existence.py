import numpy as np
import pytest

from calibrate_existence import (
    box_corners,
    compatible,
    gt_group,
    loso_platt,
    match_tracks,
    project_box_2d,
    reliability_svg,
    Sample,
)
from av_perception.core.confidence import expected_calibration_error

K = np.array([[1000.0, 0, 800], [0, 1000.0, 450], [0, 0, 1]])


def cam_box(x, y, z, w=2.0, l=4.0, h=1.5):
    """A box in camera coordinates (x right, y down, z forward), length along z."""
    # nuScenes box frame: x = length, y = width, z = height. Rotate it so that the
    # length points along the camera's z and the height along -y.
    c = box_corners([w, l, h], [1, 0, 0, 0], [0, 0, 0])
    return np.stack([-c[:, 1], -c[:, 2], c[:, 0]], 1) + [x, y, z]


def test_gt_groups():
    assert gt_group("human.pedestrian.adult") == "person"
    assert gt_group("vehicle.bus.rigid") == "vehicle"
    assert gt_group("vehicle.bicycle") == "two_wheeler"
    assert gt_group("movable_object.trafficcone") is None
    assert compatible("truck", "vehicle")
    assert compatible("person", "two_wheeler")  # cyclist: YOLO boxes the rider
    assert not compatible("person", "vehicle")


def test_projection_of_box_ahead():
    b = project_box_2d(cam_box(0, 0, 20), K)
    # 2 m wide, near face at 18 m: about +-1000/18 px around the centre column.
    assert b[0] == pytest.approx(800 - 1000 / 18, abs=1)
    assert b[2] == pytest.approx(800 + 1000 / 18, abs=1)
    assert b[1] < 450 < b[3]


def test_box_behind_camera_is_dropped_and_crossing_box_is_clipped():
    assert project_box_2d(cam_box(0, 0, -10), K) is None
    # A car beside the ego vehicle, sticking 1 m into view: clipped, not dropped.
    b = project_box_2d(cam_box(1, 0, -1), K)
    assert b is not None and b[2] == 1600  # runs off the right image edge


def test_matching_is_one_to_one_and_class_aware():
    gt = [(100, 100, 200, 200)]
    y = match_tracks([(100, 100, 200, 200), (102, 100, 202, 200)], ["car", "truck"],
                     gt, ["vehicle"])
    assert y == [1, 0]  # the duplicate box is not a distinct real object
    assert match_tracks([(100, 100, 200, 200)], ["person"], gt, ["vehicle"]) == [0]
    assert match_tracks([(150, 150, 250, 250)], ["car"], gt, ["vehicle"]) == [0]  # IoU 0.14


def test_loso_platt_calibrates_an_overconfident_score():
    """Logits that are 3x too confident: Platt must undo it on held-out scenes."""
    rng = np.random.default_rng(0)
    samples = []
    for s in range(4):
        true_z = rng.normal(0.5, 1.5, 500)
        y = rng.random(500) < 1 / (1 + np.exp(-true_z))
        samples += [Sample(f"s{s}", 3 * z, 0.5, int(v)) for z, v in zip(true_z, y)]
    ys = np.array([x.y for x in samples])
    raw = 1 / (1 + np.exp(-np.array([x.z for x in samples])))
    cal = loso_platt(samples)
    assert expected_calibration_error(cal, ys) < 0.04 < expected_calibration_error(raw, ys)


def test_reliability_svg(tmp_path):
    p = tmp_path / "r.svg"
    reliability_svg({"a": ("#000", [(0.1, 0.2, 50), (0.9, 0.8, 50)])}, p)
    assert p.read_text().startswith("<svg") and "polyline" in p.read_text()
