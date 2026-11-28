"""Pure-Python perception/decision core.

Nothing in this package imports ROS. The ROS nodes are thin adapters around it,
which keeps the logic unit-testable on any machine (and in CI) without a ROS install.
"""
