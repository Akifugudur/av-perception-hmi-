#include "av_perception_cpp/geometry.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <set>
#include <stdexcept>

namespace av_core
{

Mat3 quat_to_rot(double x, double y, double z, double w)
{
  const double n = std::sqrt(x * x + y * y + z * z + w * w);
  if (n == 0.0) {
    throw std::invalid_argument("zero-norm quaternion");
  }
  x /= n; y /= n; z /= n; w /= n;
  return {{
    {1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)},
    {2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)},
    {2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)},
  }};
}

Point Transform::apply(const Point & p) const
{
  Point out;
  for (int i = 0; i < 3; ++i) {
    out[i] = R[i][0] * p[0] + R[i][1] * p[1] + R[i][2] * p[2] + t[i];
  }
  return out;
}

Transform Transform::operator*(const Transform & o) const
{
  Transform out;
  for (int i = 0; i < 3; ++i) {
    for (int j = 0; j < 3; ++j) {
      out.R[i][j] = R[i][0] * o.R[0][j] + R[i][1] * o.R[1][j] + R[i][2] * o.R[2][j];
    }
  }
  out.t = apply(o.t);
  return out;
}

Transform Transform::inverse() const
{
  Transform out;
  for (int i = 0; i < 3; ++i) {
    for (int j = 0; j < 3; ++j) {
      out.R[i][j] = R[j][i];
    }
  }
  for (int i = 0; i < 3; ++i) {
    out.t[i] = -(out.R[i][0] * t[0] + out.R[i][1] * t[1] + out.R[i][2] * t[2]);
  }
  return out;
}

Projection project_points(const Mat3 & K, const std::vector<Point> & points_cam, double min_depth)
{
  Projection out;
  out.uv.reserve(points_cam.size());
  out.xyz.reserve(points_cam.size());
  for (const auto & p : points_cam) {
    if (!(p[2] > min_depth)) {
      continue;
    }
    const double u = K[0][0] * p[0] + K[0][1] * p[1] + K[0][2] * p[2];
    const double v = K[1][0] * p[0] + K[1][1] * p[1] + K[1][2] * p[2];
    const double w = K[2][0] * p[0] + K[2][1] * p[1] + K[2][2] * p[2];
    out.uv.push_back({u / w, v / w});
    out.xyz.push_back(p);
  }
  return out;
}

void StaticTransformTree::add(
  const std::string & parent, const std::string & child, const Transform & T_parent_child)
{
  parent_[child] = {parent, T_parent_child};
}

std::pair<std::string, Transform> StaticTransformTree::to_root(const std::string & frame) const
{
  Transform T;
  std::string f = frame;
  std::set<std::string> seen;
  for (auto it = parent_.find(f); it != parent_.end(); it = parent_.find(f)) {
    if (!seen.insert(f).second) {
      throw std::runtime_error("cycle in transform tree at '" + f + "'");
    }
    T = it->second.second * T;
    f = it->second.first;
  }
  return {f, T};
}

std::optional<Transform> StaticTransformTree::lookup(
  const std::string & target, const std::string & source) const
{
  const auto [root_t, T_root_target] = to_root(target);
  const auto [root_s, T_root_source] = to_root(source);
  if (root_t != root_s) {
    return std::nullopt;
  }
  return T_root_target.inverse() * T_root_source;
}

namespace
{

double median(std::vector<double> v)
{
  std::sort(v.begin(), v.end());
  const size_t n = v.size();
  return n % 2 ? v[n / 2] : (v[n / 2 - 1] + v[n / 2]) / 2.0;
}

double population_std(const std::vector<double> & v)
{
  const double mean = std::accumulate(v.begin(), v.end(), 0.0) / static_cast<double>(v.size());
  double ss = 0.0;
  for (double x : v) {
    ss += (x - mean) * (x - mean);
  }
  return std::sqrt(ss / static_cast<double>(v.size()));
}

}  // namespace

std::optional<RangeEstimate> estimate_box_range(
  const Projection & proj, const Box & box, double shrink, int min_points, double gap_m)
{
  const double x1 = box[0], y1 = box[1], x2 = box[2], y2 = box[3];
  const double w = x2 - x1, h = y2 - y1;
  if (w <= 0 || h <= 0 || proj.uv.empty()) {
    return std::nullopt;
  }
  const double sx = w * shrink, sy = h * shrink;
  std::vector<Point> pts;
  for (size_t i = 0; i < proj.uv.size(); ++i) {
    const auto & uv = proj.uv[i];
    if (uv[0] >= x1 + sx && uv[0] <= x2 - sx && uv[1] >= y1 + sy && uv[1] <= y2 - sy) {
      pts.push_back(proj.xyz[i]);
    }
  }
  if (static_cast<int>(pts.size()) < min_points) {
    return std::nullopt;
  }
  // Nearest dense cluster: walk the points by depth, split where the gap exceeds gap_m,
  // take the first run with at least min_points. A stray point in front cannot win.
  std::sort(pts.begin(), pts.end(), [](const Point & a, const Point & b) {return a[2] < b[2];});
  size_t start = 0;
  for (size_t i = 1; i <= pts.size(); ++i) {
    if (i == pts.size() || pts[i][2] - pts[i - 1][2] > gap_m) {
      if (static_cast<int>(i - start) >= min_points) {
        std::vector<double> z, x;
        for (size_t k = start; k < i; ++k) {
          z.push_back(pts[k][2]);
          x.push_back(pts[k][0]);
        }
        return RangeEstimate{median(z), population_std(z), median(x), static_cast<int>(z.size())};
      }
      start = i;
    }
  }
  return std::nullopt;
}

}  // namespace av_core
