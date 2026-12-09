from oracle_events import events, oracle_label

C, A, B = "CRUISE", "CAUTION", "BRAKE"


def ts(n):
    return [100 + 0.5 * i for i in range(n)]


def test_labels():
    assert oracle_label("human.pedestrian.adult") == "person"
    assert oracle_label("vehicle.bus.rigid") == "truck"
    assert oracle_label("vehicle.car") == "car"
    assert oracle_label("vehicle.trailer") is None
    assert oracle_label("movable_object.barrier") is None


def test_benign_timing_is_not_an_error():
    oracle = [C, C, C, A, A, A, A, C, C, C, C, C]
    shown = [C, C, C, C, A, A, A, A, A, C, C, C]  # 0.5 s late, 1 s hold tail
    e = events(ts(12), oracle, shown)
    assert e["missed"] == [] and e["false_alarm"] == [] and e["over_brake"] == []
    assert e["onset_delay"] == 1 and e["hold_tail"] == 1


def test_real_errors_are_counted_with_time_and_duration():
    oracle = [C, C, C, B, B, B, B, C, C, C, C, C, C, C, A, A]
    shown = [C, C, C, C, C, C, C, C, C, B, B, B, C, C, A, A]
    e = events(ts(16), oracle, shown)
    assert e["missed"] == [{"t": 1.5, "dur_s": 2.0}]
    assert e["false_alarm"] == [{"t": 4.5, "dur_s": 1.5}]
    assert e["over_brake"] == [{"t": 4.5, "dur_s": 1.5}]


def test_warmup_miss_at_scene_start():
    e = events(ts(6), [A, A, A, C, C, C], [C, C, A, C, C, C])
    assert e["warmup"] == 1 and e["missed"] == []
