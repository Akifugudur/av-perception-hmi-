#include <gtest/gtest.h>

#include <cmath>
#include <cstdio>
#include <fstream>
#include <limits>
#include <random>
#include <vector>

#include "av_perception_cpp/confidence.hpp"
#include "av_perception_cpp/geometry.hpp"
#include "av_perception_cpp/tracker.hpp"

using namespace av_core;

namespace
{
const Mat3 K{{{1000, 0, 800}, {0, 1000, 450}, {0, 0, 1}}};

Detection det(const Box & b, const std::string & label, double score = 0.9,
              std::optional<RangeEstimate> r = std::nullopt)
{
  return {b, label, score, r};
}
}  // namespace

TEST(Geometry, IdentityQuaternionAndRigidInverse)
{
  const Mat3 R = quat_to_rot(0, 0, 0, 2);  // normalised
  EXPECT_DOUBLE_EQ(R[0][0], 1.0);
  EXPECT_DOUBLE_EQ(R[0][1], 0.0);
  Transform T;
  T.R = quat_to_rot(0, 0, std::sin(0.4), std::cos(0.4));
  T.t = {1, -2, 3};
  const Point p{0.5, 4, -1};
  const Point back = T.inverse().apply(T.apply(p));
  for (int i = 0; i < 3; ++i) {
    EXPECT_NEAR(back[i], p[i], 1e-12);
  }
  EXPECT_THROW(quat_to_rot(0, 0, 0, 0), std::invalid_argument);
}

TEST(Geometry, StaticTreeLooksUpAcrossSiblings)
{
  StaticTransformTree tree;
  Transform cam, lidar;
  cam.t = {1.5, 0, 1.5};
  lidar.t = {1.0, 0, 1.8};
  tree.add("base_link", "CAM_FRONT", cam);
  tree.add("base_link", "LIDAR_TOP", lidar);
  const auto T = tree.lookup("CAM_FRONT", "LIDAR_TOP");
  ASSERT_TRUE(T.has_value());
  const Point p = T->apply({0, 0, 0});  // LiDAR origin seen from the camera
  EXPECT_NEAR(p[0], -0.5, 1e-12);
  EXPECT_NEAR(p[2], 0.3, 1e-12);
  EXPECT_FALSE(tree.lookup("CAM_FRONT", "map").has_value());
}

TEST(Geometry, ProjectionDropsPointsBehindCamera)
{
  const auto proj = project_points(K, {{1, 0, 10}, {0, 0, -5}, {0, 0, 0.5}});
  ASSERT_EQ(proj.uv.size(), 1u);
  EXPECT_DOUBLE_EQ(proj.uv[0][0], 900.0);
  EXPECT_DOUBLE_EQ(proj.uv[0][1], 450.0);
}

TEST(Geometry, RangeTakesNearestDenseClusterNotStrayPoint)
{
  std::vector<Point> pts;
  for (int i = 0; i < 20; ++i) {
    pts.push_back({0.01 * i - 0.1, 0.0, 12.0 + 0.01 * i});  // the pedestrian
    pts.push_back({0.01 * i - 0.1, 0.0, 40.0 + 0.01 * i});  // background behind it
  }
  pts.push_back({0.0, 0.0, 5.0});  // one stray point in front
  const auto r = estimate_box_range(project_points(K, pts), {700, 350, 900, 550});
  ASSERT_TRUE(r.has_value());
  EXPECT_NEAR(r->range_m, 12.095, 1e-9);  // median of 12.00 .. 12.19
  EXPECT_EQ(r->n_points, 20);
  EXPECT_FALSE(estimate_box_range(project_points(K, pts), {0, 0, 10, 10}).has_value());
}

TEST(Tracker, IouAndGroups)
{
  EXPECT_DOUBLE_EQ(iou({0, 0, 10, 10}, {0, 0, 10, 10}), 1.0);
  EXPECT_NEAR(iou({0, 0, 10, 10}, {5, 0, 15, 10}), 1.0 / 3.0, 1e-12);
  EXPECT_DOUBLE_EQ(iou({0, 0, 10, 10}, {20, 20, 30, 30}), 0.0);
  EXPECT_EQ(label_group("truck"), "vehicle");
  EXPECT_EQ(label_group("bicycle"), "two_wheeler");
  EXPECT_EQ(label_group("dog"), "dog");
}

TEST(Tracker, ConfirmsAfterMinHitsCoastsThenDrops)
{
  Tracker tr;
  const Box b{100, 100, 200, 300};
  EXPECT_TRUE(tr.update({det(b, "person")}, 0.0).empty());
  EXPECT_TRUE(tr.update({det(b, "person")}, 0.1).empty());
  auto out = tr.update({det(b, "person")}, 0.2);
  ASSERT_EQ(out.size(), 1u);
  EXPECT_EQ(out[0].id, 1u);
  EXPECT_EQ(tr.update({}, 0.3).size(), 1u);  // coasting
  EXPECT_EQ(tr.update({}, 0.4).size(), 1u);
  EXPECT_TRUE(tr.update({}, 0.5).empty());  // past max_coast: not reported
  for (int k = 0; k < 3; ++k) {
    tr.update({}, 0.6 + 0.1 * k);
  }
  EXPECT_TRUE(tr.tracks().empty());  // past max_misses: deleted
}

TEST(Tracker, VehicleLabelsShareOneTrackWithMajorityLabel)
{
  Tracker tr;
  const Box b{100, 100, 300, 200};
  tr.update({det(b, "car")}, 0.0);
  tr.update({det(b, "truck")}, 0.1);
  auto out = tr.update({det(b, "truck")}, 0.2);
  ASSERT_EQ(out.size(), 1u);
  EXPECT_EQ(out[0].label, "truck");
  EXPECT_EQ(tr.tracks().size(), 1u);
  // A tie keeps the current label.
  Track t;
  t.label = "car";
  t.vote_label("car");
  t.vote_label("truck");
  EXPECT_EQ(t.label, "car");
}

TEST(Tracker, RangeRateAndTimeToCollision)
{
  Tracker tr;
  const Box b{700, 300, 760, 450};
  std::vector<Track> out;
  for (int k = 0; k < 30; ++k) {
    const double t = 0.1 * k, z = 20.0 - 5.0 * t;  // closing at 5 m/s
    out = tr.update({det(b, "person", 0.9, RangeEstimate{z, 0.05, 0.0, 30})}, t);
  }
  ASSERT_EQ(out.size(), 1u);
  EXPECT_NEAR(out[0].range_rate, -5.0, 0.05);
  EXPECT_NEAR(out[0].ttc_s(), *out[0].range_m / 5.0, 0.1);
  Track still;
  EXPECT_TRUE(std::isinf(still.ttc_s()));
}

TEST(Tracker, TimeJumpBackResetsTracksButNotIds)
{
  Tracker tr;
  const Box b{100, 100, 200, 300};
  for (int k = 0; k < 3; ++k) {
    tr.update({det(b, "person")}, 10.0 + 0.1 * k);
  }
  tr.update({det(b, "person")}, 0.0);  // bag looped
  ASSERT_EQ(tr.tracks().size(), 1u);
  EXPECT_EQ(tr.tracks()[0].id, 2u);
  EXPECT_EQ(tr.tracks()[0].hits, 1);
}

TEST(Confidence, ExistenceGrowsWithEvidenceAndPlattLoads)
{
  Track t;
  t.score = 0.6;
  t.hits = 1;
  const double z1 = existence_logit(t);
  t.hits = 10;
  t.range_points = 20;
  const double z10 = existence_logit(t);
  EXPECT_GT(z10, z1);
  t.misses = 2;
  EXPECT_NEAR(existence_logit(t), z10 - 1.6, 1e-12);
  EXPECT_DOUBLE_EQ(sigmoid(0.0), 0.5);
  EXPECT_NEAR(sigmoid(-800.0), 0.0, 1e-300);  // no overflow

  const std::string path = testing::TempDir() + "platt.json";
  std::ofstream(path) << "{\n  \"a\": 0.7594342125376733,\n  \"b\": -4.52e-1\n}";
  const auto cal = PlattCalibrator::load(path);
  EXPECT_DOUBLE_EQ(cal.a, 0.7594342125376733);
  EXPECT_DOUBLE_EQ(cal.b, -0.452);
  EXPECT_THROW(PlattCalibrator::load(path + ".missing"), std::runtime_error);
}
