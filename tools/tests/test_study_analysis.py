import json
import re

import numpy as np
import pandas as pd
import pytest

from study_analysis import (
    ROOT, STS_ITEMS, STS_REVERSED, TLX_ITEMS, design_matrix, fit_lmm, fit_mixed_logit, holm, load_events, main,
    models, playbacks, report, rm_anova, score_export, simulate, sts_score,
    trust_separation,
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


def test_item_wording_is_table_1_of_the_paper():
    ts = (ROOT / "hmi/src/study/questionnaires.ts").read_text(encoding="utf-8")
    assert re.findall(r'id: "sts\d", text: "(.*?)"', ts) == [
        "I trust the automation in this situation.",
        "I would have performed better than the automated vehicle in this situation.",
        "In this situation, the automated vehicle performs well enough for me to engage in other activities "
        "(such as reading).",
        "The situation was risky.",
        "The automated vehicle made an unsafe judgement in this situation.",
        "The automated vehicle reacted appropriately to the environment."]


def replay(ex, pid, clip, complete):
    """Put an earlier playback with one press at 14 s before the recorded one."""
    first = min(e["seq"] for e in ex["events"] if e["pid"] == pid and e["data"]["clip"] == clip)
    for k, typ in enumerate(["clip_start", "takeover"] + ["clip_end"] * complete):
        ex["events"].append({"pid": pid, "seq": first - 0.9 + k / 10, "type": typ, "data": {"clip": clip, "t_clip": 14.0}})


@pytest.mark.parametrize("complete", [True, False])
def test_replayed_clip_keeps_trust_but_not_behaviour(complete):
    ex = simulate(7, DESIGN, EVENTS)
    replay(ex, "SIM-01", "scene-0057", complete)
    t = score_export(ex, DESIGN, EVENTS)
    clip = t["clips"][(t["clips"].pid == "SIM-01") & (t["clips"]["clip"] == "scene-0057")].iloc[0]
    assert clip.replayed and clip.excluded == ""
    assert len(t["trust"]) == 42 and t["trust"].replayed.sum() == 1
    for name in ("events", "presses"):
        assert "scene-0057" not in set(t[name][t[name].pid == "SIM-01"]["clip"])
    m = models(t)
    assert m["trust"]["n_obs"] == 42 and m["trust_no_replay"]["n_obs"] == 41
    assert "Sensitivity: without clips" in report(t, m)


def test_first_complete_playback_decides_the_exclusion():
    ex = simulate(1, DESIGN, EVENTS)
    spoil(ex, "SIM-01", ["scene-0057"], "hidden")  # the later playback has the hidden tab
    replay(ex, "SIM-01", "scene-0057", True)
    c = score_export(ex, DESIGN, EVENTS)["clips"].set_index("clip")
    assert c.loc["scene-0057"].excluded == ""


def test_kenward_roger_is_the_exact_f_test_in_balanced_data():
    """Balanced within-participant factors: KR must equal least squares with participant dummies."""
    import statsmodels.api as sm
    t = score_export(simulate(18, DESIGN, EVENTS, seed=5, tlx_participant_sd=20), DESIGN, EVENTS)["tlx"]
    X = design_matrix(t)
    m = fit_lmm(t.tlx, X, t.pid)
    assert m["sd_participant"] > 1
    D = np.column_stack([X.drop(columns="Intercept"), pd.get_dummies(t.pid).to_numpy(float)])
    f = sm.OLS(t.tlx.to_numpy(float), D).fit().f_test(np.eye(D.shape[1])[:2])
    kr = m["tests"]["SAT"]
    assert kr["ddf"] == pytest.approx(33, abs=0.01)
    assert (kr["F"], kr["p"]) == pytest.approx((float(f.fvalue), float(f.pvalue)), rel=1e-3)


def test_holm():
    assert holm([0.04, 0.01, 0.03]) == pytest.approx([0.06, 0.03, 0.06])


def trust_with(l2, l3, seed=5):
    """Simulated trust scores with extra separation (reliable - limited) at L2 and L3."""
    t = score_export(simulate(18, DESIGN, EVENTS, seed=seed), DESIGN, EVENTS)
    side = np.where(t["trust"].reliability == "reliable", 0.5, -0.5)
    t["trust"]["trust"] += side * t["trust"].sat.map({1: 0.0, 2: l2, 3: l3})
    return t


def test_h2_is_the_difference_of_the_separations():
    """Balanced data: the contrast is the mean separation at L3 minus L1."""
    t = trust_with(0.5, 1.0)
    sep, m = trust_separation(t["trust"]), models(t)
    assert sep.shape == (18, 3)
    assert m["trust"]["coef"]["L3-L1 x reliable-limited"]["b"] == pytest.approx((sep[3] - sep[1]).mean(), abs=1e-3)
    assert "H2 is supported" in report(t, m)


def test_h2_needs_l3_and_the_right_direction():
    t = trust_with(3.0, 0.0)  # only L2 differs: joint interaction test significant, H2 not
    m = models(t)
    assert m["trust"]["tests"]["SAT x reliable-limited"]["p"] < 0.001
    assert "H2 is not supported." in report(t, m)
    t = trust_with(0.0, -3.0)
    assert "the difference goes the other way" in report(t, models(t))


def test_pairs_only_after_a_significant_joint_test():
    t = score_export(simulate(18, DESIGN, EVENTS, trust_sat=1.0), DESIGN, EVENTS)
    m = models(t)
    c, p = m["trust"]["coef"], m["trust"]["pairs"]
    assert p["L3-L2"]["b"] == pytest.approx(c["SAT L3-L1"]["b"] - c["SAT L2-L1"]["b"])
    assert "not tested" not in report(t, m)
    t = score_export(simulate(18, DESIGN, EVENTS), DESIGN, EVENTS)
    m = models(t)
    assert (m["trust"]["tests"]["SAT"]["p"] >= 0.05) == ("| not tested |" in report(t, m))


def test_rm_anova():
    from statsmodels.stats.anova import AnovaRM
    t = score_export(simulate(18, DESIGN, EVENTS, seed=5), DESIGN, EVENTS)["tlx"]
    a = rm_anova(t, "tlx")
    assert a["F"] == pytest.approx(AnovaRM(t, "tlx", "pid", ["sat"]).fit().anova_table["F Value"].iloc[0])
    assert 0.5 <= a["eps"] <= 1 and a["ddf"] == pytest.approx(17 * a["df"])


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
