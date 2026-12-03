import math

import pytest

from av_perception.core.decision import BRAKE, CAUTION, CRUISE, ObjectState, decide


def ped(range_m=10.0, lateral=0.0, rate=0.0, p=0.95, ttc=None, label="person", oid=1):
    if ttc is None:
        ttc = range_m / -rate if rate < -0.1 else math.inf
    return ObjectState(id=oid, label=label, existence_prob=p, range_m=range_m,
                       range_std_m=0.1, lateral_m=lateral, range_rate_mps=rate, ttc_s=ttc)


def test_empty_scene_cruises_confidently():
    d = decide([])
    assert d.action == CRUISE
    assert d.confidence == pytest.approx(1.0)
    assert d.primary is None


def test_pedestrian_in_path_closing_fast_brakes():
    d = decide([ped(range_m=9.0, rate=-9.0)])  # TTC 1.0 s, well under the 2 s limit
    assert d.action == BRAKE
    assert d.confidence > 0.85
    assert d.primary.id == 1
    assert any("Time to collision" in r for r in d.reasons)
    assert d.predicted_range_m == pytest.approx(0.0)


def test_pedestrian_beside_path_is_caution_not_brake():
    d = decide([ped(range_m=9.0, lateral=2.6, rate=-6.0)])
    assert d.action == CAUTION


def test_parked_car_beside_road_is_not_given_as_reason():
    d = decide([ped(range_m=16.0, lateral=4.2, rate=-10.0, label="car")])
    assert d.action == CRUISE
    assert d.primary is None
    assert d.reasons == ["No relevant object in or near the driving path"]


def test_far_static_car_cruises():
    d = decide([ped(range_m=40.0, label="car")])
    assert d.action == CRUISE


def test_uncertain_detection_lowers_confidence():
    sure = decide([ped(range_m=9.0, rate=-6.0, p=0.95)])
    unsure = decide([ped(range_m=9.0, rate=-6.0, p=0.6)])
    assert unsure.p_brake < sure.p_brake
    assert unsure.confidence < sure.confidence


def test_object_on_lane_edge_is_uncertain():
    centre = decide([ped(range_m=9.0, lateral=0.0, rate=-6.0)])
    edge = decide([ped(range_m=9.0, lateral=1.5, rate=-6.0)])
    assert edge.p_brake == pytest.approx(centre.p_brake / 2, rel=0.1)


def test_probabilities_sum_to_one():
    d = decide([ped(range_m=12, rate=-4), ped(range_m=25, lateral=3, label="car", oid=2)])
    assert d.p_cruise + d.p_caution + d.p_brake == pytest.approx(1.0)


def test_irrelevant_and_unmeasured_objects():
    d = decide([
        ped(label="traffic light"),
        ObjectState(id=3, label="person", existence_prob=0.9, range_m=None),
    ])
    assert d.action == CRUISE
    assert any("without distance" in r for r in d.reasons)


# --- stabiliser ------------------------------------------------------------------------

from av_perception.core.decision import DecisionStabilizer, StabilizerConfig  # noqa: E402


def run(seq, hold_s=1.0, dt=0.1):
    st = DecisionStabilizer(StabilizerConfig(hold_s=hold_s))
    return [st.update(a, k * dt) for k, a in enumerate(seq)]


def test_escalation_is_never_delayed():
    seq = ["CRUISE", "CAUTION", "BRAKE", "CRUISE", "BRAKE"]
    out = run(seq)
    assert out[1] == "CAUTION" and out[2] == "BRAKE" and out[4] == "BRAKE"


def test_flicker_is_held_but_a_lasting_drop_goes_through():
    seq = ["CAUTION", "CRUISE", "CAUTION", "CRUISE", "CRUISE"] + ["CRUISE"] * 12
    out = run(seq, hold_s=1.0)
    assert out[:5] == ["CAUTION"] * 5  # short dips are not shown
    # raw has been CRUISE since t=0.3, so the hold ends at t=1.3 (frame 13)
    assert out[12] == "CAUTION" and out[13] == "CRUISE"


def test_hold_zero_is_raw():
    seq = ["CAUTION", "CRUISE", "CAUTION", "BRAKE", "CRUISE"]
    assert run(seq, hold_s=0) == seq


def test_stabilizer_resets_on_time_jump():
    st = DecisionStabilizer()
    st.update("BRAKE", 100.0)
    assert st.update("CRUISE", 81.0) == "CRUISE"
