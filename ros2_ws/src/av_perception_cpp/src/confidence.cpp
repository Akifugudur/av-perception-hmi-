#include "av_perception_cpp/confidence.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <regex>
#include <sstream>
#include <stdexcept>

namespace av_core
{

double sigmoid(double x)
{
  if (x >= 0) {
    return 1.0 / (1.0 + std::exp(-x));
  }
  const double e = std::exp(x);
  return e / (1.0 + e);
}

double logit(double p, double eps)
{
  p = std::min(std::max(p, eps), 1 - eps);
  return std::log(p / (1 - p));
}

double existence_logit(const Track & track)
{
  double z = logit(track.score);  // detector evidence
  z += 0.6 * std::log1p(std::max(track.hits - 1, 0)) - 0.6;  // persistence over frames
  if (track.range_points >= 3) {  // independent LiDAR confirmation
    z += 0.5;
  }
  z -= 0.8 * track.misses;
  return z;
}

PlattCalibrator PlattCalibrator::load(const std::string & path)
{
  std::ifstream f(path);
  if (!f) {
    throw std::runtime_error("cannot read " + path);
  }
  std::stringstream ss;
  ss << f.rdbuf();
  const std::string text = ss.str();
  PlattCalibrator cal;
  for (auto [key, out] : {std::pair<const char *, double *>{"a", &cal.a}, {"b", &cal.b}}) {
    const std::regex re(std::string("\"") + key +
      R"("\s*:\s*(-?[0-9]+(\.[0-9]*)?([eE][-+]?[0-9]+)?))");
    std::smatch m;
    if (!std::regex_search(text, m, re)) {
      throw std::runtime_error(std::string("no \"") + key + "\" in " + path);
    }
    *out = std::stod(m[1].str());
  }
  return cal;
}

}  // namespace av_core
