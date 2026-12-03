// Camera/LiDAR geometry: rigid transforms, projection and per-box range estimation.
// C++ port of av_perception/core/geometry.py; same conventions:
//  * camera frame is the optical frame: x right, y down, z forward
//  * a Transform T_target_source maps points expressed in source into target
#pragma once

#include <array>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace av_core
{

using Point = std::array<double, 3>;
using Mat3 = std::array<std::array<double, 3>, 3>;
using Box = std::array<double, 4>;  // x1, y1, x2, y2 (pixels)

/// Unit quaternion (x, y, z, w) -> rotation matrix. Throws on a zero-norm quaternion.
Mat3 quat_to_rot(double x, double y, double z, double w);

struct Transform
{
  Mat3 R{{{1, 0, 0}, {0, 1, 0}, {0, 0, 1}}};
  Point t{0, 0, 0};

  Point apply(const Point & p) const;
  Transform operator*(const Transform & o) const;  // (this * o).apply(p) == apply(o.apply(p))
  Transform inverse() const;  // rigid inverse: R^T, -R^T t
};

/// Points in front of the camera (z > min_depth), projected with intrinsics K.
struct Projection
{
  std::vector<std::array<double, 2>> uv;
  std::vector<Point> xyz;  // the kept camera-frame points, same order as uv
};

Projection project_points(const Mat3 & K, const std::vector<Point> & points_cam,
                          double min_depth = 1.0);

/// Minimal static TF tree (parent -> child), standing in for tf2 for static extrinsics.
class StaticTransformTree
{
public:
  void add(const std::string & parent, const std::string & child, const Transform & T_parent_child);
  /// T_target_source, or nullopt if the frames are not connected (yet).
  std::optional<Transform> lookup(const std::string & target, const std::string & source) const;

private:
  std::pair<std::string, Transform> to_root(const std::string & frame) const;
  std::map<std::string, std::pair<std::string, Transform>> parent_;  // child -> (parent, T)
};

/// Distance to an object, measured from LiDAR points inside its image box.
struct RangeEstimate
{
  double range_m;    // longitudinal distance along the camera axis (z)
  double std_m;      // spread of the supporting points
  double lateral_m;  // signed lateral offset of the object's centre (x, + = right)
  int n_points;
};

/// Nearest dense cluster of points inside the (shrunk) box; see geometry.py.
std::optional<RangeEstimate> estimate_box_range(
  const Projection & proj, const Box & box, double shrink = 0.2, int min_points = 3,
  double gap_m = 1.0);

}  // namespace av_core
