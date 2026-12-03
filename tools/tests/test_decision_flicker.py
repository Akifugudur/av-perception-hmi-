from decision_flicker import episodes, flicker_metrics


def test_episodes():
    assert episodes([0, 1, 2, 3], ["CRUISE", "CAUTION", "CAUTION", "CRUISE"]) == [
        ("CRUISE", 0, 1), ("CAUTION", 1, 3), ("CRUISE", 3, 3)]


def test_flicker_metrics_counts_blinks_and_escalation_delay():
    ts = [0.1 * k for k in range(601)]  # one minute at 10 Hz
    raw = ["CRUISE"] * 601
    raw[100] = raw[300] = "CAUTION"  # two 0.1 s blinks
    m = flicker_metrics({"s": (ts, raw)}, {"s": raw})
    assert m["switches_per_min"] == 4 and m["blinks_per_min"] == 2
    assert m["max_escalation_delay_s"] == 0 and m["held_frames_pct"] == 0
    late = list(raw)
    late[100], late[101] = "CRUISE", "CAUTION"  # shown one frame late
    assert abs(flicker_metrics({"s": (ts, raw)}, {"s": late})["max_escalation_delay_s"] - 0.1) < 1e-9
