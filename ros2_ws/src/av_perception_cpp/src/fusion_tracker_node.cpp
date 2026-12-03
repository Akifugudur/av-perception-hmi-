// Camera-LiDAR fusion and tracking: rclcpp port of av_perception/nodes/fusion_tracker_node.py.
//
// Subscribes:  vision_msgs/Detection2DArray  /perception/detections
//              sensor_msgs/PointCloud2       ~lidar_topic
//              sensor_msgs/CameraInfo        ~camera_info_topic
//              /tf_static                    (LiDAR -> camera extrinsics)
// Publishes:   av_interfaces/TrackedObjectArray  /perception/tracks
//
// Same topics, parameters and output as the Python node, so the two are drop-in
// replacements (pipeline.launch.py tracker:=cpp|py).
#include <cmath>
#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <vector>

#include <message_filters/subscriber.h>
#include <message_filters/sync_policies/approximate_time.h>
#include <message_filters/synchronizer.h>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/camera_info.hpp>
#include <sensor_msgs/msg/point_cloud2.hpp>
#include <sensor_msgs/point_cloud2_iterator.hpp>
#include <tf2_msgs/msg/tf_message.hpp>
#include <vision_msgs/msg/detection2_d_array.hpp>

#include "av_interfaces/msg/tracked_object_array.hpp"
#include "av_perception_cpp/confidence.hpp"
#include "av_perception_cpp/geometry.hpp"
#include "av_perception_cpp/tracker.hpp"

namespace
{

using vision_msgs::msg::Detection2DArray;
using sensor_msgs::msg::PointCloud2;
using SyncPolicy = message_filters::sync_policies::ApproximateTime<Detection2DArray, PointCloud2>;

double stamp_to_sec(const builtin_interfaces::msg::Time & s)
{
  return s.sec + s.nanosec * 1e-9;
}

}  // namespace

class FusionTrackerNode : public rclcpp::Node
{
public:
  explicit FusionTrackerNode(const rclcpp::NodeOptions & options = rclcpp::NodeOptions())
  : Node("fusion_tracker", options)
  {
    const auto lidar_topic = declare_parameter<std::string>("lidar_topic", "/LIDAR_TOP");
    const auto info_topic = declare_parameter<std::string>("camera_info_topic", "/CAM_FRONT/camera_info");
    const double slop = declare_parameter<double>("sync_slop_s", 0.06);
    const auto cal_file = declare_parameter<std::string>("calibration_file", "");
    av_core::TrackerConfig cfg;
    cfg.min_hits = static_cast<int>(declare_parameter<int64_t>("min_hits", 3));
    tracker_ = av_core::Tracker(cfg);

    if (!cal_file.empty()) {
      calibrator_ = av_core::PlattCalibrator::load(cal_file);
      RCLCPP_INFO(get_logger(), "existence calibrator a=%.3f b=%.3f from %s",
                  calibrator_.a, calibrator_.b, cal_file.c_str());
    } else {
      RCLCPP_WARN(get_logger(), "no calibration_file: existence probabilities are uncalibrated");
    }

    // Static extrinsics only, read straight from /tf_static: a tf2 listener would also
    // take the dynamic /tf, whose stamps jump back every time a looping bag restarts.
    tf_sub_ = create_subscription<tf2_msgs::msg::TFMessage>(
      "/tf_static", rclcpp::QoS(10).reliable().transient_local(),
      [this](const tf2_msgs::msg::TFMessage & msg) {on_tf_static(msg);});
    info_sub_ = create_subscription<sensor_msgs::msg::CameraInfo>(
      info_topic, 10, [this](const sensor_msgs::msg::CameraInfo & msg) {
        for (int i = 0; i < 3; ++i) {
          for (int j = 0; j < 3; ++j) {
            K_[i][j] = msg.k[3 * i + j];
          }
        }
        have_K_ = true;
      });

    det_sub_.subscribe(this, "/perception/detections");
    pc_sub_.subscribe(this, lidar_topic);
    sync_ = std::make_shared<message_filters::Synchronizer<SyncPolicy>>(
      SyncPolicy(20), det_sub_, pc_sub_);
    sync_->setMaxIntervalDuration(rclcpp::Duration::from_seconds(slop));
    sync_->registerCallback(
      std::bind(&FusionTrackerNode::on_synced, this, std::placeholders::_1, std::placeholders::_2));
    pub_ = create_publisher<av_interfaces::msg::TrackedObjectArray>("/perception/tracks", 10);
  }

private:
  void on_tf_static(const tf2_msgs::msg::TFMessage & msg)
  {
    for (const auto & tf : msg.transforms) {
      const auto & q = tf.transform.rotation;
      const auto & t = tf.transform.translation;
      try {
        av_core::Transform T;
        T.R = av_core::quat_to_rot(q.x, q.y, q.z, q.w);
        T.t = {t.x, t.y, t.z};
        static_tf_.add(tf.header.frame_id, tf.child_frame_id, T);
      } catch (const std::exception & e) {
        RCLCPP_WARN(get_logger(), "ignoring transform %s -> %s: %s",
                    tf.header.frame_id.c_str(), tf.child_frame_id.c_str(), e.what());
      }
    }
  }

  void on_synced(const Detection2DArray::ConstSharedPtr & dets, const PointCloud2::ConstSharedPtr & cloud)
  {
    if (!have_K_) {
      return;
    }
    if (!T_cam_lidar_) {
      // Cached once; ego motion between sweep and exposure (<= 25 ms) is ignored.
      T_cam_lidar_ = static_tf_.lookup(dets->header.frame_id, cloud->header.frame_id);
      if (!T_cam_lidar_) {
        RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 5000, "waiting for /tf_static %s->%s",
                             cloud->header.frame_id.c_str(), dets->header.frame_id.c_str());
        return;
      }
    }

    std::vector<av_core::Point> pts;
    pts.reserve(cloud->width * cloud->height);
    sensor_msgs::PointCloud2ConstIterator<float> x(*cloud, "x"), y(*cloud, "y"), z(*cloud, "z");
    for (; x != x.end(); ++x, ++y, ++z) {
      if (std::isfinite(*x) && std::isfinite(*y) && std::isfinite(*z)) {
        pts.push_back(T_cam_lidar_->apply({*x, *y, *z}));
      }
    }
    const auto proj = av_core::project_points(K_, pts);

    std::vector<av_core::Detection> detections;
    for (const auto & d : dets->detections) {
      if (d.results.empty()) {
        continue;
      }
      const double cx = d.bbox.center.position.x, cy = d.bbox.center.position.y;
      const av_core::Box box{cx - d.bbox.size_x / 2, cy - d.bbox.size_y / 2,
                             cx + d.bbox.size_x / 2, cy + d.bbox.size_y / 2};
      const auto & hyp = d.results[0].hypothesis;
      detections.push_back({box, hyp.class_id, hyp.score, av_core::estimate_box_range(proj, box)});
    }

    const auto tracks = tracker_.update(detections, stamp_to_sec(dets->header.stamp));

    av_interfaces::msg::TrackedObjectArray out;
    out.header = dets->header;
    for (const auto & tr : tracks) {
      av_interfaces::msg::TrackedObject o;
      o.id = tr.id;
      o.label = tr.label;
      o.score = static_cast<float>(tr.score);
      o.existence_prob = static_cast<float>(calibrator_(av_core::existence_logit(tr)));
      for (int i = 0; i < 4; ++i) {
        o.bbox[i] = static_cast<float>(tr.box[i]);
      }
      o.has_range = tr.range_m.has_value() && tr.lateral_m.has_value();
      o.range_m = o.has_range ? static_cast<float>(*tr.range_m) : -1.0f;
      o.range_std_m = static_cast<float>(tr.range_std_m);
      o.lateral_m = o.has_range ? static_cast<float>(*tr.lateral_m) : 0.0f;
      o.range_rate_mps = static_cast<float>(tr.range_rate);
      o.ttc_s = std::isinf(tr.ttc_s()) ? -1.0f : static_cast<float>(tr.ttc_s());
      o.hits = static_cast<uint32_t>(tr.hits);
      out.objects.push_back(o);
    }
    pub_->publish(out);
  }

  av_core::Tracker tracker_;
  av_core::PlattCalibrator calibrator_;
  av_core::StaticTransformTree static_tf_;
  std::optional<av_core::Transform> T_cam_lidar_;
  av_core::Mat3 K_{};
  bool have_K_ = false;

  rclcpp::Subscription<tf2_msgs::msg::TFMessage>::SharedPtr tf_sub_;
  rclcpp::Subscription<sensor_msgs::msg::CameraInfo>::SharedPtr info_sub_;
  message_filters::Subscriber<Detection2DArray> det_sub_;
  message_filters::Subscriber<PointCloud2> pc_sub_;
  std::shared_ptr<message_filters::Synchronizer<SyncPolicy>> sync_;
  rclcpp::Publisher<av_interfaces::msg::TrackedObjectArray>::SharedPtr pub_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<FusionTrackerNode>());
  rclcpp::shutdown();
  return 0;
}
