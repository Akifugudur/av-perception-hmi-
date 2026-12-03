"""Full pipeline: bag playback -> detector -> fusion/tracker -> decision -> rosbridge."""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess
from launch.conditions import IfCondition
from launch.substitutions import EqualsSubstitution, LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    share = get_package_share_directory("av_perception")
    qos = os.path.join(share, "config", "qos_overrides.yaml")
    # Fitted on nuScenes ground truth by tools/calibrate_existence.py.
    calibration = os.path.join(share, "config", "existence_platt.json")

    args = [
        DeclareLaunchArgument("bag", default_value="/data/bags/scene-0061",
                              description="rosbag2 directory to play"),
        DeclareLaunchArgument("play_bag", default_value="true"),
        DeclareLaunchArgument("rate", default_value="0.5",
                              description="playback rate; lower it if inference is slow"),
        DeclareLaunchArgument("model", default_value="yolo11n.pt"),
        DeclareLaunchArgument("device", default_value="", description="'', 'cpu' or '0'"),
        DeclareLaunchArgument("calibration_file", default_value=calibration,
                              description="Platt calibrator JSON; '' = uncalibrated"),
        DeclareLaunchArgument("tracker", default_value="cpp",
                              description="fusion/tracker node: 'cpp' (rclcpp) or 'py' (rclpy)"),
    ]
    tracker = LaunchConfiguration("tracker")
    tracker_params = [{"calibration_file": LaunchConfiguration("calibration_file")}]

    bag = ExecuteProcess(
        cmd=["ros2", "bag", "play", LaunchConfiguration("bag"), "--loop",
             "--rate", LaunchConfiguration("rate"),
             "--qos-profile-overrides-path", qos],
        output="screen",
        condition=IfCondition(LaunchConfiguration("play_bag")),
    )

    nodes = [
        Node(package="av_perception", executable="detector_node", output="screen",
             parameters=[{"model": LaunchConfiguration("model"),
                          "device": LaunchConfiguration("device")}]),
        # Same topics, parameters and output; test_ros/test_cpp_parity.py checks the cores agree.
        Node(package="av_perception_cpp", executable="fusion_tracker_node", output="screen",
             parameters=tracker_params, condition=IfCondition(EqualsSubstitution(tracker, "cpp"))),
        Node(package="av_perception", executable="fusion_tracker_node", output="screen",
             parameters=tracker_params, condition=IfCondition(EqualsSubstitution(tracker, "py"))),
        Node(package="av_perception", executable="decision_node", output="screen"),
        Node(package="rosbridge_server", executable="rosbridge_websocket", output="screen",
             parameters=[{"port": 9090}]),
    ]
    return LaunchDescription(args + [bag] + nodes)
