cmake_minimum_required(VERSION 3.8)
project(av_perception_cpp)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
  set(CMAKE_CXX_STANDARD_REQUIRED ON)
endif()
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra -Wpedantic -Werror)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(av_interfaces REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(vision_msgs REQUIRED)
find_package(tf2_msgs REQUIRED)
find_package(message_filters REQUIRED)

# ROS-free core: geometry, tracker, existence confidence.
add_library(av_core STATIC src/geometry.cpp src/tracker.cpp src/confidence.cpp)
target_include_directories(av_core PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)

add_executable(fusion_tracker_node src/fusion_tracker_node.cpp)
target_link_libraries(fusion_tracker_node av_core)
ament_target_dependencies(fusion_tracker_node
  rclcpp av_interfaces sensor_msgs vision_msgs tf2_msgs message_filters)

# Text-in/text-out driver for the Python-vs-C++ parity test.
add_executable(tracker_replay src/tracker_replay.cpp)
target_link_libraries(tracker_replay av_core)

install(TARGETS fusion_tracker_node tracker_replay DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY include/ DESTINATION include)

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  ament_add_gtest(test_core test/test_core.cpp)
  target_link_libraries(test_core av_core)
endif()

ament_package()
