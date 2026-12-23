"""Preregistered analysis of the study export (study/preregistration.md, sections 5-7).

  curl -H "Authorization: Bearer $STUDY_EXPORT_TOKEN" http://<host>:8090/api/export > data/study/export.json
  python tools/study_analysis.py data/study/export.json --out data/study/results
  python tools/study_analysis.py --simulate 18 --out data/study/simulated   # made-up data, to test the script

Writes report.md and the scored tables (trust.csv, events.csv, presses.csv, tlx.csv,
clips.csv). Keep participant data in data/, which git ignores.

Fixed by the preregistration: unfinished sessions are not analysed; a clip is excluded
when the tab was hidden during playback or playback did not reach the end; a participant
is excluded when more than 2 of 6 clips are excluded; the response windows (read from
study/analysis_prereg_checks.json, not recomputed); RT only for a press in the window;
the three model formulas; error types descriptive only.

Not fixed there, chosen here before any data:

* SAT is a factor (L2-L1, L3-L1), not a linear trend. Factors are centred, so every
  coefficient is an average over the other factor, not a simple effect.
* position = block position (1-3), linear and centred.
* Linear models: REML (statsmodels MixedLM). Logistic model: maximum likelihood with
  Gauss-Hermite quadrature (statsmodels has no frequentist mixed logit). Wald tests and
  95% CIs. Simulated with N = 18 and no SAT effect (600 runs), the SAT tests are positive
  in 4-5% of the runs for trust and behaviour, but in about 8% for NASA-TLX: read a TLX
  p value just below .05 with care.
* A page reload during a clip plays it again from the start, and the app has not sent
  the interrupted playback yet. The last complete playback is scored; the report
  counts the reloads.
* NASA-TLX is kept for a block with an excluded clip. "performance" is not flipped: its
  scale already runs from Perfect (0) to Failure (100).
"""
from __future__ import annotations

import argparse
import json
import math
import random
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import optimize, stats

from study_events import EVENT_TYPES, Event, rotation_plan, score_clip

ROOT = Path(__file__).resolve().parents[1]
STS_ITEMS = ("sts1", "sts2", "sts3", "sts4", "sts5", "sts6")
STS_REVERSED = {"sts2", "sts4", "sts5"}  # as in hmi/src/study/questionnaires.ts (tested)
TLX_ITEMS = ("mental", "physical", "temporal", "performance", "effort", "frustration")
MAX_EXCLUDED_CLIPS = 2
MIN_PARTICIPANTS = 6  # below this the models are not fitted


# --- scoring -----------------------------------------------------------------------

def sts_score(answers: dict[str, float]) -> float:
    """Mean of the six items, reverse-scored items as 8 - x. All six must be there."""
    return sum(8 - answers[i] if i in STS_REVERSED else answers[i] for i in STS_ITEMS) / len(STS_ITEMS)


def tlx_score(answers: dict[str, float]) -> float:
    return sum(answers[i] for i in TLX_ITEMS) / len(TLX_ITEMS)


def playbacks(events: list[dict], clip: str) -> list[dict]:
    """Every playback of a clip: {presses (clip seconds), complete, hidden}."""
    out: list[dict] = []
    for e in sorted(events, key=lambda e: e["seq"]):
        d = e["data"]
        if d.get("clip") != clip or d.get("practice"):
            continue
        if e["type"] == "clip_start":
            out.append({"presses": [], "complete": False, "hidden": False})
        elif out and e["type"] == "takeover" and d.get("t_clip") is not None:
            out[-1]["presses"].append(d["t_clip"])
        elif out and e["type"] == "visibility" and d.get("hidden") and not out[-1]["complete"]:
            out[-1]["hidden"] = True
        elif out and e["type"] == "clip_end":
            out[-1]["complete"] = True
    return out


def load_events(path: Path) -> dict[str, list[Event]]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))["events"]
    return {c: [Event(**{**e, "window": tuple(e["window"])}) for e in evs] for c, evs in d.items()}


def score_export(export: dict, design: dict, clip_events: dict[str, list[Event]]) -> dict:
    """Export -> scored tables and the exclusion log."""
    qs: dict[tuple, dict] = {(q["pid"], q["kind"], q["block"], q["clip"]): q["answers"] for q in export["questionnaires"]}
    evs: dict[str, list[dict]] = {}
    for e in export["events"]:
        evs.setdefault(e["pid"], []).append(e)
    trust, events, presses, tlx, clips, people = [], [], [], [], [], []
    unfinished = [s["pid"] for s in export["sessions"] if not s["completed"]]
    for s in export["sessions"]:
        if not s["completed"]:
            continue
        pid, rows = s["pid"], []
        for blk in rotation_plan(design, s["rotation"]):
            for clip, cls in blk["clips"]:
                plays = playbacks(evs.get(pid, []), clip)
                done = [p for p in plays if p["complete"]]
                why = "playback not complete" if not done else "tab hidden" if done[-1]["hidden"] else ""
                rows.append({"pid": pid, "clip": clip, "reliability": cls, "sat": blk["sat"],
                             "position": blk["position"], "excluded": why,
                             "_presses": done[-1]["presses"] if done else [], "_block": blk["position"]})
        n_out = sum(bool(r["excluded"]) for r in rows)
        out = n_out > MAX_EXCLUDED_CLIPS
        people.append({"pid": pid, "rotation": s["rotation"], "excluded_clips": n_out, "excluded": out,
                       "reloads": sum(e["type"] == "resume" for e in evs.get(pid, [])),
                       **(s["demographics"] or {})})
        clips += [{k: v for k, v in r.items() if k[0] != "_"} for r in rows]
        if out:
            continue
        for r in rows:
            if r["excluded"]:
                continue
            base = {k: r[k] for k in ("pid", "clip", "reliability", "sat", "position")}
            answers = qs.get((pid, "sts_ad", r["_block"], r["clip"]))
            if answers and all(i in answers for i in STS_ITEMS):
                trust.append({**base, "trust": sts_score(answers)})
            sc = score_clip(r["clip"], clip_events[r["clip"]], r["_presses"])
            presses.append({**base, **sc.presses})
            events += [{**base, "event": x.event.id, "type": x.event.type,
                        "event_class": "correct" if x.event.type == "correct_alert" else "error",
                        "responded": int(x.responded), "rt_s": x.rt_s} for x in sc.events]
        for blk in rotation_plan(design, s["rotation"]):
            answers = qs.get((pid, "nasa_tlx", blk["position"], ""))
            if answers and all(i in answers for i in TLX_ITEMS):
                tlx.append({"pid": pid, "sat": blk["sat"], "position": blk["position"],
                            **{i: answers[i] for i in TLX_ITEMS}, "tlx": tlx_score(answers)})
    return {"trust": pd.DataFrame(trust), "events": pd.DataFrame(events), "presses": pd.DataFrame(presses),
            "tlx": pd.DataFrame(tlx), "clips": pd.DataFrame(clips), "people": pd.DataFrame(people),
            "unfinished": unfinished}


# --- models --------------------------------------------------------------------------

def design_matrix(df: pd.DataFrame, factor: str | None = None, high: str = "", low: str = "") -> pd.DataFrame:
    """Centred predictors for ``sat [* factor] + position``; factor effect = high - low."""
    X = pd.DataFrame({"Intercept": 1.0, "SAT L2-L1": (df.sat == 2) - 1 / 3, "SAT L3-L1": (df.sat == 3) - 1 / 3},
                     index=df.index)
    if factor:
        f = np.where(df[factor] == high, 0.5, -0.5)
        name = f"{high}-{low}"
        X[name] = f
        X[f"L2-L1 x {name}"] = X["SAT L2-L1"] * f
        X[f"L3-L1 x {name}"] = X["SAT L3-L1"] * f
    X["position"] = df.position - 2.0
    return X.astype(float)


def _wald(b: np.ndarray, cov: np.ndarray, idx: list[int]) -> dict:
    chi2 = float(b[idx] @ np.linalg.solve(cov[np.ix_(idx, idx)], b[idx]))
    return {"chi2": chi2, "df": len(idx), "p": float(stats.chi2.sf(chi2, len(idx)))}


def _result(names: list[str], b, cov, sd_group: float, sd_resid: float | None, n: int, notes: list[str]) -> dict:
    b, cov = np.asarray(b, float), np.asarray(cov, float)
    se = np.sqrt(np.diag(cov))
    z = stats.norm.ppf(0.975)
    sat = [i for i, c in enumerate(names) if c.startswith("SAT")]
    inter = [i for i, c in enumerate(names) if " x " in c]
    tests = {"SAT": _wald(b, cov, sat)}
    if inter:
        tests["SAT x " + names[inter[0]].split(" x ")[1]] = _wald(b, cov, inter)
    return {"coef": {c: {"b": b[i], "se": se[i], "lo": b[i] - z * se[i], "hi": b[i] + z * se[i],
                         "p": float(2 * stats.norm.sf(abs(b[i] / se[i])))} for i, c in enumerate(names)},
            "tests": tests, "sd_participant": sd_group, "sd_residual": sd_resid, "n_obs": n, "notes": notes}


def fit_lmm(y: pd.Series, X: pd.DataFrame, groups: pd.Series) -> dict:
    """Linear model with a random participant intercept, REML."""
    from statsmodels.regression.mixed_linear_model import MixedLM
    notes = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        m = MixedLM(y.to_numpy(float), X.to_numpy(), groups=groups.to_numpy()).fit(reml=True)
    if not m.converged:
        notes.append("did not converge")
    var_u = float(np.asarray(m.cov_re)[0, 0])
    if var_u < 1e-6 or any("boundary" in str(w.message) for w in caught):
        notes.append("participant variance estimated at (almost) zero")
    k = X.shape[1]
    return _result(list(X.columns), np.asarray(m.fe_params), np.asarray(m.cov_params())[:k, :k],
                   math.sqrt(max(var_u, 0)), math.sqrt(m.scale), len(y), notes)


def _hessian(f, x: np.ndarray, h: float = 1e-4) -> np.ndarray:
    k, H = len(x), np.zeros((len(x), len(x)))
    E = np.eye(k) * h
    for i in range(k):
        for j in range(i, k):
            H[i, j] = H[j, i] = (f(x + E[i] + E[j]) - f(x + E[i] - E[j])
                                 - f(x - E[i] + E[j]) + f(x - E[i] - E[j])) / (4 * h * h)
    return H


def fit_mixed_logit(y: pd.Series, X: pd.DataFrame, groups: pd.Series, nodes: int = 40) -> dict:
    """Logistic model with a random participant intercept: ML, Gauss-Hermite quadrature."""
    Y, M = y.to_numpy(float), X.to_numpy()
    g = pd.factorize(groups)[0]
    gh_x, gh_w = np.polynomial.hermite.hermgauss(nodes)
    u, logw = math.sqrt(2) * gh_x, np.log(gh_w) - 0.5 * math.log(math.pi)
    onehot = np.zeros((g.max() + 1, len(Y)))
    onehot[g, np.arange(len(Y))] = 1.0

    def nll(par: np.ndarray, sd: float | None = None) -> float:
        s = math.exp(par[-1]) if sd is None else sd
        eta = (M @ (par[:-1] if sd is None else par))[:, None] + s * u[None, :]
        ll = onehot @ (Y[:, None] * eta - np.logaddexp(0, eta)) + logw
        top = ll.max(axis=1, keepdims=True)
        return -float((top[:, 0] + np.log(np.exp(ll - top).sum(axis=1))).sum())

    k = M.shape[1]
    bounds = [(-15, 15)] * k  # a coefficient at the bound = separation
    plain = optimize.minimize(nll, np.zeros(k), args=(0.0,), method="L-BFGS-B", bounds=bounds)
    full = min((optimize.minimize(nll, np.append(plain.x, s0), method="L-BFGS-B", bounds=bounds + [(-6, 2.5)])
                for s0 in (-1.0, 0.3)), key=lambda r: r.fun)
    notes = []
    if plain.fun - full.fun < 1e-4:  # no participant variance: ordinary logistic regression
        notes.append("participant variance estimated at zero")
        b, sd, H = plain.x, 0.0, _hessian(lambda p: nll(p, 0.0), plain.x)
    else:
        b, sd, H = full.x[:-1], math.exp(full.x[-1]), _hessian(nll, full.x)
    if np.any(np.abs(b) > 14):
        raise ValueError("separation: a cell has only presses or no presses; use the descriptive rates")
    cov = np.linalg.inv(H)[:k, :k]
    if np.any(np.diag(cov) <= 0) or np.any(np.sqrt(np.diag(cov)) > 10):
        raise ValueError("the estimates are not identified (cells with only presses or no presses)")
    return _result(list(X.columns), b, cov, sd, None, len(Y), notes)


def models(t: dict) -> dict:
    out = {}
    jobs = {
        "trust": (t["trust"], "trust", ("reliability", "reliable", "limited"), fit_lmm),
        "behaviour": (t["events"], "responded", ("event_class", "error", "correct"), fit_mixed_logit),
        "tlx": (t["tlx"], "tlx", (), fit_lmm),
    }
    for name, (df, y, factor, fit) in jobs.items():
        n = df.pid.nunique() if len(df) else 0
        if n < MIN_PARTICIPANTS:
            out[name] = {"error": f"not fitted: {n} participants (needs {MIN_PARTICIPANTS})"}
            continue
        try:
            out[name] = fit(df[y], design_matrix(df, *factor), df.pid)
        except (ValueError, np.linalg.LinAlgError) as e:
            out[name] = {"error": f"not fitted: {e}"}
    return out


# --- report --------------------------------------------------------------------------

def table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + \
        ["| " + " | ".join(str(c) for c in r) + " |" for r in rows] + [""]


def mean_sd(x: pd.Series) -> str:
    return "–" if not len(x) else f"{x.mean():.2f} ({x.std(ddof=1):.2f})" if len(x) > 1 else f"{x.mean():.2f}"


def p_text(p: float) -> str:
    return "< .001" if p < 0.001 else f"{p:.3f}"


def model_md(m: dict, logistic: bool = False) -> list[str]:
    if "error" in m:
        return [f"*{m['error']}*", ""]
    sd = None if logistic else math.hypot(m["sd_participant"], m["sd_residual"])
    rows = []
    for c, r in m["coef"].items():
        if logistic:
            size = "" if c == "Intercept" else "{:.2f} [{:.2f}, {:.2f}]".format(*(math.exp(r[k]) for k in ("b", "lo", "hi")))
        else:
            size = "" if c == "Intercept" else "{:.2f} [{:.2f}, {:.2f}]".format(*(r[k] / sd for k in ("b", "lo", "hi")))
        rows.append([c, f"{r['b']:.2f}", f"[{r['lo']:.2f}, {r['hi']:.2f}]", p_text(r["p"]), size])
    L = table(["Term", "b", "95% CI", "p", "odds ratio" if logistic else "d (b / total SD)"], rows)
    L += [f"- Joint test {k}: χ²({t['df']}) = {t['chi2']:.2f}, p = {p_text(t['p'])}" for k, t in m["tests"].items()]
    L.append(f"- {m['n_obs']} observations, participant SD {m['sd_participant']:.2f}"
             + ("" if logistic else f", residual SD {m['sd_residual']:.2f}"))
    return L + [f"- Note: {n}" for n in m["notes"]] + [""]


def report(t: dict, m: dict, simulated: bool = False) -> str:
    people, clips, ev = t["people"], t["clips"], t["events"]
    kept = people[~people.excluded] if len(people) else people
    L = ["# Study results", ""]
    if simulated:
        L += ["> **SIMULATED DATA. Made-up participants to test the script, not results.**", ""]
    L += ["## Participants and exclusions", "",
          f"- Finished sessions: {len(people)}; unfinished, not analysed: {len(t['unfinished'])}",
          f"- Participants excluded (more than {MAX_EXCLUDED_CLIPS} clips lost): {len(people) - len(kept)}",
          f"- **Analysed: N = {len(kept)}**"]
    if not len(kept):
        return "\n".join(L) + "\n"
    L.append("- Per rotation: " + ", ".join(f"{r + 1}: {n}" for r, n in kept.rotation.value_counts().sort_index().items()))
    own = clips[clips.pid.isin(kept.pid)]
    for why, n in own[own.excluded != ""].excluded.value_counts().items():
        L.append(f"- Clips excluded, {why}: {n}")
    L.append(f"- Page reloads: {kept.reloads.sum()} by {(kept.reloads > 0).sum()} participants")
    if "age" in kept:
        L.append(f"- Age {mean_sd(kept.age)}; " + "; ".join(
            f"{c.replace('_', ' ')}: " + ", ".join(f"{k} {n}" for k, n in kept[c].value_counts().items())
            for c in ("gender", "km_per_year", "adas_experience", "automated_driving_experience") if c in kept))
    sats = (1, 2, 3)
    L += ["", "## Trust (STS-AD, 1-7, higher = more trust)", "", "Mean (SD) per cell.", ""]
    tr = t["trust"]
    L += table(["Clip", "L1", "L2", "L3"], [[rel] + [mean_sd(tr[(tr.reliability == rel) & (tr.sat == s)].trust) for s in sats]
                                             for rel in ("reliable", "limited")])
    L += ["`trust ~ sat * reliability + position + (1 | participant)`", ""] + model_md(m["trust"])
    L += ["## Takeover behaviour", "", "Share of events with a Space press, and median RT over the participants' medians.", ""]
    rows = []
    for typ in EVENT_TYPES:
        for s in sats:
            x = ev[(ev.type == typ) & (ev.sat == s)]
            rt = x.dropna(subset="rt_s").groupby("pid").rt_s.median()
            rows.append([typ, f"L{s}", f"{x.responded.sum()}/{len(x)}", f"{x.responded.mean():.0%}" if len(x) else "–",
                         f"{rt.median():.2f} s (n = {len(rt)})" if len(rt) else "–"])
    L += table(["Event type", "SAT", "Pressed", "Rate", "Median RT"], rows)
    L += ["By error type: descriptive only. miss = safety-critical; false alarm / false brake = "
          "disagreement with the system; correct alert = unnecessary takeover.", ""]
    pr = t["presses"]
    L += ["Unprompted takeovers per clip: "
          + ", ".join(f"L{s} {pr[pr.sat == s].unprompted_takeover.mean():.2f}" for s in sats), ""]
    L += ["`responded ~ sat * event_class + position + (1 | participant)` (logit)", ""] + model_md(m["behaviour"], True)
    tl = t["tlx"]
    L += ["## Workload (NASA-TLX raw, 0-100)", ""]
    L += table(["Scale", "L1", "L2", "L3"], [[c] + [mean_sd(tl[tl.sat == s][c]) for s in sats] for c in ("tlx",) + TLX_ITEMS])
    L += ["`tlx ~ sat + position + (1 | participant)`", ""] + model_md(m["tlx"])
    return "\n".join(L)


# --- simulated export -------------------------------------------------------------------

def simulate(n: int, design: dict, clip_events: dict[str, list[Event]], seed: int = 1, *, trust_reliability: float = 1.0,
             trust_sat: float = 0.0, press_error: float = 1.5, press_correct: float = -1.5) -> dict:
    """A made-up export in the backend's format. Effects are inputs, not expectations."""
    rng = random.Random(seed)
    ex: dict = {"exported": "simulated", "sessions": [], "questionnaires": [], "events": []}
    clamp = lambda v, lo, hi: max(lo, min(hi, round(v)))  # noqa: E731
    for k in range(n):
        pid, u, v, seq = f"SIM-{k + 1:02d}", rng.gauss(0, 0.6), rng.gauss(0, 0.8), 0
        ex["sessions"].append({"n": k + 1, "pid": pid, "rotation": k % 3, "completed": "simulated", "demographics": {
            "age": rng.randint(20, 60), "gender": rng.choice(["female", "male"]), "licence_years": 5}})
        for blk in rotation_plan(design, k % 3):
            for clip, cls in blk["clips"]:
                mu = 4 + u + trust_reliability * (0.5 if cls == "reliable" else -0.5) + trust_sat * (blk["sat"] - 2)
                a = {i: clamp(rng.gauss(mu, 0.9), 1, 7) for i in STS_ITEMS}
                ex["questionnaires"].append({"pid": pid, "kind": "sts_ad", "block": blk["position"], "clip": clip,
                                             "answers": {i: 8 - x if i in STS_REVERSED else x for i, x in a.items()}})
                log = [("clip_start", 0.0)]
                for e in clip_events[clip]:
                    logit = v + (press_correct if e.type == "correct_alert" else press_error)
                    if rng.random() < 1 / (1 + math.exp(-logit)):
                        log.append(("takeover", round(rng.uniform(*e.window), 3)))
                for typ, t in log + [("clip_end", 19.2)]:
                    seq += 1
                    ex["events"].append({"pid": pid, "seq": seq, "type": typ, "data": {"clip": clip, "t_clip": t}})
            ex["questionnaires"].append({"pid": pid, "kind": "nasa_tlx", "block": blk["position"], "clip": "",
                                         "answers": {i: clamp(rng.gauss(35, 15) / 5, 0, 20) * 5 for i in TLX_ITEMS}})
    return ex


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("export", nargs="?", help="JSON from /api/export")
    ap.add_argument("--simulate", type=int, metavar="N", help="analyse N made-up participants instead")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--design", default=ROOT / "hmi/src/study/design.json")
    ap.add_argument("--events", default=ROOT / "study/analysis_prereg_checks.json")
    ap.add_argument("--out", required=True, help="output folder (use data/..., it holds participant data)")
    a = ap.parse_args(argv)
    if (a.export is None) == (a.simulate is None):
        ap.error("give an export file or --simulate N")
    design = json.loads(Path(a.design).read_text(encoding="utf-8"))
    clip_events = load_events(a.events)
    export = simulate(a.simulate, design, clip_events, a.seed) if a.simulate is not None else \
        json.loads(Path(a.export).read_text(encoding="utf-8"))
    t = score_export(export, design, clip_events)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("trust", "events", "presses", "tlx", "clips"):
        t[name].to_csv(out / f"{name}.csv", index=False)
    (out / "report.md").write_text(report(t, models(t), a.simulate is not None), encoding="utf-8")
    print(out / "report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
