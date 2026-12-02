"""2D object detection on the front camera with YOLO.

Subscribes:  sensor_msgs/CompressedImage   (~image_topic)
Publishes:   vision_msgs/Detection2DArray  /perception/detections
The output header is copied from the image, so downstream nodes can match frames.
"""
import time

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose

from av_perception.core.decision import RELEVANT_LABELS


class DetectorNode(Node):
    def __init__(self) -> None:
        super().__init__("detector")
        self.declare_parameter("image_topic", "/CAM_FRONT/image_rect_compressed")
        self.declare_parameter("model", "yolo11n.pt")
        self.declare_parameter("conf_threshold", 0.25)
        self.declare_parameter("device", "")  # "" = auto, "cpu", "0" for first GPU
        self.declare_parameter("only_relevant", True)
        # Class-agnostic NMS. With YOLO's default per-class NMS, nuScenes vans and
        # lorries came out as a "car" AND a "truck" box on the same object in the same
        # frame (measured: ~50% of frames on scene-0061), which the tracker then turned
        # into two overlapping tracks.
        self.declare_parameter("agnostic_nms", True)

        from ultralytics import YOLO  # imported here: heavy, and not needed to build/test

        model = self.get_parameter("model").value
        self.model = YOLO(model)
        self.conf = float(self.get_parameter("conf_threshold").value)
        self.device = self.get_parameter("device").value or None
        self.only_relevant = bool(self.get_parameter("only_relevant").value)
        self.agnostic_nms = bool(self.get_parameter("agnostic_nms").value)

        # Depth 1 + best effort: if inference is slower than the camera, process the
        # newest frame and drop the backlog instead of falling further behind.
        qos = QoSProfile(depth=1, history=HistoryPolicy.KEEP_LAST,
                         reliability=ReliabilityPolicy.BEST_EFFORT)
        topic = self.get_parameter("image_topic").value
        self.sub = self.create_subscription(CompressedImage, topic, self.on_image, qos)
        self.pub = self.create_publisher(Detection2DArray, "/perception/detections", 10)
        self._t_sum, self._n = 0.0, 0
        self.get_logger().info(f"YOLO '{model}' on {topic}")

    def on_image(self, msg: CompressedImage) -> None:
        img = cv2.imdecode(np.frombuffer(msg.data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            self.get_logger().warning("could not decode image")
            return
        t0 = time.perf_counter()
        result = self.model.predict(img, conf=self.conf, device=self.device,
                                    agnostic_nms=self.agnostic_nms, verbose=False)[0]
        self._t_sum += time.perf_counter() - t0
        self._n += 1
        if self._n % 50 == 0:
            self.get_logger().info(f"mean inference {1000 * self._t_sum / self._n:.0f} ms")

        out = Detection2DArray()
        out.header = msg.header
        names = result.names
        for xyxy, cls, score in zip(
            result.boxes.xyxy.cpu().numpy(),
            result.boxes.cls.cpu().numpy().astype(int),
            result.boxes.conf.cpu().numpy(),
        ):
            label = names[int(cls)]
            if self.only_relevant and label not in RELEVANT_LABELS:
                continue
            x1, y1, x2, y2 = (float(v) for v in xyxy)
            d = Detection2D()
            d.header = msg.header
            d.bbox.center.position.x = (x1 + x2) / 2
            d.bbox.center.position.y = (y1 + y2) / 2
            d.bbox.size_x = x2 - x1
            d.bbox.size_y = y2 - y1
            hyp = ObjectHypothesisWithPose()
            hyp.hypothesis.class_id = label
            hyp.hypothesis.score = float(score)
            d.results.append(hyp)
            out.detections.append(d)
        self.pub.publish(out)


def main() -> None:
    rclpy.init()
    node = DetectorNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
