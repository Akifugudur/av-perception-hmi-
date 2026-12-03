// Track existence probability: evidence logit + Platt calibration.
// C++ port of the runtime part of av_perception/core/confidence.py (fitting stays in Python).
#pragma once

#include <string>

#include "av_perception_cpp/tracker.hpp"

namespace av_core
{

double sigmoid(double x);
double logit(double p, double eps = 1e-6);
/// Evidence (logit units) that a track is a real object: score, persistence, LiDAR, misses.
double existence_logit(const Track & track);

struct PlattCalibrator
{
  double a = 1.0;  // identity until fitted
  double b = 0.0;
  double operator()(double z) const {return sigmoid(a * z + b);}
  /// Reads {"a": ..., "b": ...} as written by tools/calibrate_existence.py. Throws on error.
  static PlattCalibrator load(const std::string & path);
};

}  // namespace av_core
