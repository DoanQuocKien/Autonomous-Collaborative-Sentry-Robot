"""Looming cue from optical flow inside the person box (2026-12-14, issue #167, offline exploration on D4).
Per pose sample: Farneback flow on a 64x96 grey crop of the current box between the frame ~0.15 s earlier and now (same box
for both). Features: radial divergence of the flow about the box centre ('expansion'), mean flow magnitude, 90th-percentile
magnitude of the upper half (arms). Compared with box-height growth by AUC for onset windows against negative frames.
  python -m tools.strike_flow_1214 --data data --out reports/DoanQuocKien/week-11/strike_flow_1214.json
Frames hold faces: only the derived numbers are written."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tools import strike_rule_1211 as sr
from tools import strike_research_1214 as R

LAG_S = 0.15


def flow_feats(a, b, box):
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    h, w = a.shape
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
    if x1 - x0 < 16 or y1 - y0 < 24:
        return None
    ca = cv2.resize(a[y0:y1, x0:x1], (64, 96))
    cb = cv2.resize(b[y0:y1, x0:x1], (64, 96))
    f = cv2.calcOpticalFlowFarneback(ca, cb, None, 0.5, 2, 9, 2, 5, 1.1, 0)
    yy, xx = np.mgrid[0:96, 0:64]
    rx, ry = xx - 31.5, yy - 47.5
    rn = np.hypot(rx, ry) + 1e-6
    radial = (f[..., 0] * rx + f[..., 1] * ry) / rn
    mag = np.hypot(f[..., 0], f[..., 1])
    return [float(radial.mean()), float(mag.mean()), float(np.percentile(mag[:48], 90))]


def unit_flow(rec_dir, samples):
    meta = [json.loads(l) for l in open(Path(rec_dir) / "jetbot_meta.jsonl")]
    by_seq = {m["seq"]: m for m in meta}
    ts = np.array([m["t_cap"] for m in meta])
    cache = {}

    def img(m):
        k = m["file"]
        if k not in cache:
            if len(cache) > 8:
                cache.pop(next(iter(cache)))
            cache[k] = cv2.imread(str(Path(rec_dir) / "jetbot" / k), cv2.IMREAD_GRAYSCALE)
        return cache[k]

    out = np.full((len(samples), 3), np.nan)
    for i, s in enumerate(samples):
        m = by_seq.get(s.get("seq"))
        if m is None or s.get("bbox") is None:
            continue
        j = int(np.argmin(np.abs(ts - (m["t_cap"] - LAG_S))))
        if ts[j] >= m["t_cap"] - 0.05:
            continue
        f = flow_feats(img(meta[j]), img(m), s["bbox"])
        if f:
            out[i] = f
    return out


def auc(pos, neg):
    pos, neg = pos[np.isfinite(pos)], neg[np.isfinite(neg)]
    if len(pos) == 0 or len(neg) == 0:
        return None
    neg = neg[::max(1, len(neg) // 4000)]
    return float((pos[:, None] > neg[None, :]).mean())


_orig_hit = R.Unit.hit


def _hit(self, rule):
    c = self.cols
    if rule["kind"] == "flow":
        h = self.F[:, 2] > rule["thr"]
        if rule.get("g", 0) > 0:        # AND box-height growth in 0.3 s
            h = h & (self.X[:, c["g_height_0.3"]] > rule["g"])
        if rule.get("mag", 0) > 0:      # AND whole-box flow magnitude
            h = h & (self.F[:, 1] > rule["mag"])
        return h & self.valid & np.isfinite(self.F[:, 2])
    return _orig_hit(self, rule)


R.Unit.hit = _hit


def flow_rules():
    for p in (1, 2, 3):
        for thr in np.arange(0.2, 3.01, 0.1):
            for g in (0.0, 0.04, 0.08, 0.12):
                for mg in (0.0, 0.3, 0.6):
                    yield dict(kind="flow", thr=round(float(thr), 2), g=g, mag=mg, persist=p)


def stage2(w9, FLs, FNs):
    """Two-way split: select on cal, score on test and the reverse (24 lunges); same protocol for the 12-12 gate and the 12-14 selected family."""
    U = {}
    for sp in ("cal", "test"):
        Ls = sr.pose_samples(w9 / (sp + "-lunge") / "pose" / "pose.jsonl")
        on, _ = sr.events(w9 / (sp + "-lunge") / "events.csv")
        Ns = sr.pose_samples(w9 / (sp + "-neg") / "pose" / "pose.jsonl")
        _, iv = sr.events(w9 / (sp + "-neg") / "events.csv")
        ul, un = R.Unit(sp + "/L", Ls, on, pre_s=0.8, pos_win=(-0.6, 0.2)), R.Unit(sp + "/N", Ns, ivals=iv)
        ul.F, un.F = FLs[sp], FNs[sp]
        # the negative intervals of the lunge recording are a second negative view
        un2 = R.Unit(sp + "/LN", Ls, ivals=sr.events(w9 / (sp + "-lunge") / "events.csv")[1])
        un2.F = FLs[sp]
        U[sp] = (ul, [un, un2])
    out = {}
    for tr, te in (("cal", "test"), ("test", "cal")):
        trL, trN = [U[tr][0]], U[tr][1]
        teL, teN = [U[te][0]], U[te][1]
        row = {}
        for nm, rules in (("flow", list(flow_rules())), ("gate", R.fam_rules("gate")), ("area", R.fam_rules("grow:area"))):
            r, sc = R.select(rules, trL, trN)
            row[nm] = dict(rule=R.rname(r) if r["kind"] != "flow" else str(r), train=sc, test=dict(
                L=sr.fast_score(r, teL, []), N=sr.fast_score(r, [], teN)))
            print(tr, "->", te, nm, row[nm]["test"]["L"].get("matched"), "/", len(teL[0].onsets),
                  "fp/5min", row[nm]["test"]["N"].get("fp_per_5min"), flush=True)
        out[tr + "->" + te] = row
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    w9 = Path(a.data) / "D4" / "w9"
    res, FLs, FNs = {}, {}, {}
    for split in ("cal", "test"):
        Ls = sr.pose_samples(w9 / (split + "-lunge") / "pose" / "pose.jsonl")
        on, _ = sr.events(w9 / (split + "-lunge") / "events.csv")
        Ns = sr.pose_samples(w9 / (split + "-neg") / "pose" / "pose.jsonl")
        _, iv = sr.events(w9 / (split + "-neg") / "events.csv")
        FL = unit_flow(w9 / (split + "-lunge") / "recording", Ls)
        FN = unit_flow(w9 / (split + "-neg") / "recording", Ns)
        XL, vL = R.features(Ls)
        XN, vN = R.features(Ns)
        tL = np.array([float(s["t"]) for s in Ls])
        posm = np.zeros(len(Ls), bool)
        for o in on:
            posm |= (tL >= o - 0.2) & (tL <= o + 0.3)
        tN = np.array([float(s["t"]) for s in Ns])
        negm = np.zeros(len(Ns), bool)
        for a0, a1 in iv:
            negm |= (tN >= a0) & (tN <= a1)
        names = ["flow_expansion", "flow_mag", "flow_arm90"]
        r = {n: auc(FL[posm & vL, k], FN[negm & vN, k]) for k, n in enumerate(names)}
        c = R.feature_names().index("g_height_0.3")
        r["height_growth_0.3"] = auc(XL[posm & vL, c], XN[negm & vN, c])
        r["n_pos"], r["n_neg"] = int((posm & vL).sum()), int((negm & vN).sum())
        res[split] = r
        print(split, r, flush=True)
        FLs[split], FNs[split] = FL, FN
    res["two_way"] = stage2(w9, FLs, FNs)
    Path(a.out).write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
