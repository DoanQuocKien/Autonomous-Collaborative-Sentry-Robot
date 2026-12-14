"""Optical-flow arm-motion cue on every recording, 3-fold held-out protocol (2026-12-14, issue #167, offline).
Flow features (tools.strike_flow_1214.flow_feats, upper-half 90th-percentile magnitude, whole-box magnitude, expansion) are
computed for every pose sample of every unit that has frames, cached in an .npz, appended as rule inputs next to the box
growth features, and the rules (flow, flow AND height growth, flow AND bottom-edge drop) are selected on the training folds only.
  python -m tools.strike_flow3_1214 --data data --d3-off <jsonl> --cache <npz> --out reports/DoanQuocKien/week-11/strike_flow3_1214.json
Frames hold faces: only derived numbers are written."""
import argparse
import json
import logging
from pathlib import Path

import cv2
import numpy as np

from tools import strike_research_1214 as R
from tools import strike_rule_1211 as sr
from tools.strike_flow_1214 import flow_feats, LAG_S

SEED = 1214


def seq_paths(rec, samples):
    meta = [json.loads(l) for l in open(Path(rec) / "jetbot_meta.jsonl")]
    by = {m["seq"]: m for m in meta}
    ts = np.array([m["t_cap"] for m in meta])
    cur, lag = [], []
    for s in samples:
        m = by.get(s.get("seq"))
        if m is None:
            cur.append(None), lag.append(None)
            continue
        j = int(np.argmin(np.abs(ts - (m["t_cap"] - LAG_S))))
        cur.append(Path(rec) / "jetbot" / m["file"])
        lag.append(Path(rec) / "jetbot" / meta[j]["file"] if ts[j] < m["t_cap"] - 0.05 else None)
    return cur, lag


def time_paths(frames_dir, samples):
    fs = sorted(Path(frames_dir).glob("*.jpg"), key=lambda p: float(p.stem))
    ts = np.array([float(p.stem) for p in fs])
    cur, lag = [], []
    for s in samples:
        i = int(np.argmin(np.abs(ts - s["t"])))
        j = int(np.argmin(np.abs(ts - (ts[i] - LAG_S))))
        cur.append(fs[i] if abs(ts[i] - s["t"]) < 0.1 else None)
        lag.append(fs[j] if ts[j] < ts[i] - 0.05 else None)
    return cur, lag


def compute(samples, cur, lag):
    out = np.full((len(samples), 3), np.nan)
    cache = {}

    def img(p):
        if p not in cache:
            if len(cache) > 12:
                cache.pop(next(iter(cache)))
            cache[p] = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        return cache[p]

    for i, s in enumerate(samples):
        if cur[i] is None or lag[i] is None or s.get("bbox") is None:
            continue
        f = flow_feats(img(lag[i]), img(cur[i]), s["bbox"])
        if f:
            out[i] = f
    return out


def attach(U, data, cache_path):
    data = Path(data)
    w9 = data / "D4" / "w9"
    src = {k: ("seq", w9 / k / "recording") for k in ("cal-lunge", "test-lunge", "cal-neg", "test-neg")}
    src["L1210"] = ("time", data / "pursuit" / "strike_1211_lunge_1" / "frames")
    src["d3_moving"] = ("time", data / "pursuit" / "d3_1211_1" / "frames")
    for k, d in (("D7", "D7_neg_1128"), ("D6s1", "D6_reid_1128_s1"), ("D6s1b", "D6_reid_1128_s1b"), ("D6s2", "D6_reid_1128_s2"), ("d3b", "d3b_1205")):
        src[k] = ("seq", data / d)
    cached = dict(np.load(cache_path)) if Path(cache_path).exists() else {}
    for k, (kind, p) in src.items():
        base = next(u for u in U[k] if u is not None)
        if k not in cached:
            cur, lag = (seq_paths if kind == "seq" else time_paths)(p, base.samples)
            cached[k] = compute(base.samples, cur, lag)
            print("flow", k, len(base.samples), "finite", int(np.isfinite(cached[k][:, 2]).sum()), flush=True)
            np.savez(cache_path, **cached)
        for u in U[k]:
            if u is not None:
                u.F = cached[k]


_orig_hit = R.Unit.hit


def _hit(self, rule):
    if rule["kind"] != "flow":
        return _orig_hit(self, rule)
    c = self.cols
    h = self.F[:, 2] > rule["thr"]
    if rule["g"] > 0:
        h = h & (self.X[:, c["g_height_0.3"]] > rule["g"])
    if rule["drop"] > 0:
        h = h & (self.X[:, c["drop_0.5"]] > rule["drop"])
    return h & self.valid & np.isfinite(self.F[:, 2])


R.Unit.hit = _hit


def flow_rules():
    for p in (1, 2, 3):
        for thr in np.arange(0.3, 4.01, 0.1):
            for g in (0.0, 0.04, 0.08, 0.12):
                for drop in (0.0, 0.02):
                    yield dict(kind="flow", thr=round(float(thr), 2), g=g, drop=drop, persist=p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--d3-off", required=True)
    ap.add_argument("--onsets", default="reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    U = R.load_units(a.data, a.d3_off, a.onsets, 0.8)
    attach(U, a.data, a.cache)
    res = {"seed": SEED, "fams": {}}
    for fam, rules in (("flow", list(flow_rules())), ("gate", R.fam_rules("gate")), ("grow:area", R.fam_rules("grow:area"))):
        n = k = fp = 0
        secs, per, folds = 0.0, {}, {}
        for fold, held in R.FOLDS.items():
            trL = [u[0] for kk, u in U.items() if kk not in held and u[0]]
            trN = [u[1] for kk, u in U.items() if kk not in held and u[1]]
            teL = [u[0] for kk, u in U.items() if kk in held and u[0]]
            teN = [u[1] for kk, u in U.items() if kk in held and u[1]]
            r, sc = R.select(rules, trL, trN)
            for u in teL:
                d = u.matched(u.flags(r))
                per[u.name] = (len(d), len(u.onsets))
                n, k = n + len(u.onsets), k + len(d)
            for u in teN:
                c = u.false_triggers(u.flags(r))
                per[u.name] = (c, round(u.secs, 1))
                fp, secs = fp + c, secs + u.secs
            folds[fold] = dict(rule=r if r["kind"] == "flow" else R.rname(r), train=sc)
            print(fam, fold, folds[fold]["rule"], {x: sc.get(x) for x in ("recall", "fp_per_5min")}, flush=True)
        res["fams"][fam] = dict(lunges=n, matched=k, recall=round(k / n, 3), recall_ci95=sr.wilson(k, n), false_triggers=fp, neg_s=round(secs, 1),
                                fp_per_5min=round(fp / secs * 300, 2), fp_ci95=sr.poisson_per5(fp, secs), per_unit=per, folds=folds)
        print("==", fam, k, "/", n, "fp/5min", res["fams"][fam]["fp_per_5min"], flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
