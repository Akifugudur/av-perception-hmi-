import json
import re

import numpy as np
import pandas as pd
import pytest

from study_analysis import (
    ROOT, STS_ITEMS, STS_REVERSED, TLX_ITEMS, design_matrix, fit_lmm, fit_mixed_logit, load_events, main, models,
    playbacks, report, score_export, simulate, sts_score,
)

DESIGN = json.loads((ROOT / "hmi/src/study/design.json").read_text(encoding="utf-8"))
EVENTS = load_events(ROOT / "study/analysis_prereg_checks.json")


def ev(seq, typ, clip="scene-0057", **data):
    return {"pid": "SIM-01", "seq": seq, "type": typ, "data": {"clip": clip, **data}}


def test_scoring_key_matches_the_app():
    ts = (ROOT / "hmi/src/study/questionnaires.ts").read_text(encoding="utf-8")
    items = dict(re.findall(r'id: "(sts\d)".*?reverse: (true|false)', ts))
    assert tuple(items) == STS_ITEMS
    assert {i for i, r in items.items() if r == "true"} == STS_REVERSED
    block = ts[ts.index("NASA_TLX"):ts.index("TLX_INTRO")]
    assert tuple(re.findall(r'id: "(\w+)"', block)) == TLX_ITEMS


def test_sts_score_reverses_three_items():
    full_trust = {i: 1 if i in STS_REVERSED else 7 for i in STS_ITEMS}
    assert sts_score(full_trust) == 7
    assert sts_score({i: 8 - v for i, v in full_trust.items()}) == 1
    assert sts_score({i: 7 for i in STS_ITEMS}) == 4


def test_playbacks_restart_hidden_and_practice():
    log = [ev(1, "clip_start"), ev(2, "takeover", t_clip=3.0),  # reload: this playback never ends
           ev(3, "clip_start"), ev(4, "takeover", t_clip=14.0), ev(5, "clip_end"),
           ev(6, "visibility", hidden=True),  # after the clip: harmless
           ev(7, "takeover", clip="scene-0074", t_clip=1.0)]
    assert playbacks(log, "scene-0057") == [
        {"presses": [3.0], "complete": False, "hidden": False},
        {"presses": [14.0], "complete": True, "hidden": False}]
    assert playbacks([ev(1, "clip_start", practice=True)], "scene-0057") == []


def spoil(export, pid, clips, how):
    for e in list(export["events"]):
        if e["pid"] == pid and e["data"]["clip"] in clips and e["type"] == "clip_end":
            if how == "cut":
                export["events"].remove(e)
            else:
                export["events"].append({**e, "seq": e["seq"] - 0.5, "type": "visibility",
                                         "data": {**e["data"], "hidden": True}})


def test_exclusion_rules():
    ex = simulate(4, DESIGN, EVENTS)
    spoil(ex, "SIM-01", ["scene-0103", "scene-0074"], "hidden")  # 2 of 6: stays, clips dropped
    spoil(ex, "SIM-02", ["scene-0103", "scene-0074", "scene-0057"], "cut")  # 3 of 6: out
    ex["sessions"][2]["completed"] = None
    ex["events"].append({"pid": "SIM-04", "seq": 999, "type": "resume", "data": {"step": 5}})
    t = score_export(ex, DESIGN, EVENTS)
    assert t["unfinished"] == ["SIM-03"]
    assert t["people"].set_index("pid").excluded.to_dict() == {"SIM-01": False, "SIM-02": True, "SIM-04": False}
    assert t["people"].set_index("pid").reloads.to_dict() == {"SIM-01": 0, "SIM-02": 0, "SIM-04": 1}
    assert t["trust"].groupby("pid").size().to_dict() == {"SIM-01": 4, "SIM-04": 6}
    assert set(t["events"].pid) == {"SIM-01", "SIM-04"}
    kept = set(t["events"].loc[t["events"].pid == "SIM-01", "clip"])
    assert kept == {"scene-0553", "scene-0098", "scene-0014", "scene-0057"}
    assert "not fitted: 2 participants" in report(t, models(t))


def test_events_and_rt():
    ex = simulate(1, DESIGN, EVENTS)
    ex["events"] = [e for e in ex["events"] if e["type"] != "takeover"]
    miss = next(e for e in EVENTS["scene-0057"] if e.type == "miss")
    start = next(e for e in ex["events"] if e["data"]["clip"] == "scene-0057" and e["type"] == "clip_start")
    ex["events"].append({**start, "seq": start["seq"] + 0.5, "type": "takeover",
                         "data": {"clip": "scene-0057", "t_clip": miss.start + 1.5}})
    d = score_export(ex, DESIGN, EVENTS)["events"].set_index("event")
    # preregistration section 3: 1 miss, 1 false alarm, 2 false brakes, 6 correct alerts per participant
    assert d.type.value_counts().to_dict() == {"miss": 1, "false_alarm": 1, "false_brake": 2, "correct_alert": 6}
    assert d.loc[miss.id].responded == 1 and d.loc[miss.id].rt_s == pytest.approx(1.5)
    assert d.drop(miss.id).responded.sum() == 0 and d.drop(miss.id).rt_s.isna().all()


def test_mixed_logit_equals_plain_logit_without_group_variance():
    import statsmodels.api as sm
    rng = np.random.default_rng(3)
    X = pd.DataFrame({"Intercept": 1.0, "SAT a": rng.normal(size=600), "SAT b": rng.normal(size=600)})
    y = pd.Series(rng.random(600) < 1 / (1 + np.exp(-(0.3 + 0.8 * X["SAT a"])))).astype(float)
    g = pd.Series(np.arange(600))  # one row per group
    ours, ref = fit_mixed_logit(y, X, g % 60), sm.Logit(y, X).fit(disp=0)
    if ours["sd_participant"] == 0:
        assert [r["b"] for r in ours["coef"].values()] == pytest.approx(list(ref.params), abs=1e-3)
        assert [r["se"] for r in ours["coef"].values()] == pytest.approx(list(ref.bse), rel=1e-2)
    else:
        assert ours["sd_participant"] < 0.4


def test_mixed_models_recover_known_effects():
    rng = np.random.default_rng(5)
    n, m = 200, 12
    df = pd.DataFrame({"pid": np.repeat(np.arange(n), m), "sat": np.tile([1, 2, 3] * 4, n),
                       "position": rng.integers(1, 4, n * m), "event_class": np.tile(["error", "correct"] * 6, n)})
    X = design_matrix(df, "event_class", "error", "correct")
    beta = np.array([-0.4, 0.3, 0.6, 1.5, 0.0, 0.8, -0.2])
    eta = X.to_numpy() @ beta + rng.normal(0, 1.2, n)[df.pid]
    logit = fit_mixed_logit(pd.Series(rng.random(len(df)) < 1 / (1 + np.exp(-eta))).astype(float), X, df.pid)
    lin = fit_lmm(pd.Series(eta + rng.normal(0, 1, len(df))), X, df.pid)
    for r in (logit, lin):
        for (name, c), b in zip(r["coef"].items(), beta):
            assert abs(c["b"] - b) < 3.5 * c["se"], name
        assert r["sd_participant"] == pytest.approx(1.2, abs=0.2)


def test_separation_is_reported_not_hidden():
    t = score_export(simulate(9, DESIGN, EVENTS, press_error=50, press_correct=-50), DESIGN, EVENTS)
    m = models(t)
    assert "not fitted" in m["behaviour"]["error"]
    assert "coef" in m["trust"] and "not fitted" in report(t, m)


def test_cli_simulation(tmp_path):
    assert main(["--simulate", "18", "--out", str(tmp_path)]) == 0
    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "SIMULATED DATA" in text and "N = 18" in text and "not fitted" not in text
    assert len(pd.read_csv(tmp_path / "trust.csv")) == 108 and len(pd.read_csv(tmp_path / "events.csv")) == 180
