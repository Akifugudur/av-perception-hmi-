#include "av_perception_cpp/tracker.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <tuple>

namespace av_core
{

std::string label_group(const std::string & label)
{
  static const std::map<std::string, std::string> groups{
    {"car", "vehicle"}, {"truck", "vehicle"}, {"bus", "vehicle"},
    {"motorcycle", "two_wheeler"}, {"bicycle", "two_wheeler"}, {"person", "person"}};
  const auto it = groups.find(label);
  return it == groups.end() ? label : it->second;
}

double iou(const Box & a, const Box & b)
{
  const double ix1 = std::max(a[0], b[0]), iy1 = std::max(a[1], b[1]);
  const double ix2 = std::min(a[2], b[2]), iy2 = std::min(a[3], b[3]);
  const double inter = std::max(0.0, ix2 - ix1) * std::max(0.0, iy2 - iy1);
  if (inter == 0.0) {
    return 0.0;
  }
  const double area_a = (a[2] - a[0]) * (a[3] - a[1]);
  const double area_b = (b[2] - b[0]) * (b[3] - b[1]);
  return inter / (area_a + area_b - inter);
}

void Track::vote_label(const std::string & l)
{
  auto it = std::find_if(label_votes.begin(), label_votes.end(),
                         [&](const auto & v) {return v.first == l;});
  if (it == label_votes.end()) {
    label_votes.emplace_back(l, 1);
  } else {
    ++it->second;
  }
  int top = 0, current = 0;
  for (const auto & [name, n] : label_votes) {
    top = std::max(top, n);
    if (name == label) {
      current = n;
    }
  }
  if (current < top) {
    // like Counter.most_common(1): the first label (in insertion order) with the top count
    for (const auto & [name, n] : label_votes) {
      if (n == top) {
        label = name;
        break;
      }
    }
  }
}

double Track::ttc_s() const
{
  if (!range_m || range_updates < 2 || range_rate > -0.1) {
    return std::numeric_limits<double>::infinity();
  }
  return *range_m / -range_rate;
}

Tracker::Tracker(TrackerConfig config)
: cfg_(config) {}

std::vector<Track> Tracker::update(const std::vector<Detection> & detections, double t)
{
  if (last_t_ && t < *last_t_ - cfg_.time_jump_reset_s) {
    // Time went backwards (a looping bag restarted): drop the tracks, keep counting ids.
    tracks_.clear();
  }
  last_t_ = t;
  const auto [matches, unmatched] = associate(detections);
  std::vector<bool> matched(tracks_.size(), false);
  for (const auto & [ti, di] : matches) {
    update_track(tracks_[ti], detections[di], t);
    matched[ti] = true;
  }
  for (size_t ti = 0; ti < tracks_.size(); ++ti) {
    if (!matched[ti]) {
      ++tracks_[ti].misses;
      predict_range(tracks_[ti], t);
    }
  }
  for (size_t di : unmatched) {
    const Detection & d = detections[di];
    Track tr;
    tr.id = next_id_++;
    tr.label = d.label;
    tr.box = d.box;
    tr.score = d.score;
    tr.first_t = tr.last_t = t;
    tr.vote_label(d.label);
    update_range(tr, d.range_est, t);
    tracks_.push_back(std::move(tr));
  }
  tracks_.erase(std::remove_if(tracks_.begin(), tracks_.end(),
                               [&](const Track & tr) {return tr.misses > cfg_.max_misses;}),
                tracks_.end());
  return confirmed();
}

std::vector<Track> Tracker::confirmed() const
{
  std::vector<Track> out;
  for (const auto & tr : tracks_) {
    if (tr.hits >= cfg_.min_hits && tr.misses <= cfg_.max_coast) {
      out.push_back(tr);
    }
  }
  return out;
}

void Tracker::predict_range(Track & tr, double t)
{
  if (tr.range_m && tr.range_t && t > *tr.range_t) {
    tr.range_m = std::max(0.0, *tr.range_m + tr.range_rate * (t - *tr.range_t));
    tr.range_t = t;
  }
}

std::pair<std::vector<std::pair<size_t, size_t>>, std::vector<size_t>> Tracker::associate(
  const std::vector<Detection> & detections) const
{
  // Greedy matching by IoU within a label group; ties broken like Python's
  // sort(reverse=True) on (score, track index, detection index).
  std::vector<std::tuple<double, size_t, size_t>> pairs;
  for (size_t ti = 0; ti < tracks_.size(); ++ti) {
    for (size_t di = 0; di < detections.size(); ++di) {
      if (label_group(detections[di].label) != label_group(tracks_[ti].label)) {
        continue;
      }
      const double s = iou(tracks_[ti].box, detections[di].box);
      if (s >= cfg_.iou_threshold) {
        pairs.emplace_back(s, ti, di);
      }
    }
  }
  std::sort(pairs.begin(), pairs.end(), [](const auto & a, const auto & b) {return a > b;});
  std::vector<bool> used_t(tracks_.size(), false), used_d(detections.size(), false);
  std::vector<std::pair<size_t, size_t>> matches;
  for (const auto & [s, ti, di] : pairs) {
    (void)s;
    if (used_t[ti] || used_d[di]) {
      continue;
    }
    used_t[ti] = used_d[di] = true;
    matches.emplace_back(ti, di);
  }
  std::vector<size_t> unmatched;
  for (size_t di = 0; di < detections.size(); ++di) {
    if (!used_d[di]) {
      unmatched.push_back(di);
    }
  }
  return {matches, unmatched};
}

void Tracker::update_track(Track & tr, const Detection & d, double t) const
{
  const double a = cfg_.score_alpha;
  tr.box = d.box;
  tr.vote_label(d.label);
  tr.score = a * d.score + (1 - a) * tr.score;
  ++tr.hits;
  tr.misses = 0;
  tr.last_t = t;
  update_range(tr, d.range_est, t);
}

void Tracker::update_range(Track & tr, const std::optional<RangeEstimate> & r, double t) const
{
  if (!r) {
    return;
  }
  tr.lateral_m = r->lateral_m;
  tr.range_std_m = r->std_m;
  tr.range_points = r->n_points;
  if (!tr.range_m || !tr.range_t) {
    tr.range_m = r->range_m;
    tr.range_t = t;
    tr.range_updates = 1;
    return;
  }
  const double dt = t - *tr.range_t;
  if (dt <= 0) {
    return;
  }
  const double predicted = *tr.range_m + tr.range_rate * dt;
  const double residual = r->range_m - predicted;
  tr.range_m = predicted + cfg_.range_alpha * residual;
  const double rate = tr.range_rate + cfg_.range_beta * residual / dt;
  tr.range_rate = std::max(-cfg_.max_range_rate, std::min(cfg_.max_range_rate, rate));
  tr.range_t = t;
  ++tr.range_updates;
}

}  // namespace av_core
