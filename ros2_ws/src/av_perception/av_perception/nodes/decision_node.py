"""Explainable longitudinal decision.

Subscribes:  av_interfaces/TrackedObjectArray  /perception/tracks
Publishes:   av_interfaces/Decision            /decision
"""
import math

import rclpy
from rclpy.node import Node

from av_interfaces.msg import Decision, TrackedObjectArray
from av_perception.core.decision import DecisionConfig, ObjectState, decide


def to_state(o) -> ObjectState:
    return ObjectState(
        id=o.id,
        label=o.label,
        existence_prob=o.existence_prob,
        range_m=o.range_m if o.has_range else None,
        range_std_m=o.range_std_m,
        lateral_m=o.lateral_m if o.has_range else None,
        range_rate_mps=o.range_rate_mps,
        ttc_s=o.ttc_s if o.ttc_s >= 0 else math.inf,
    )


class DecisionNode(Node):
    def __init__(self) -> None:
        super().__init__("decision")
        self.declare_parameter("ttc_brake_s", 2.0)
        self.declare_parameter("ttc_caution_s", 4.0)
        self.declare_parameter("path_half_width_m", 1.5)
        self.cfg = DecisionConfig(
            ttc_brake_s=float(self.get_parameter("ttc_brake_s").value),
            ttc_caution_s=float(self.get_parameter("ttc_caution_s").value),
            path_half_width_m=float(self.get_parameter("path_half_width_m").value),
        )
        self.create_subscription(TrackedObjectArray, "/perception/tracks", self.on_tracks, 10)
        self.pub = self.create_publisher(Decision, "/decision", 10)
        self._last_action = None

    def on_tracks(self, msg: TrackedObjectArray) -> None:
        d = decide([to_state(o) for o in msg.objects], self.cfg)
        out = Decision()
        out.header = msg.header
        out.action = d.action
        out.confidence = float(d.confidence)
        out.p_cruise, out.p_caution, out.p_brake = (
            float(d.p_cruise), float(d.p_caution), float(d.p_brake))
        out.primary_track_id = d.primary.id if d.primary else -1
        out.reasons = d.reasons
        out.range_m = float(d.range_m) if d.range_m is not None else -1.0
        out.ttc_s = -1.0 if math.isinf(d.ttc_s) else float(d.ttc_s)
        out.predicted_range_m = (
            float(d.predicted_range_m) if d.predicted_range_m is not None else -1.0)
        out.horizon_s = float(self.cfg.projection_horizon_s)
        self.pub.publish(out)
        if d.action != self._last_action:
            self.get_logger().info(f"{d.action} ({d.confidence:.0%}): {'; '.join(d.reasons)}")
            self._last_action = d.action


def main() -> None:
    rclpy.init()
    node = DecisionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
