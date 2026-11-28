# ROS 2 Jazzy + YOLO perception stack.
# CPU by default; build with TORCH_INDEX=https://download.pytorch.org/whl/cu124 for GPU
# (docker-compose.gpu.yml does that).
ARG ROS_DISTRO=jazzy
FROM ros:${ROS_DISTRO}-ros-base

ARG ROS_DISTRO=jazzy
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ENV PIP_BREAK_SYSTEM_PACKAGES=1 PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3-pip python3-pytest libgl1 libglib2.0-0 \
      ros-${ROS_DISTRO}-vision-msgs \
      ros-${ROS_DISTRO}-rosbridge-server \
      ros-${ROS_DISTRO}-sensor-msgs-py \
      ros-${ROS_DISTRO}-message-filters \
      ros-${ROS_DISTRO}-tf2-ros \
      ros-${ROS_DISTRO}-rosbag2-storage-mcap \
    && rm -rf /var/lib/apt/lists/*

# numpy<2: Ubuntu 24.04's ROS Python packages are built against numpy 1.26.
RUN pip install torch torchvision --index-url ${TORCH_INDEX} \
 && pip install "numpy<2" "ultralytics>=8.3,<9"

# Bake the weights into the image so `docker compose up` needs no network at runtime.
WORKDIR /models
RUN python3 -c "from ultralytics import YOLO; YOLO('yolo11n.pt')"

WORKDIR /ws
COPY ros2_ws/src src
RUN source /opt/ros/${ROS_DISTRO}/setup.bash && colcon build --event-handlers console_direct-

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
CMD ["ros2", "launch", "av_perception", "pipeline.launch.py"]
