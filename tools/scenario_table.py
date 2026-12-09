"""Scenario table for the pursuit runs: python -m tools.scenario_table [--dir data/pursuit] [--min-runs 10] [--out reports/<handle>/week-NN/scenarios.md]

Groups run folders <scenario>_<n> by label (scenario = label without the trailing _<n>; fixed labels: see docs/Scenario Runs.md), then per scenario:
runs, successes (plan 4.3: in-band >= 0.80 AND centred >= 0.80 of the run, target never lost for > lost_s), Wilson 95 % interval, mean +- std of the fractions, reacquires, hold events.
A scenario with fewer than --min-runs runs is flagged 'TOO FEW' (HW/69 sec 9: one successful video is not a result). Seeds: none (no randomness).
"""
import argparse, json, math, re, statistics as st
from pathlib import Path


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def success(s, thr=0.8):
    a, b = s.get("time_fraction_distance_in_band_of_run"), s.get("time_fraction_centred_of_run")
    return a is not None and b is not None and a >= thr and b >= thr


def table(root, min_runs=10):
    groups = {}
    for f in sorted(Path(root).glob("*/summary.json")):
        m = re.match(r"(.+)_(\d+)$", f.parent.name)
        s = json.loads(f.read_text())
        if m and not s.get("dry_run") and not s.get("replay"):
            groups.setdefault(m.group(1), []).append(s)
    lines = ["| scenario | runs | success | 95 % interval | in band | centred | tracked | reacquires | note |", "|---|---|---|---|---|---|---|---|---|"]
    ms = lambda xs: "%.2f +- %.2f" % (st.mean(xs), st.pstdev(xs)) if xs else "-"
    for name, rs in sorted(groups.items()):
        k, n = sum(success(r) for r in rs), len(rs)
        lo, hi = wilson(k, n)
        col = lambda key: [r[key] for r in rs if r.get(key) is not None]
        lines.append("| %s | %d | %d/%d | %.2f-%.2f | %s | %s | %s | %d | %s |" % (name, n, k, n, lo, hi, ms(col("time_fraction_distance_in_band_of_run")), ms(col("time_fraction_centred_of_run")),
                     ms(col("coverage_tracked_fraction")), sum(r.get("reacquires", 0) for r in rs), "TOO FEW" if n < min_runs else ""))
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/pursuit")
    ap.add_argument("--min-runs", type=int, default=10)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    t = table(a.dir, a.min_runs)
    print(t)
    if a.out:
        Path(a.out).write_text(t + "\n", encoding="utf-8")
