"""Camera-LiDAR fusion and tracking.

Subscribes:  vision_msgs/Detection2DArray  /perception/detections
             sensor_msgs/PointCloud2       ~lidar_topic
             sensor_msgs/CameraInfo        ~camera_info_topic
             /tf_static                    (LiDAR -> camera extrinsics)
Publishes:   av_interfaces/TrackedObjectArray  /perception/tracks

LiDAR points are projected into the image; the nearest dense cluster inside each
box gives its distance. Tracks then filter distance over time -> range rate -> TTC.
"""
import math

import message_filters
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CameraInfo, PointCloud2
from sensor_msgs_py.point_cloud2 import read_points_numpy
from tf2_msgs.msg import TFMessage
from vision_msgs.msg import Detection2DArray

from av_interfaces.msg import TrackedObject, TrackedObjectArray
from av_perception.core.confidence import PlattCalibrator, existence_logit
from av_perception.core.geometry import (
    StaticTransformTree,
    estimate_box_range,
    make_transform,
    project_points,
    quat_to_rot,
    transform_points,
)
from av_perception.core.tracker import Detection, Tracker, TrackerConfig


def stamp_to_sec(stamp) -> float:
    return stamp.sec + stamp.nanosec * 1e-9


class FusionTrackerNode(Node):
    def __init__(self) -> None:
        super().__init__("fusion_tracker")
        self.declare_parameter("lidar_topic", "/LIDAR_TOP")
        self.declare_parameter("camera_info_topic", "/CAM_FRONT/camera_info")
        self.declare_parameter("sync_slop_s", 0.06)
        self.declare_parameter("calibration_file", "")
        self.declare_parameter("min_hits", 3)

        cal_file = self.get_parameter("calibration_file").value
        if cal_file:
            self.calibrator = PlattCalibrator.load(cal_file)
            self.get_logger().info(f"existence calibrator a={self.calibrator.a:.3f} "
                                   f"b={self.calibrator.b:.3f} from {cal_file}")
        else:
            self.calibrator = PlattCalibrator()
            self.get_logger().warning("no calibration_file: existence probabilities are uncalibrated")

        self.tracker = Tracker(TrackerConfig(min_hits=int(self.get_parameter("min_hits").value)))
        self.K = None
        self.T_cam_lidar = None
        # Only the static extrinsics are needed, so /tf_static is read directly instead of
        # through a tf2 listener: that would also take the dynamic /tf (ego pose), whose
        # timestamps jump back every time a looping bag restarts.
        self.static_tf = StaticTransformTree()
        latched = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(TFMessage, "/tf_static", self.on_tf_static, latched)

        self.create_subscription(
            CameraInfo, self.get_parameter("camera_info_topic").value, self.on_camera_info, 10
        )
        det_sub = message_filters.Subscriber(self, Detection2DArray, "/perception/detections")
        pc_sub = message_filters.Subscriber(self, PointCloud2, self.get_parameter("lidar_topic").value)
        self.sync = message_filters.ApproximateTimeSynchronizer(
            [det_sub, pc_sub], queue_size=20, slop=float(self.get_parameter("sync_slop_s").value)
        )
        self.sync.registerCallback(self.on_synced)
        self.pub = self.create_publisher(TrackedObjectArray, "/perception/tracks", 10)

    def on_camera_info(self, msg: CameraInfo) -> None:
        self.K = np.array(msg.k, dtype=float).reshape(3, 3)

    def on_tf_static(self, msg: TFMessage) -> None:
        for tf in msg.transforms:
            q, t = tf.transform.rotation, tf.transform.translation
            self.static_tf.add(tf.header.frame_id, tf.child_frame_id,
                               make_transform(quat_to_rot(q.x, q.y, q.z, q.w), [t.x, t.y, t.z]))

    def _extrinsics(self, cam_frame: str, lidar_frame: str):
        if self.T_cam_lidar is None:
            # Static extrinsics: cached once. Ego motion between the LiDAR sweep and the
            # camera exposure (<=25 ms) is ignored; see README design decisions.
            self.T_cam_lidar = self.static_tf.lookup(cam_frame, lidar_frame)
            if self.T_cam_lidar is None:
                self.get_logger().warning(f"waiting for /tf_static {lidar_frame}->{cam_frame}",
                                          throttle_duration_sec=5.0)
        return self.T_cam_lidar

    def on_synced(self, dets: Detection2DArray, cloud: PointCloud2) -> None:
        if self.K is None:
            return
        T = self._extrinsics(dets.header.frame_id, cloud.header.frame_id)
        if T is None:
            return

        pts = read_points_numpy(cloud, field_names=("x", "y", "z"), skip_nans=True)
        uv, _, xyz = project_points(self.K, transform_points(T, pts))

        detections = []
        for d in dets.detections:
            if not d.results:
                continue
            cx, cy = d.bbox.center.position.x, d.bbox.center.position.y
            box = (cx - d.bbox.size_x / 2, cy - d.bbox.size_y / 2,
                   cx + d.bbox.size_x / 2, cy + d.bbox.size_y / 2)
            hyp = d.results[0].hypothesis
            detections.append(Detection(box=box, label=hyp.class_id, score=hyp.score,
                                        range_est=estimate_box_range(uv, xyz, box)))

        tracks = self.tracker.update(detections, stamp_to_sec(dets.header.stamp))

        out = TrackedObjectArray()
        out.header = dets.header
        for tr in tracks:
            o = TrackedObject()
            o.id = tr.id
            o.label = tr.label
            o.score = float(tr.score)
            o.existence_prob = float(self.calibrator(existence_logit(tr)))
            o.bbox = [float(v) for v in tr.box]
            o.has_range = tr.range_m is not None and tr.lateral_m is not None
            o.range_m = float(tr.range_m) if o.has_range else -1.0
            o.range_std_m = float(tr.range_std_m)
            o.lateral_m = float(tr.lateral_m) if o.has_range else 0.0
            o.range_rate_mps = float(tr.range_rate)
            o.ttc_s = -1.0 if math.isinf(tr.ttc_s) else float(tr.ttc_s)
            o.hits = tr.hits
            out.objects.append(o)
        self.pub.publish(out)


def main() -> None:
    rclpy.init()
    node = FusionTrackerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
