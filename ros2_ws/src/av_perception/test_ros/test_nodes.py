"""In-process ROS 2 integration tests (needs a built and sourced workspace).

Run:  source ros2_ws/install/setup.bash && pytest ros2_ws/src/av_perception/test_ros
The detector node is not covered here: it needs YOLO weights and torch.
"""
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

rclpy = pytest.importorskip("rclpy")

from builtin_interfaces.msg import Time  # noqa: E402
from geometry_msgs.msg import TransformStamped  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from sensor_msgs.msg import CameraInfo, PointCloud2  # noqa: E402
from sensor_msgs_py.point_cloud2 import create_cloud_xyz32  # noqa: E402
from std_msgs.msg import Header  # noqa: E402
from tf2_ros import StaticTransformBroadcaster  # noqa: E402
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose  # noqa: E402

from av_interfaces.msg import Decision, TrackedObject, TrackedObjectArray  # noqa: E402
from av_perception.nodes.decision_node import DecisionNode  # noqa: E402
from av_perception.nodes.fusion_tracker_node import FusionTrackerNode  # noqa: E402

K = [1000.0, 0.0, 800.0, 0.0, 1000.0, 450.0, 0.0, 0.0, 1.0]


@pytest.fixture
def ros():
    rclpy.init()
    ex = SingleThreadedExecutor()
    yield ex
    ex.shutdown()
    rclpy.shutdown()


def spin_until(ex, cond, timeout=10.0, tick=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cond():
        if tick:
            tick()
        ex.spin_once(timeout_sec=0.05)
    return cond()


def stamp(t: float) -> Time:
    return Time(sec=int(t), nanosec=int(round((t - int(t)) * 1e9)))


def test_decision_node_brakes_for_pedestrian(ros):
    node = DecisionNode()
    helper = rclpy.create_node("helper")
    got = []
    helper.create_subscription(Decision, "/decision", got.append, 10)
    pub = helper.create_publisher(TrackedObjectArray, "/perception/tracks", 10)
    for n in (node, helper):
        ros.add_node(n)

    msg = TrackedObjectArray(header=Header(stamp=stamp(5.0), frame_id="CAM_FRONT"))
    msg.objects.append(TrackedObject(
        id=7, label="person", score=0.9, existence_prob=0.95, bbox=[700.0, 300.0, 760.0, 450.0],
        has_range=True, range_m=9.0, range_std_m=0.1, lateral_m=0.0, range_rate_mps=-9.0,
        ttc_s=1.0, hits=10))

    assert spin_until(ros, lambda: bool(got), tick=lambda: pub.publish(msg))
    d = got[-1]
    assert d.action == "BRAKE"
    assert d.primary_track_id == 7
    assert d.header.stamp == msg.header.stamp  # HMI joins on this
    assert abs(d.p_cruise + d.p_caution + d.p_brake - 1.0) < 1e-5


@pytest.fixture(params=["py", "cpp"])
def fusion_node(request, ros):
    """The Python node in-process, or the C++ port (av_perception_cpp) as a process."""
    if request.param == "py":
        ros.add_node(FusionTrackerNode())
        yield
        return
    from ament_index_python.packages import PackageNotFoundError, get_package_prefix
    try:
        prefix = get_package_prefix("av_perception_cpp")
    except PackageNotFoundError:
        pytest.skip("av_perception_cpp is not built")
    proc = subprocess.Popen([str(Path(prefix) / "lib/av_perception_cpp/fusion_tracker_node")])
    yield
    proc.terminate()
    proc.wait(timeout=10)


def test_fusion_tracker_measures_range_from_lidar(ros, fusion_node):
    helper = rclpy.create_node("helper")
    tracks = []
    helper.create_subscription(TrackedObjectArray, "/perception/tracks", tracks.append, 10)
    pub_det = helper.create_publisher(Detection2DArray, "/perception/detections", 10)
    pub_pc = helper.create_publisher(PointCloud2, "/LIDAR_TOP", 10)
    pub_info = helper.create_publisher(CameraInfo, "/CAM_FRONT/camera_info", 10)

    # LiDAR frame == camera optical frame, to keep the geometry obvious.
    tf = TransformStamped()
    tf.header.frame_id = "CAM_FRONT"
    tf.child_frame_id = "LIDAR_TOP"
    tf.transform.rotation.w = 1.0
    StaticTransformBroadcaster(helper).sendTransform(tf)
    ros.add_node(helper)

    rng = np.random.default_rng(0)
    state = {"k": 0}

    def publish_frame():
        k = state["k"]
        state["k"] += 1
        t = 10.0 + 0.1 * k
        z = 12.0 - 0.5 * k  # object approaching at 5 m/s
        pts = np.column_stack([rng.uniform(-0.2, 0.2, 60), rng.uniform(-0.6, 0.6, 60),
                               z + rng.normal(0, 0.03, 60)]).astype(np.float32)
        pts = np.vstack([pts, [[0.0, 0.0, 40.0]] * 5]).astype(np.float32)  # background
        pub_info.publish(CameraInfo(header=Header(stamp=stamp(t), frame_id="CAM_FRONT"),
                                    width=1600, height=900, k=K))
        pub_pc.publish(create_cloud_xyz32(Header(stamp=stamp(t), frame_id="LIDAR_TOP"), pts))
        half_w, half_h = 1000 * 0.3 / z, 1000 * 0.8 / z
        det = Detection2D()
        det.bbox.center.position.x, det.bbox.center.position.y = 800.0, 450.0
        det.bbox.size_x, det.bbox.size_y = 2 * half_w, 2 * half_h
        hyp = ObjectHypothesisWithPose()
        hyp.hypothesis.class_id, hyp.hypothesis.score = "person", 0.9
        det.results.append(hyp)
        pub_det.publish(Detection2DArray(header=Header(stamp=stamp(t), frame_id="CAM_FRONT"),
                                         detections=[det]))
        ros.spin_once(timeout_sec=0.05)

    ok = spin_until(ros, lambda: any(m.objects and m.objects[0].has_range for m in tracks),
                    timeout=15.0, tick=publish_frame)
    assert ok, "no tracked object with range was published"
    msg = [m for m in tracks if m.objects][-1]
    o = msg.objects[0]
    assert o.label == "person"
    # Compare with the true distance at the frame this message was computed on
    # (early frames may be dropped while TF / camera_info arrive).
    t = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
    true_z = 12.0 - 0.5 * round((t - 10.0) / 0.1)
    assert abs(o.range_m - true_z) < 1.0  # filtered, so it lags slightly
    assert abs(o.lateral_m) < 0.2
    assert o.range_rate_mps < 0  # closing
