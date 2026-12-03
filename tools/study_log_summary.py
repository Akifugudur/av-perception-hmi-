#!/usr/bin/env python3
"""Summarise HMI study logs into one CSV row per session.

The HMI writes a JSONL log when opened with ``?pid=<participant>`` (see
hmi/src/studyLog.ts); "Export log" downloads it. For every session this reports the
condition (SAT level, confidence display, alert hold, stimulus) and the responses:

* escalations: how often the shown action went up (to CAUTION or BRAKE)
* responded / response_rate / median_rt_s: escalations followed by a takeover
  (Space) within ``--window`` seconds, and how fast. A takeover is credited to the
  latest escalation before it.
* unprompted_takeovers: takeovers outside every response window
* takeovers_shown_cruise: takeovers while the HMI showed CRUISE (distrust of it)
* hidden_s: time the tab was in the background (a trial to check or drop)

  python tools/study_log_summary.py logs/*.jsonl --out study.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path
from typing import Iterable

SEVERITY = {"CRUISE": 0, "CAUTION": 1, "BRAKE": 2}
FIELDS = ["pid", "session", "sat", "confidence", "hold", "source", "locked", "condition_changes",
          "duration_s", "escalations", "responded", "response_rate", "median_rt_s",
          "takeovers", "unprompted_takeovers", "takeovers_shown_cruise", "hidden_s"]


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(events: list[dict], window_s: float = 3.0) -> dict:
    """One session's events (in log order) -> one row."""
    start = next((e for e in events if e["type"] == "session_start"), {})
    conditions = [e for e in events if e["type"] == "condition"]
    cond = conditions[0] if conditions else {}

    escalations, level = [], 0
    for e in events:
        if e["type"] == "decision" and e.get("action") in SEVERITY:
            sev = SEVERITY[e["action"]]
            if sev > level:
                escalations.append(e["t"])
            level = sev

    takeovers = [e for e in events if e["type"] == "takeover"]
    rts: dict[int, float] = {}
    unprompted = 0
    for tk in takeovers:
        before = [t for t in escalations if t <= tk["t"]]
        if before and tk["t"] - before[-1] <= window_s * 1000 and before[-1] not in rts:
            rts[before[-1]] = (tk["t"] - before[-1]) / 1000
        elif not (before and tk["t"] - before[-1] <= window_s * 1000):
            unprompted += 1

    hidden_ms, hidden_since = 0, None
    for e in events:
        if e["type"] == "visibility":
            if e.get("hidden") and hidden_since is None:
                hidden_since = e["t"]
            elif not e.get("hidden") and hidden_since is not None:
                hidden_ms += e["t"] - hidden_since
                hidden_since = None
    if hidden_since is not None and events:
        hidden_ms += events[-1]["t"] - hidden_since

    ts = [e["t"] for e in events]
    return {
        "pid": start.get("pid"),
        "session": start.get("session"),
        "sat": cond.get("sat"),
        "confidence": cond.get("confidence"),
        "hold": cond.get("hold"),
        "source": cond.get("source"),
        "locked": cond.get("locked"),
        "condition_changes": max(0, len(conditions) - 1),
        "duration_s": round((max(ts) - min(ts)) / 1000, 3) if ts else 0.0,
        "escalations": len(escalations),
        "responded": len(rts),
        "response_rate": round(len(rts) / len(escalations), 3) if escalations else None,
        "median_rt_s": round(statistics.median(rts.values()), 3) if rts else None,
        "takeovers": len(takeovers),
        "unprompted_takeovers": unprompted,
        "takeovers_shown_cruise": sum(1 for t in takeovers if t.get("action") == "CRUISE"),
        "hidden_s": round(hidden_ms / 1000, 3),
    }


def log_files(paths: Iterable[Path]) -> list[Path]:
    out = []
    for p in paths:
        out += sorted(p.glob("*.jsonl")) if p.is_dir() else [p]
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("logs", type=Path, nargs="+", help="JSONL files or directories of them")
    p.add_argument("--window", type=float, default=3.0, help="response window after an escalation (s)")
    p.add_argument("--out", type=Path, default=None, help="CSV file (default: stdout)")
    a = p.parse_args(argv)

    rows = [summarize(load(f), a.window) for f in log_files(a.logs)]
    fh = a.out.open("w", newline="", encoding="utf-8") if a.out else sys.stdout
    w = csv.DictWriter(fh, FIELDS)
    w.writeheader()
    w.writerows(rows)
    if a.out:
        fh.close()
        print(f"wrote {a.out} ({len(rows)} sessions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
