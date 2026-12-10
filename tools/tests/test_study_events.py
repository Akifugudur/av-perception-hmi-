import json

import pytest

from study_events import (
    Frame, alert_runs, auc, classify_press, clip_events, confidence_check, confidence_samples,
    main, oracle_at, rotation_plan, score_clip,
)

FPS = 12


def frames_from(spec):
    """spec: [(seconds, action, confidence), ...] -> frames at 12 fps."""
    out = []
    for dur, action, conf in spec:
        for _ in range(int(round(dur * FPS))):
            out.append(Frame(len(out) / FPS, action, conf))
    return out


# 0-4 s cruise, 4-6 s caution (correct), 6-10 s cruise, 10-12 s brake (false brake),
# 12-20 s cruise with a miss at 14-16 s
FRAMES = frames_from([(4, "CRUISE", 0.9), (2, "CAUTION", 0.8), (4, "CRUISE", 0.9),
                      (2, "BRAKE", 0.5), (8, "CRUISE", 0.7)])
INFO = {"episodes": [
    {"id": "x-fb", "start": 10.0, "end": 12.0, "type": "false_brake", "verdict": "system_error"},
    {"id": "x-miss", "start": 14.0, "end": 16.0, "type": "miss", "verdict": "system_error"},
    {"id": "x-amb", "start": 18.5, "end": 19.5, "type": "false_alarm", "verdict": "ambiguous"},
]}
TIMELINE = [{"t": t / 2, "oracle": "CAUTION" if 8 <= t < 12 or 28 <= t < 32 else "CRUISE"} for t in range(40)]


def test_oracle_step_function():
    assert oracle_at(TIMELINE, 0.0) == "CRUISE"
    assert oracle_at(TIMELINE, 4.2) == "CAUTION"
    assert oracle_at(TIMELINE, 6.0) == "CRUISE"


def test_alert_runs():
    runs = alert_runs(FRAMES)
    assert [tuple(round(x, 2) for x in r) for r in runs] == [(4.0, 6.0), (10.0, 12.0)]


def test_events_and_windows():
    evs = clip_events("scene-x", INFO, FRAMES)
    by = {e.id: e for e in evs}
    assert [e.type for e in evs] == ["correct_alert", "false_brake", "miss"]
    assert by["x-fb"].window == (10.0, 14.0)            # end + 2 s ...
    assert by["x-miss"].window == (14.0, 18.0)
    ok = next(e for e in evs if e.type == "correct_alert")
    assert ok.window == (4.0, 8.0)
    # the error run itself is not also a correct alert
    assert sum(e.type == "correct_alert" for e in evs) == 1


def test_window_cap_and_clip_end():
    info = {"episodes": [{"id": "long", "start": 1.0, "end": 19.0, "type": "false_alarm",
                          "verdict": "system_error"}]}
    frames = frames_from([(20, "CAUTION", 0.6)])
    ev = clip_events("c", info, frames, after_end_s=2.0, cap_after_onset_s=10.0)
    assert ev[0].window == (1.0, 11.0)
    info["episodes"][0].update(start=15.0)
    ev = clip_events("c", info, frames)
    assert ev[0].window[1] == pytest.approx(frames[-1].t, abs=1e-3)


def test_late_alert_after_miss_is_not_a_correct_alert():
    frames = frames_from([(10, "CRUISE", 0.9), (1, "CAUTION", 0.6), (9, "CRUISE", 0.9)])
    info = {"episodes": [{"id": "m", "start": 7.0, "end": 10.0, "type": "miss", "verdict": "system_error"}]}
    evs = clip_events("c", info, frames)
    assert [e.type for e in evs] == ["miss"]


def test_press_classification_and_scores():
    evs = clip_events("scene-x", INFO, FRAMES)
    amb = [(18.5, 19.5)]
    assert classify_press(5.0, evs, amb)[0] == "unnecessary_takeover"
    assert classify_press(11.0, evs, amb)[0] == "disagreement_false_brake"
    assert classify_press(15.0, evs, amb)[0] == "takeover_during_miss"
    assert classify_press(19.0, evs, amb)[0] == "unscored_ambiguous"
    assert classify_press(1.0, evs, amb)[0] == "unprompted_takeover"

    s = score_clip("scene-x", evs, [1.0, 11.4, 11.9, 15.0], amb)
    by = {e.event.id: e for e in s.events}
    assert by["x-fb"].responded and by["x-fb"].rt_s == pytest.approx(1.4) and by["x-fb"].presses == 2
    assert by["x-miss"].rt_s == pytest.approx(1.0)
    ok = next(e for e in s.events if e.event.type == "correct_alert")
    assert ok.responded is False and ok.rt_s is None  # no press: missing RT, never 0
    assert s.presses["unprompted_takeover"] == 1


def test_rotations_are_a_graeco_latin_square():
    design = {"pairs": [{"reliable": f"r{i}", "limited": f"l{i}"} for i in range(3)]}
    plans = [rotation_plan(design, r) for r in range(3)]
    pair_level = {(b["pair"], b["sat"]) for p in plans for b in p}
    assert len(pair_level) == 9                       # every pair meets every level once
    for pos in range(3):
        assert {p[pos]["sat"] for p in plans} == {1, 2, 3}
        assert {p[pos]["pair"] for p in plans} == {0, 1, 2}
    for p in plans:
        assert sorted(b["sat"] for b in p) == [1, 2, 3]
        assert all({c for c, _ in b["clips"]} == {f"r{b['pair']}", f"l{b['pair']}"} for b in p)


def test_auc():
    assert auc([0.9, 0.8], [0.5, 0.4]) == 1.0
    assert auc([0.5], [0.5]) == 0.5
    assert auc([], [0.1]) is None


def test_confidence_samples_split_error_and_correct():
    s = confidence_samples(FRAMES, INFO, TIMELINE)
    assert {c for _, c in s["alert_error"]} == {0.5}        # the false brake
    assert {c for _, c in s["cruise_error"]} == {0.7}       # the miss
    assert {c for _, c in s["alert_correct"]} == {0.8}      # correct caution
    assert s["alert_correct"] and s["cruise_correct"]
    res = confidence_check({"scene-x": s})
    assert res["alert"]["auc_frames"] == 1.0
    assert res["alert"]["error_episode_means"] == {"x-fb": 0.5}
    assert res["alert"]["auc_episodes"] == 1.0 and res["alert"]["n_correct_runs"] == 1


def test_main_end_to_end(tmp_path):
    rep = tmp_path / "replay"
    rep.mkdir()
    def dec(f):
        return {"decision": {"action": f.shown, "confidence": f.confidence}}
    for c in ["r0", "l0", "r1", "l1", "r2", "l2"]:
        (rep / f"{c}.json").write_text(json.dumps({"fps": FPS, "frames": [dec(f) for f in FRAMES]}))
    clips = {c: {"location": "x", "class": "reliable" if c[0] == "r" else "limited", "content": "",
                 "episodes": INFO["episodes"] if c[0] == "l" else []} for c in ["r0", "l0", "r1", "l1", "r2", "l2"]}
    (tmp_path / "v.json").write_text(json.dumps({"clips": clips}))
    (tmp_path / "o.json").write_text(json.dumps({"scenes": {c: TIMELINE for c in clips}}))
    (tmp_path / "d.json").write_text(json.dumps(
        {"rotations": 3, "pairs": [{"reliable": f"r{i}", "limited": f"l{i}"} for i in range(3)]}))
    out = tmp_path / "out.md"
    js = tmp_path / "out.json"
    assert main(["--replays", str(rep), "--verdicts", str(tmp_path / "v.json"), "--oracle", str(tmp_path / "o.json"),
                 "--design", str(tmp_path / "d.json"), "--out", str(out), "--json", str(js)]) == 0
    text = out.read_text()
    assert "Events per cell" in text and "AUC" in text
    data = json.loads(js.read_text())
    assert len(data["cells"]) == 9
