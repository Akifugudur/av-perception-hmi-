# Longitudinal driving decision plus everything the HMI needs to explain it.
# Maps onto Situation-Awareness-based Transparency (SAT) levels:
#   L1 (what):  action, primary_track_id
#   L2 (why):   reasons, p_*, range_m
#   L3 (next):  ttc_s, predicted_range_m

std_msgs/Header header

string action             # CRUISE | CAUTION | BRAKE, after stabilisation (what is shown)
string raw_action         # argmax of this frame alone, before stabilisation
float32 confidence        # probability of `action` (not smoothed)
float32 p_cruise
float32 p_caution
float32 p_brake

int32 primary_track_id    # -1 if none
string[] reasons

float32 range_m           # -1 if unknown
float32 ttc_s             # -1 if not closing
float32 predicted_range_m # range at the projection horizon; -1 if unknown
float32 horizon_s
