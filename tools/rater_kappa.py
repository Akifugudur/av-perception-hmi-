"""Cohen's kappa between two raters' episode verdicts (study/second_rater/).

  python tools/rater_kappa.py study/second_rater/first_rater_verdicts.csv filled.csv

Both CSVs need ``id`` and ``verdict`` columns. Episodes without a verdict in either
file are skipped (and listed).
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter

CATEGORIES = ("system_error", "benign", "reference_artefact", "ambiguous")


def read(path: str) -> dict[str, str]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {r["id"].strip(): r.get("verdict", "").strip().lower() for r in csv.DictReader(f)}


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    if n == 0 or n != len(b):
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def compare(r1: dict[str, str], r2: dict[str, str]) -> dict:
    ids = sorted(i for i in r1 if r1[i] and r2.get(i))
    skipped = sorted((set(r1) | set(r2)) - set(ids))
    bad = sorted(i for i in ids if r1[i] not in CATEGORIES or r2[i] not in CATEGORIES)
    if bad:
        raise ValueError(f"unknown verdicts in {bad}; allowed: {', '.join(CATEGORIES)}")
    a, b = [r1[i] for i in ids], [r2[i] for i in ids]
    binary = lambda xs: ["error" if x == "system_error" else "not" for x in xs]
    return {
        "n": len(ids),
        "agreement": sum(x == y for x, y in zip(a, b)) / len(ids) if ids else None,
        "kappa": cohen_kappa(a, b),
        "kappa_binary": cohen_kappa(binary(a), binary(b)),
        "confusion": Counter(zip(a, b)),
        "disagreements": [(i, r1[i], r2[i]) for i in ids if r1[i] != r2[i]],
        "skipped": skipped,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("first")
    ap.add_argument("second")
    a = ap.parse_args(argv)
    r = compare(read(a.first), read(a.second))
    fmt = lambda v: "n/a" if v is None else f"{v:.3f}"
    print(f"episodes rated by both: {r['n']}")
    print(f"raw agreement: {fmt(r['agreement'])}")
    print(f"Cohen's kappa, 4 categories: {fmt(r['kappa'])}")
    print(f"Cohen's kappa, system_error vs not: {fmt(r['kappa_binary'])}")
    print("\nconfusion (first rater rows, second rater columns):")
    print(" " * 20 + "".join(f"{c[:12]:>14}" for c in CATEGORIES))
    for c1 in CATEGORIES:
        print(f"{c1:20}" + "".join(f"{r['confusion'].get((c1, c2), 0):>14}" for c2 in CATEGORIES))
    if r["disagreements"]:
        print("\ndisagreements:")
        for i, x, y in r["disagreements"]:
            print(f"  {i}: {x} vs {y}")
    if r["skipped"]:
        print("\nskipped (no verdict in one file):", ", ".join(r["skipped"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
