// SORT-style multi-object tracker with an alpha-beta range filter.
// C++ port of av_perception/core/tracker.py, kept output-identical to it
// (test_ros/test_cpp_parity.py checks every field on a random scenario).
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "av_perception_cpp/geometry.hpp"

namespace av_core
{

/// car/truck/bus -> vehicle, motorcycle/bicycle -> two_wheeler, else the label itself.
std::string label_group(const std::string & label);

double iou(const Box & a, const Box & b);

struct Detection
{
  Box box;
  std::string label;
  double score;
  std::optional<RangeEstimate> range_est;
};

struct Track
{
  uint32_t id = 0;
  std::string label;
  Box box{};
  double score = 0.0;  // EMA of detector scores
  double first_t = 0.0;
  double last_t = 0.0;
  int hits = 1;
  int misses = 0;  // consecutive frames without a matching detection
  std::optional<double> range_m;
  double range_rate = 0.0;  // m/s, negative = closing
  double range_std_m = 0.0;
  std::optional<double> lateral_m;
  int range_points = 0;
  int range_updates = 0;
  std::optional<double> range_t;
  std::vector<std::pair<std::string, int>> label_votes;  // insertion order breaks ties

  /// Majority vote; keeps the current label on a tie so it does not flicker.
  void vote_label(const std::string & label);
  double age_s() const {return last_t - first_t;}
  /// Time to collision under constant range rate; +inf if not closing.
  double ttc_s() const;
};

struct TrackerConfig
{
  double iou_threshold = 0.3;
  int min_hits = 3;
  int max_misses = 5;
  int max_coast = 2;
  double score_alpha = 0.4;
  double range_alpha = 0.5;
  double range_beta = 0.2;
  double max_range_rate = 30.0;
  double time_jump_reset_s = 0.5;
};

class Tracker
{
public:
  explicit Tracker(TrackerConfig config = TrackerConfig{});
  /// Advance to time t (seconds); returns the confirmed tracks.
  std::vector<Track> update(const std::vector<Detection> & detections, double t);
  std::vector<Track> confirmed() const;
  const std::vector<Track> & tracks() const {return tracks_;}
  const TrackerConfig & config() const {return cfg_;}

private:
  std::pair<std::vector<std::pair<size_t, size_t>>, std::vector<size_t>> associate(
    const std::vector<Detection> & detections) const;
  void update_track(Track & tr, const Detection & d, double t) const;
  void update_range(Track & tr, const std::optional<RangeEstimate> & r, double t) const;
  static void predict_range(Track & tr, double t);

  TrackerConfig cfg_;
  std::vector<Track> tracks_;
  uint32_t next_id_ = 1;
  std::optional<double> last_t_;
};

}  // namespace av_core
