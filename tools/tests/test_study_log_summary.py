import json

import pytest

from study_log_summary import main, summarize


def ev(t, type_, **kw):
    return {"t": t, "wall": "2026-12-04T10:00:00Z", "type": type_, **kw}


def session(*events):
    return [ev(0, "session_start", pid="P01", session="s1", query="?pid=P01"),
            ev(0, "condition", sat=3, confidence=True, hold=True, source="replay/scene-0553.json",
               locked=True), *events]


def test_escalations_responses_and_reaction_times():
    log = session(
        ev(100, "decision", action="CRUISE"),
        ev(1000, "decision", action="CAUTION"),   # escalation 1
        ev(1800, "takeover", action="CAUTION"),   # RT 0.8 s
        ev(2000, "decision", action="BRAKE"),     # escalation 2, no response
        ev(6000, "decision", action="CRUISE"),
        ev(7000, "takeover", action="CRUISE"),    # unprompted, while showing CRUISE
        ev(9000, "decision", action="BRAKE"),     # escalation 3
        ev(10200, "takeover", action="BRAKE"),    # RT 1.2 s
        ev(10500, "takeover", action="BRAKE"),    # same escalation: counted once, not unprompted
    )
    r = summarize(log, window_s=3.0)
    assert r["pid"] == "P01" and r["sat"] == 3 and r["hold"] is True
    assert r["escalations"] == 3
    assert r["responded"] == 2
    assert r["response_rate"] == pytest.approx(2 / 3, abs=1e-3)
    assert r["median_rt_s"] == pytest.approx(1.0)
    assert r["takeovers"] == 4
    assert r["unprompted_takeovers"] == 1
    assert r["takeovers_shown_cruise"] == 1
    assert r["duration_s"] == pytest.approx(10.5)


def test_takeover_is_credited_to_latest_escalation():
    # CAUTION then BRAKE 0.5 s later: a response at 1.7 s answers the BRAKE.
    r = summarize(session(ev(1000, "decision", action="CAUTION"),
                          ev(1500, "decision", action="BRAKE"),
                          ev(1700, "takeover", action="BRAKE")))
    assert r["escalations"] == 2 and r["responded"] == 1
    assert r["median_rt_s"] == pytest.approx(0.2)


def test_no_escalation_and_hidden_time():
    r = summarize(session(ev(100, "decision", action="CRUISE"),
                          ev(2000, "visibility", hidden=True),
                          ev(5000, "visibility", hidden=False),
                          ev(6000, "condition", sat=1, confidence=False, hold=True, source="live",
                             locked=False)))
    assert r["escalations"] == 0 and r["response_rate"] is None and r["median_rt_s"] is None
    assert r["hidden_s"] == pytest.approx(3.0)
    assert r["condition_changes"] == 1


def test_cli_writes_one_row_per_file(tmp_path, capsys):
    for pid in ("P01", "P02"):
        log = session(ev(1000, "decision", action="BRAKE"), ev(1500, "takeover", action="BRAKE"))
        log[0]["pid"] = pid
        (tmp_path / f"{pid}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    out = tmp_path / "study.csv"
    assert main([str(tmp_path), "--out", str(out)]) == 0
    lines = out.read_text().splitlines()
    assert lines[0].startswith("pid,session,sat") and len(lines) == 3
    assert lines[1].startswith("P01,") and ",0.5," in lines[1]
