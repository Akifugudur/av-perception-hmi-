// Runs the C++ core on a text scenario, for the Python-vs-C++ parity test
// (av_perception/test_ros/test_cpp_parity.py). No ROS needed.
//
// stdin, whitespace separated:
//   calib <a> <b>
//   K <k00> ... <k22>
//   frame <t> <n_dets> <n_points>
//   det <x1> <y1> <x2> <y2> <label> <score>      (n_dets times)
//   pt <x> <y> <z>                               (n_points times, camera frame)
// stdout, per frame: "frame <t> <n>" and n lines
//   trk id label score x1 y1 x2 y2 hits misses has_range range rate std lateral ttc p_exist
#include <cstdio>
#include <iostream>
#include <string>
#include <vector>

#include "av_perception_cpp/confidence.hpp"
#include "av_perception_cpp/geometry.hpp"
#include "av_perception_cpp/tracker.hpp"

int main()
{
  av_core::Tracker tracker;
  av_core::PlattCalibrator cal;
  av_core::Mat3 K{};
  std::string tag;
  while (std::cin >> tag) {
    if (tag == "calib") {
      std::cin >> cal.a >> cal.b;
    } else if (tag == "K") {
      for (auto & row : K) {
        for (auto & v : row) {
          std::cin >> v;
        }
      }
    } else if (tag == "frame") {
      double t;
      size_t n_dets, n_pts;
      std::cin >> t >> n_dets >> n_pts;
      std::vector<av_core::Detection> dets(n_dets);
      for (auto & d : dets) {
        std::cin >> tag >> d.box[0] >> d.box[1] >> d.box[2] >> d.box[3] >> d.label >> d.score;
      }
      std::vector<av_core::Point> pts(n_pts);
      for (auto & p : pts) {
        std::cin >> tag >> p[0] >> p[1] >> p[2];
      }
      const auto proj = av_core::project_points(K, pts);
      for (auto & d : dets) {
        d.range_est = av_core::estimate_box_range(proj, d.box);
      }
      const auto tracks = tracker.update(dets, t);
      std::printf("frame %.17g %zu\n", t, tracks.size());
      for (const auto & tr : tracks) {
        const bool has_range = tr.range_m && tr.lateral_m;
        std::printf("trk %u %s %.17g %.17g %.17g %.17g %.17g %d %d %d %.17g %.17g %.17g %.17g %.17g %.17g\n",
                    tr.id, tr.label.c_str(), tr.score, tr.box[0], tr.box[1], tr.box[2], tr.box[3],
                    tr.hits, tr.misses, has_range ? 1 : 0, has_range ? *tr.range_m : -1.0,
                    tr.range_rate, tr.range_std_m, has_range ? *tr.lateral_m : 0.0, tr.ttc_s(),
                    cal(av_core::existence_logit(tr)));
      }
    } else {
      std::cerr << "unknown tag " << tag << "\n";
      return 1;
    }
  }
  return 0;
}
