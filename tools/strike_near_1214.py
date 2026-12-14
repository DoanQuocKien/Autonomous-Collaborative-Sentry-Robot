"""Strike rules armed only when the target is near (box height >= a fraction of the image height), 2026-12-14, issue #167, offline.
A lunge only matters when the person is within reach, so false triggers while they walk far away need not count against a
rule that is not armed there. Same grouped 3-fold held-out protocol and data as tools.strike_research_1214; the arming
height is part of the grid and is chosen on the training folds only (max recall at <= 1 false trigger / 5 min).
  python -m tools.strike_near_1214 --data data --d3-off <jsonl> --out reports/DoanQuocKien/week-11/strike_near_1214.json
"""
import argparse
import json
import logging
from pathlib import Path

import numpy as np

from tools import strike_research_1214 as R
from tools import strike_rule_1211 as sr

NEARS = (0.0, 0.3, 0.4, 0.5, 0.6, 0.7)      # h_norm = box height / 480; 0.0 = not armed-gated (the 12-14 baseline)
_orig_hit = R.Unit.hit


def hit(self, rule):
    base = _orig_hit(self, dict(rule, kind=rule["base"]) if "base" in rule else rule)
    if rule.get("near", 0.0) > 0:
        base = base & (self.X[:, self.cols["h_norm"]] >= rule["near"])
    return base


R.Unit.hit = hit


def near_rules(fam):
    out = []
    for r in R.fam_rules(fam):
        for nr in NEARS:
            out.append(dict(r, near=nr))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--d3-off", required=True)
    ap.add_argument("--onsets", default="reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    U = R.load_units(a.data, a.d3_off, a.onsets, 0.8)
    res = {"seed": R.SEED, "near_values": NEARS, "fams": {}}
    for fam in ("gate", "grow:area", "grow:height"):
        n = k = fp = 0
        secs, per, folds = 0.0, {}, {}
        for fold, held in R.FOLDS.items():
            trL = [u[0] for kk, u in U.items() if kk not in held and u[0]]
            trN = [u[1] for kk, u in U.items() if kk not in held and u[1]]
            teL = [u[0] for kk, u in U.items() if kk in held and u[0]]
            teN = [u[1] for kk, u in U.items() if kk in held and u[1]]
            r, sc = R.select(near_rules(fam), trL, trN)
            for u in teL:
                d = u.matched(u.flags(r))
                per[u.name] = (len(d), len(u.onsets))
                n, k = n + len(u.onsets), k + len(d)
            for u in teN:
                c = u.false_triggers(u.flags(r))
                per[u.name] = (c, round(u.secs, 1))
                fp, secs = fp + c, secs + u.secs
            folds[fold] = dict(rule=R.rname(r), near=r["near"], train=sc)
            print(fam, fold, R.rname(r), "near", r["near"], flush=True)
        res["fams"][fam] = dict(lunges=n, matched=k, recall=round(k / n, 3), recall_ci95=sr.wilson(k, n), false_triggers=fp, neg_s=round(secs, 1),
                                fp_per_5min=round(fp / secs * 300, 2), fp_ci95=sr.poisson_per5(fp, secs), per_unit=per, folds=folds)
        print("==", fam, k, "/", n, "fp/5min", res["fams"][fam]["fp_per_5min"], flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
