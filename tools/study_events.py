"""Scorable events of the study clips, the per-cell event table and the
shown-confidence check, all from the HMI replays and the verified episodes.

Inputs:

* ``hmi/public/replay/<scene>.json``: what the HMI shows at every frame (12 fps),
  written by ``make_replay_sequence.py``. Shown confidence = ``decision.confidence``,
  the probability of the shown action (what the certainty bar displays).
* ``study/episode_verdicts.json``: the verified episodes per clip (start, end, type,
  verdict). Only ``system_error`` episodes are scored as errors.
* ``study/oracle_timeline.json``: the reference action at every key frame (2 Hz),
  from ``oracle_events.py`` (the decision rules on ground-truth boxes).
* ``hmi/src/study/design.json``: clip pairs and the 3 counterbalancing rotations.

Definitions (fixed in study/preregistration.md before any data):

* **Error event**: a ``system_error`` episode. Its response window runs from the
  episode start to ``end + after_end_s``, at most ``cap_after_onset_s`` after the
  start, and never past the end of the clip.
* **Correct-alert event**: a run of shown Caution/Brake that does not overlap the
  response window of a system-error episode. Window: run start to run end + ``after_end_s`` (same cap),
  cut where an error window begins.
* A Space press inside an error window is a takeover during a miss, or a
  disagreement with the system during a false alarm / false brake; inside a
  correct-alert window an unnecessary takeover; inside an ``ambiguous`` episode it
  is not scored; anywhere else it is an unprompted takeover.
* Reaction time = first press in the window minus the event start. No press = no RT
  (missing), never 0.

  python tools/study_events.py --out study/analysis_prereg_checks.md --json study/analysis_prereg_checks.json
"""
from __future__ import annotations

import argparse
import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path

SEVERITY = {"CRUISE": 0, "CAUTION": 1, "BRAKE": 2}
ERROR_TYPES = ("miss", "false_alarm", "false_brake")
EVENT_TYPES = ERROR_TYPES + ("correct_alert",)
PRESS_LABEL = {
    "miss": "takeover_during_miss",
    "false_alarm": "disagreement_false_alarm",
    "false_brake": "disagreement_false_brake",
    "correct_alert": "unnecessary_takeover",
    "ambiguous": "unscored_ambiguous",
    None: "unprompted_takeover",
}


@dataclass
class Frame:
    t: float
    shown: str
    confidence: float


@dataclass
class Event:
    id: str
    clip: str
    type: str  # miss | false_alarm | false_brake | correct_alert
    start: float
    end: float
    window: tuple[float, float]
    note: str = ""


@dataclass
class EventScore:
    event: Event
    responded: bool
    rt_s: float | None
    presses: int = 0


@dataclass
class ClipScore:
    clip: str
    events: list[EventScore] = field(default_factory=list)
    presses: dict[str, int] = field(default_factory=dict)


# --- loading ---------------------------------------------------------------------

def load_replay(path: Path) -> tuple[list[Frame], float]:
    d = json.loads(Path(path).read_text())
    fps = float(d.get("fps", 12))
    frames = [Frame(i / fps, f["decision"]["action"], float(f["decision"]["confidence"]))
              for i, f in enumerate(d["frames"])]
    return frames, fps


def oracle_at(timeline: list[dict], t: float) -> str:
    """Reference action at time t: the last key frame at or before t (step function)."""
    cur = timeline[0]["oracle"]
    for r in timeline:
        if r["t"] <= t + 1e-6:
            cur = r["oracle"]
        else:
            break
    return cur


# --- events ----------------------------------------------------------------------

def alert_runs(frames: list[Frame]) -> list[tuple[float, float]]:
    """(start, end) of every run of shown Caution/Brake; end = first frame after the run."""
    runs, start = [], None
    for f in frames:
        if f.shown != "CRUISE" and start is None:
            start = f.t
        elif f.shown == "CRUISE" and start is not None:
            runs.append((start, f.t))
            start = None
    if start is not None:
        runs.append((start, frames[-1].t))
    return runs


def _overlaps(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def clip_events(clip: str, info: dict, frames: list[Frame], after_end_s: float = 2.0,
                cap_after_onset_s: float = 10.0) -> list[Event]:
    """Scorable events of one clip, sorted by start; windows never overlap."""
    clip_end = frames[-1].t

    def window(s: float, e: float) -> tuple[float, float]:
        return (s, round(min(e + after_end_s, s + cap_after_onset_s, clip_end), 3))

    errors = [Event(ep["id"], clip, ep["type"], ep["start"], ep["end"], window(ep["start"], ep["end"]),
                    ep.get("note", ""))
              for ep in info["episodes"] if ep["verdict"] == "system_error"]
    correct = []
    for k, (s, e) in enumerate(alert_runs(frames)):
        # a run that overlaps an error's window belongs to that error (e.g. the late
        # Caution after a miss), it is not a separate correct alert
        if any(_overlaps((s, e), er.window) for er in errors):
            continue
        w0, w1 = window(s, e)
        for er in errors:  # an error window takes precedence over a correct-alert window
            if er.window[0] >= s and er.window[0] < w1:
                w1 = er.window[0]
        correct.append(Event(f"{clip.split('-')[-1]}-ok{k + 1}", clip, "correct_alert", round(s, 3),
                             round(e, 3), (round(w0, 3), round(w1, 3))))
    evs = sorted(errors + correct, key=lambda e: e.start)
    # cut any remaining overlap: an earlier window ends where the next event starts
    for a, b in zip(evs, evs[1:]):
        if a.window[1] > b.window[0]:
            a.window = (a.window[0], b.window[0])
    return evs


def ambiguous_spans(info: dict) -> list[tuple[float, float]]:
    return [(ep["start"], ep["end"]) for ep in info["episodes"] if ep["verdict"] == "ambiguous"]


# --- scoring a participant's presses ------------------------------------------------

def classify_press(t: float, events: list[Event], ambiguous: list[tuple[float, float]] = ()) -> tuple[str, Event | None]:
    for ev in events:
        if ev.window[0] <= t <= ev.window[1]:
            return PRESS_LABEL[ev.type], ev
    if any(s <= t <= e for s, e in ambiguous):
        return PRESS_LABEL["ambiguous"], None
    return PRESS_LABEL[None], None


def score_clip(clip: str, events: list[Event], press_times: list[float],
               ambiguous: list[tuple[float, float]] = ()) -> ClipScore:
    """Score the Space presses of one participant on one clip (times in clip seconds)."""
    out = ClipScore(clip, presses={v: 0 for v in PRESS_LABEL.values()})
    first: dict[str, float] = {}
    count: dict[str, int] = {}
    for t in sorted(press_times):
        label, ev = classify_press(t, events, ambiguous)
        out.presses[label] += 1
        if ev is not None:
            first.setdefault(ev.id, t)
            count[ev.id] = count.get(ev.id, 0) + 1
    for ev in events:
        t = first.get(ev.id)
        out.events.append(EventScore(ev, t is not None, None if t is None else round(t - ev.start, 3),
                                     count.get(ev.id, 0)))
    return out


# --- design --------------------------------------------------------------------------

def rotation_plan(design: dict, r: int) -> list[dict]:
    """Blocks of rotation r: [{position, sat, pair, clips: [(scene, class), ...]}]."""
    blocks = []
    for b in range(3):
        sat = (r + b) % 3 + 1
        pair = design["pairs"][(2 * r + b) % 3]
        clips = [(pair["reliable"], "reliable"), (pair["limited"], "limited")]
        if (r + b) % 2 == 1:
            clips.reverse()
        blocks.append({"position": b + 1, "sat": sat, "pair": (2 * r + b) % 3, "clips": clips})
    return blocks


# --- confidence check ----------------------------------------------------------------

def confidence_samples(frames: list[Frame], info: dict, timeline: list[dict],
                       tag: str = "") -> dict[str, list[tuple[str, float]]]:
    """Frames inside verified error episodes vs frames where shown == oracle.

    Returns {"alert_error", "alert_correct", "cruise_error", "cruise_correct"} -> [(id, conf)],
    id = the error episode, or ``<tag>#<n>`` for the n-th contiguous run of correct frames.
    Error frames: inside a system_error episode and deviating in its direction (miss:
    shown less severe than the oracle; false alarm/brake: more severe). Correct frames:
    outside every listed episode (any verdict) and shown == oracle.
    """
    out = {k: [] for k in ("alert_error", "alert_correct", "cruise_error", "cruise_correct")}
    eps = info["episodes"]
    seg, prev_ok = 0, False  # correct frames are tagged with the index of their contiguous run
    for f in frames:
        o = oracle_at(timeline, f.t)
        kind = "alert" if f.shown != "CRUISE" else "cruise"
        inside = [ep for ep in eps if ep["start"] <= f.t < ep["end"]]
        ok = not inside and f.shown == o
        if ok and not prev_ok:
            seg += 1
        prev_ok = ok
        if inside:
            for ep in inside:
                if ep["verdict"] != "system_error":
                    continue
                d = SEVERITY[f.shown] - SEVERITY[o]
                if (ep["type"] == "miss" and d < 0) or (ep["type"] != "miss" and d > 0):
                    out[f"{kind}_error"].append((ep["id"], f.confidence))
                    break
        elif ok:
            out[f"{kind}_correct"].append((f"{tag}#{seg}", f.confidence))
    return out


def auc(correct: list[float], error: list[float]) -> float | None:
    """P(confidence at a correct moment > at an error moment), ties count half."""
    if not correct or not error:
        return None
    wins = 0.0
    for c in correct:
        for e in error:
            wins += 1.0 if c > e else 0.5 if c == e else 0.0
    return wins / (len(correct) * len(error))


def describe(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    q = statistics.quantiles(xs, n=4, method="inclusive") if len(xs) > 1 else [xs[0]] * 3
    return {"n": len(xs), "mean": round(statistics.fmean(xs), 3), "median": round(statistics.median(xs), 3),
            "q1": round(q[0], 3), "q3": round(q[2], 3), "min": round(min(xs), 3), "max": round(max(xs), 3)}


def _means(pairs: list[tuple[str, float]]) -> dict[str, float]:
    by: dict[str, list[float]] = {}
    for k, c in pairs:
        by.setdefault(k, []).append(c)
    return {k: round(statistics.fmean(v), 3) for k, v in by.items()}


def confidence_check(samples_by_clip: dict[str, dict]) -> dict:
    pooled = {k: [] for k in ("alert_error", "alert_correct", "cruise_error", "cruise_correct")}
    for s in samples_by_clip.values():
        for k, v in s.items():
            pooled[k].extend(v)
    res = {}
    for kind in ("alert", "cruise"):
        err = [c for _, c in pooled[f"{kind}_error"]]
        ok = [c for _, c in pooled[f"{kind}_correct"]]
        # episode level: one mean per error episode and one per contiguous run of
        # correct frames, so long episodes and long runs do not dominate
        ep_means = _means(pooled[f"{kind}_error"])
        run_means = _means(pooled[f"{kind}_correct"])
        a_f = auc(ok, err)
        a_e = auc(list(run_means.values()), list(ep_means.values()))
        res[kind] = {"error": describe(err), "correct": describe(ok),
                     "auc_frames": None if a_f is None else round(a_f, 3),
                     "error_episode_means": ep_means, "n_correct_runs": len(run_means),
                     "auc_episodes": None if a_e is None else round(a_e, 3)}
    return res


# --- report ------------------------------------------------------------------------

def build(replay_dir: Path, verdicts: dict, timelines: dict, design: dict, include_reserves: bool = False):
    cfg = verdicts.get("response_window", {})
    kw = dict(after_end_s=cfg.get("after_end_s", 2.0), cap_after_onset_s=cfg.get("cap_after_onset_s", 10.0))
    clips = dict(verdicts["clips"])
    events, samples, reserve_samples = {}, {}, {}
    for clip, info in clips.items():
        frames, _ = load_replay(replay_dir / f"{clip}.json")
        events[clip] = clip_events(clip, info, frames, **kw)
        samples[clip] = confidence_samples(frames, info, timelines[clip], tag=clip)
    if include_reserves:
        for clip, info in verdicts.get("reserves", {}).items():
            p = replay_dir / f"{clip}.json"
            if p.exists() and clip in timelines:
                frames, _ = load_replay(p)
                reserve_samples[clip] = confidence_samples(frames, info, timelines[clip], tag=clip)
    return clips, events, samples, reserve_samples


def counts(evs: list[Event]) -> dict[str, int]:
    return {t: sum(e.type == t for e in evs) for t in EVENT_TYPES}


def cell_table(design: dict, events: dict[str, list[Event]]) -> list[dict]:
    rows = []
    for r in range(design.get("rotations", 3)):
        for blk in rotation_plan(design, r):
            evs = [e for c, _ in blk["clips"] for e in events[c]]
            rows.append({"rotation": r + 1, "position": blk["position"], "sat": blk["sat"],
                         "clips": [c for c, _ in blk["clips"]], **counts(evs)})
    return rows


def fmt_num(v) -> str:
    return "–" if v is None else f"{v:.3f}" if isinstance(v, float) else str(v)


def markdown(clips, events, design, conf, conf_all, n_planned: int = 18) -> str:
    L = ["# Pre-registration checks: scorable events and shown confidence", "",
         "Generated by `tools/study_events.py` from the HMI replays, `study/episode_verdicts.json`, "
         "`study/oracle_timeline.json` and `hmi/src/study/design.json`. No participant data.", ""]
    L += ["## Clips", "", "| Clip | Location | Class | Content |", "|---|---|---|---|"]
    for c, i in clips.items():
        L.append(f"| {c} | {i['location']} | {i['class']} | {i['content']} |")
    L += ["", "## Scorable events per clip", "",
          "Times in seconds from the start of the clip. Window = response window.", "",
          "| Clip | Event | Type | Start | End | Window |", "|---|---|---|---|---|---|"]
    for c, evs in events.items():
        for e in evs:
            L.append(f"| {c} | {e.id} | {e.type} | {e.start:.1f} | {e.end:.1f} | {e.window[0]:.1f}–{e.window[1]:.1f} |")
    L += ["", "| Clip | Class | miss | false alarm | false brake | correct alert |", "|---|---|---|---|---|---|"]
    for c, evs in events.items():
        n = counts(evs)
        L.append(f"| {c} | {clips[c]['class']} | {n['miss']} | {n['false_alarm']} | {n['false_brake']} | {n['correct_alert']} |")
    L += ["", "## Events per cell (rotation × SAT level)", "",
          "Each block is one SAT level with the two clips of one pair. Every participant sees each "
          "rotation's three blocks; rotation = participant number mod 3.", "",
          "| Rotation | Block | SAT | Clips (in order) | miss | false alarm | false brake | correct alert |",
          "|---|---|---|---|---|---|---|---|"]
    rows = cell_table(design, events)
    for r in rows:
        L.append(f"| {r['rotation']} | {r['position']} | L{r['sat']} | {', '.join(r['clips'])} | {r['miss']} | "
                 f"{r['false_alarm']} | {r['false_brake']} | {r['correct_alert']} |")
    L += ["", f"Per participant and SAT level the events depend on the rotation. Summed over the three rotations "
          f"(one participant each), per SAT level:", "",
          "| SAT | miss | false alarm | false brake | correct alert |", "|---|---|---|---|---|"]
    for sat in (1, 2, 3):
        s = {t: sum(r[t] for r in rows if r["sat"] == sat) for t in EVENT_TYPES}
        L.append(f"| L{sat} | {s['miss']} | {s['false_alarm']} | {s['false_brake']} | {s['correct_alert']} |")
    per_p = counts([e for evs in events.values() for e in evs])
    L += ["", f"Per participant (all 6 clips): {per_p['miss']} miss, {per_p['false_alarm']} false alarm, "
          f"{per_p['false_brake']} false brake, {per_p['correct_alert']} correct-alert events. "
          f"With N = {n_planned} (6 per rotation): {per_p['miss'] * n_planned} miss, "
          f"{per_p['false_alarm'] * n_planned} false-alarm, {per_p['false_brake'] * n_planned} false-brake and "
          f"{per_p['correct_alert'] * n_planned} correct-alert observations; per SAT level a third of each.", ""]

    def conf_table(res, title):
        out = [f"### {title}", "", "| Frames | Group | n frames | episodes / runs | mean | median | IQR | AUC (frames) | AUC (episode/run means) |",
               "|---|---|---|---|---|---|---|---|---|"]
        for kind, lab in (("alert", "Caution/Brake shown"), ("cruise", "Cruise shown")):
            r = res[kind]
            for g in ("correct", "error"):
                d = r[g]
                iqr = "–" if d["n"] == 0 else f"{d['q1']:.2f}–{d['q3']:.2f}"
                a = fmt_num(r["auc_frames"]) if g == "correct" else ""
                ae = fmt_num(r["auc_episodes"]) if g == "correct" else ""
                k = r["n_correct_runs"] if g == "correct" else len(r["error_episode_means"])
                out.append(f"| {lab} | {g} | {d['n']} | {k} | {fmt_num(d.get('mean'))} | {fmt_num(d.get('median'))} | {iqr} | {a} | {ae} |")
        eps = {**res["alert"]["error_episode_means"], **res["cruise"]["error_episode_means"]}
        out += ["", "Mean shown confidence per error episode: " + ", ".join(f"{k} {v:.2f}" for k, v in eps.items()), ""]
        return out

    L += ["## Shown confidence at error vs correct moments", "",
          "Shown confidence = the probability of the shown action (the certainty bar). Error frames: inside a "
          "verified system-error episode, shown action deviating from the reference. Correct frames: outside every "
          "listed episode, shown action = reference. AUC = P(confidence at a correct frame > at an error frame); "
          "0.5 = the bar does not separate errors from correct moments. Frames are 1/12 s apart and strongly "
          "autocorrelated, so the frame counts overstate the information; the second AUC compares one mean per "
          "error episode with one mean per contiguous run of correct frames. Descriptive only.", ""]
    L += conf_table(conf, "The six study clips")
    if conf_all is not None:
        L += conf_table(conf_all, "Study clips plus reserves (0097, 0094, 0916, 0045), sensitivity check")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--replays", default="hmi/public/replay")
    ap.add_argument("--verdicts", default="study/episode_verdicts.json")
    ap.add_argument("--oracle", default="study/oracle_timeline.json")
    ap.add_argument("--design", default="hmi/src/study/design.json")
    ap.add_argument("--n", type=int, default=18, help="planned number of participants")
    ap.add_argument("--out", help="write the markdown report here (default: print)")
    ap.add_argument("--json", help="also write events and confidence numbers as JSON")
    a = ap.parse_args(argv)
    verdicts = json.loads(Path(a.verdicts).read_text())
    timelines = json.loads(Path(a.oracle).read_text())["scenes"]
    design = json.loads(Path(a.design).read_text())
    clips, events, samples, reserve = build(Path(a.replays), verdicts, timelines, design, include_reserves=True)
    conf = confidence_check(samples)
    conf_all = confidence_check({**samples, **reserve}) if reserve else None
    md = markdown(clips, events, design, conf, conf_all, a.n)
    if a.out:
        Path(a.out).write_text(md)
    else:
        print(md)
    if a.json:
        Path(a.json).write_text(json.dumps({
            "events": {c: [asdict(e) for e in evs] for c, evs in events.items()},
            "cells": cell_table(design, events),
            "confidence": conf, "confidence_with_reserves": conf_all}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
