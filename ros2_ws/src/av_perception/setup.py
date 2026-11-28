from glob import glob

from setuptools import find_packages, setup

package_name = "av_perception"

setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
        ("share/" + package_name + "/config", glob("config/*")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Mehmet Akif Ugudur",
    description="Camera detection, camera-LiDAR fusion, tracking and an explainable decision.",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "detector_node = av_perception.nodes.detector_node:main",
            "fusion_tracker_node = av_perception.nodes.fusion_tracker_node:main",
            "decision_node = av_perception.nodes.decision_node:main",
        ],
    },
)
