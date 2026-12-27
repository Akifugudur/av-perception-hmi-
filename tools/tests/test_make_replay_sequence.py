from make_replay_sequence import ego_speeds


def test_standing_car_has_zero_speed():
    ts = [i / 12 for i in range(24)]
    assert ego_speeds(ts, [(5.0, 7.0)] * 24) == [0.0] * 24


def test_constant_speed_also_at_the_ends():
    ts = [i / 12 for i in range(36)]
    v = ego_speeds(ts, [(3 * t, 4 * t) for t in ts])
    assert all(abs(x - 5) < 1e-6 for x in v)


def test_car_that_drives_off():
    ts = [i / 12 for i in range(48)]
    v = ego_speeds(ts, [(max(0.0, 6 * (t - 2)), 0.0) for t in ts])
    assert v[0] == 0 and v[12] == 0 and abs(v[-1] - 6) < 1e-6


def test_single_frame():
    assert ego_speeds([1.0], [(0.0, 0.0)]) == [0.0]
