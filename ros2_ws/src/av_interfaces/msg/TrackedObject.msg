# One confirmed track, fused with LiDAR range.
# Sentinels are used instead of NaN/Inf so the message survives JSON (rosbridge).

uint32 id
string label
float32 score             # EMA of detector scores (raw, uncalibrated)
float32 existence_prob    # calibrated probability that the object is real
float32[4] bbox           # x1 y1 x2 y2 in image pixels

bool has_range            # false if no LiDAR points supported the box
float32 range_m           # longitudinal distance along the camera axis
float32 range_std_m
float32 lateral_m         # + = right of the camera axis
float32 range_rate_mps    # negative = closing
float32 ttc_s             # time to collision; -1 if not closing
uint32 hits
