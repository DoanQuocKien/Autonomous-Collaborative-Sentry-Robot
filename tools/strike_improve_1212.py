"""Strike-rule improvement study (2026-12-12, offline, no robot): can a closing-range gate cut the false triggers of the
bbox-growth lunge cue on walking / moving-robot data while keeping recall?

  python -m tools.strike_improve_1212 --data <repo>/data --d3-off <d3_1211_1 offline jsonl> --out reports/DoanQuocKien/week-10/strike_improve_1212.json

Builds on tools.strike_rule_1211 (loaders, Wilson / Garwood intervals, harness-equivalent scorer). Adds a rule
  fire = growth(measure) > g within window_s   AND   (gate) the box bottom edge dropped > d * box height within the same window
for `persist` consecutive frames. The bottom-edge drop is a calibration-free range-closing cue: on a flat floor the
bottom edge of the person box moves down the image as the person gets closer; arm and leg swing at constant range does
not move it much, and the box height normalisation makes it scale free. gate d = 0 is the existing rule.
Frames hold faces: nothing here copies them; only derived numbers are written.
"""
import argparse
import json
from collections import deque
from pathlib import Path

import numpy as np

from tools import strike_rule_1211 as sr
from tools.strike_rule_1211 import Prepared, fast_score

NAMES = ("area", "height", "width", "shoulder", "torso")


def features(samples, w):
    """Per-sample arrays for window w: <measure> = v / min(v over previous w s) - 1; drop = (bottom - min bottom) / height."""
    n = len(samples)
    F = {k: np.zeros(n) for k in NAMES + ("drop",)}
    hist = {k: deque() for k in NAMES + ("bottom",)}
    last_t = key = None
    for i, s in enumerate(samples):
        t = float(s.get("t_cap", s["t"]))
        k2 = (s.get("epoch", 0), s.get("track_id", 0))
        if last_t is not None and t <= last_t or k2 != key:
            for h in hist.values():
                h.clear()
        dup = last_t is not None and t == last_t
        last_t, key = t, k2
        if dup:
            continue
        v = {m: sr.measure(s, m) for m in NAMES}
        b = s.get("bbox")
        v["bottom"] = b[3] if v["height"] is not None else None   # same validity as height (min area, no edge cut)
        for m in NAMES + ("bottom",):
            h, x = hist[m], v[m]
            if x is None or x <= 0:
                h.clear()
                continue
            while h and t - h[0][0] > w + 1e-6:
                h.popleft()
            if h:
                if m == "bottom":
                    F["drop"][i] = (x - min(y for _, y in h)) / v["height"]
                else:
                    F[m][i] = x / min(y for _, y in h) - 1.0
            h.append((t, x))
    return F


class GatedPrepared(Prepared):
    """Prepared with the extra gate; rule keys: measure, growth, window_s, persist, gate (0 = off)."""

    def __init__(self, *a, pre_s=sr.PRE_S, **k):
        super().__init__(*a, **k)
        self._f, self.pre_s = {}, pre_s     # pre_s: how long before the label a hit still counts (D4 key presses lag the motion)

    def matched(self, f):
        trig, used, delays = self.triggers(f), set(), []
        for o in self.onsets:
            hits = [j for j, x in enumerate(trig) if j not in used and o - self.pre_s <= x <= o + sr.POST_S]
            if hits:
                used.add(hits[0])
                delays.append((trig[hits[0]] - o) * 1000.0)
        return delays

    def feat(self, w):
        if w not in self._f:
            self._f[w] = features(self.samples, w)
        return self._f[w]

    def flags(self, rule):
        hit = self.feat(rule["window_s"])[rule["measure"]] > rule["growth"]
        if rule.get("gate"):
            d = self.feat(rule["gate_w"])["drop"]
            hit = self._hold(hit, rule.get("hold_s", 0.0)) & (d > rule["gate"])
            if rule.get("cap"):
                hit &= d < rule["cap"]            # closing faster than any lunge seen = a box jump (person enters / is uncovered), not a step
            if rule.get("g2"):                    # second, quick cue (e.g. 0.1 s area growth = arms / body thrown out) within hold2_s
                hit &= self._hold(self.feat(rule["w2"])[rule["m2"]] > rule["g2"], rule.get("hold2_s", 0.3))
        if rule["persist"] == 1:
            return hit
        run, prev, out = 0, -2, np.zeros_like(hit)
        for i in np.flatnonzero(hit):
            run, prev = (run + 1 if i == prev + 1 else 1), i
            out[i] = run >= rule["persist"]
        return out

    def _hold(self, hit, hold_s):
        """True where a growth hit happened within the last hold_s seconds (same epoch): the bottom-edge drop of a
        step lunge builds up after the arm / bbox spike, so the two cues are not simultaneous."""
        if not hold_s:
            return hit
        idx = np.maximum.accumulate(np.where(hit, np.arange(len(hit)), -1))
        j = np.maximum(idx, 0)
        return (idx >= 0) & (self.ep[j] == self.ep) & (self.t - self.t[j] <= hold_s + 1e-6)


def rname(r):
    return "%s>%.2f in %.2fs x%d%s" % (r["measure"], r["growth"], r["window_s"], r["persist"],
                                       " & drop>%.3f in %.1fs, hold %.1fs" % (r["gate"], r["gate_w"], r["hold_s"]) if r.get("gate") else "") \
        + (" & drop<%.2f" % r["cap"] if r.get("cap") else "") \
        + (" & %s>%.2f in %.1fs" % (r["m2"], r["g2"], r["w2"]) if r.get("g2") else "")


RULE_KEYS = ("measure", "growth", "window_s", "persist", "gate", "gate_w", "hold_s", "cap", "m2", "g2", "w2")
OFF = dict(gate=0.0, gate_w=0.0, hold_s=0.0, cap=0.0, m2="area", g2=0.0, w2=0.1)


def grid():
    th = {"area": np.arange(0.20, 1.01, 0.10), "height": np.arange(0.04, 0.41, 0.04),
          "width": np.arange(0.20, 1.01, 0.20), "shoulder": np.arange(0.10, 0.81, 0.20), "torso": np.arange(0.10, 0.81, 0.20)}
    for m in NAMES:
        for w in (0.10, 0.20, 0.30):
            for p in (1, 2):
                for g in th[m]:
                    base = dict(OFF, measure=m, growth=round(float(g), 2), window_s=w, persist=p)
                    yield base                                            # the ungated family (the existing rule)
                    for gate_w in (0.3, 0.5):
                        for gate in (0.02, 0.03, 0.04):
                            for cap in (0.0, 0.15):
                                for g2 in (0.0, 0.2, 0.4):
                                    yield dict(base, gate=gate, gate_w=gate_w, cap=cap, g2=g2, hold_s=0.2 if g2 else 0.0)


def load(data, d3_off, onsets_path, d4_pre_s=sr.PRE_S):
    data = Path(data)
    w9 = data / "D4" / "w9"
    d4 = {s: sr.pose_samples(w9 / s / "pose" / "pose.jsonl") for s in ("cal-lunge", "test-lunge", "cal-neg", "test-neg")}
    ev = {s: sr.events(w9 / s / "events.csv") for s in d4}
    lunge, walk = data / "pursuit" / "strike_1211_lunge_1", data / "pursuit" / "strike_1211_walk_1"
    l_pose, w_pose = sr.pursuit_samples(lunge, "pose"), sr.pursuit_samples(walk, "pose")
    d3 = sr.pursuit_samples(data / "pursuit" / "d3_1211_1", "pose", off_path=d3_off)
    on1210, gaps1210 = sr.onsets_csv(onsets_path, l_pose[-1]["t"])
    neg = lambda d: sr.pose_samples(data / d / "pose-strike1206" / "pose.jsonl")
    L = dict(D4_cal=GatedPrepared(d4["cal-lunge"], ev["cal-lunge"][0], pre_s=d4_pre_s),
             D4_test=GatedPrepared(d4["test-lunge"], ev["test-lunge"][0], pre_s=d4_pre_s),
             L1210=GatedPrepared(l_pose, on1210))
    N = dict(D4_neg=[GatedPrepared(d4[s], ivals=ev[s][1]) for s in d4],
             L1210_gaps=[GatedPrepared(l_pose, ivals=gaps1210)],
             walk1210_8fps=[GatedPrepared(w_pose)],
             D6D7=[GatedPrepared(neg(d)) for d in ("D7_neg_1128", "D6_reid_1128_s1", "D6_reid_1128_s1b", "D6_reid_1128_s2")],
             d3b_1205=[GatedPrepared(neg("d3b_1205"))],
             d3_1211_moving=[GatedPrepared(d3)])
    return L, N


def score(rule, L, N, lunge_keys, neg_keys):
    return fast_score(rule, [L[k] for k in lunge_keys], [p for k in neg_keys for p in N[k]])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--d3-off", required=True, help="offline pose jsonl of data/pursuit/d3_1211_1 (tools.strike_rule_1211 infer --out)")
    ap.add_argument("--onsets", default="reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--d4-pre-s", type=float, default=0.8, help="D4 key presses lag the motion by ~0.45 s (height-growth peak vs key press, this study): a hit up to this long before the label counts. 0.15 = the harness value")
    a = ap.parse_args()
    import logging
    logging.disable(logging.CRITICAL)
    L, N = load(a.data, a.d3_off, a.onsets, a.d4_pre_s)
    rows = list(grid())
    res = dict(grid_size=len(rows))
    plans = {   # tune on one side, score on the other: both directions, since the two lunge protocols differ
        "tune_D4": dict(tune_L=["D4_cal", "D4_test"], tune_N=["D4_neg"],
                        test_L=["L1210"], test_N=["L1210_gaps", "D6D7", "d3b_1205", "d3_1211_moving"]),
        "tune_both_lunges": dict(tune_L=["D4_cal", "D4_test", "L1210"], tune_N=["D4_neg", "L1210_gaps", "d3_1211_moving"],
                                 test_L=[], test_N=["D6D7", "d3b_1205", "walk1210_8fps"]),
        "tune_1210_d3": dict(tune_L=["L1210"], tune_N=["L1210_gaps", "d3_1211_moving"],
                             test_L=["D4_cal", "D4_test"], test_N=["D4_neg", "D6D7", "d3b_1205"]),
    }
    for pn, p in plans.items():
        sc = [dict(r, cal=score(r, L, N, p["tune_L"], p["tune_N"])) for r in rows]
        key = lambda x: (-x["cal"]["recall"], x["cal"]["fp_per_5min"], x["cal"]["median_delay_ms"] or 1e9)
        ok = sorted([x for x in sc if x["cal"]["fp_per_5min"] <= 1.0], key=key)
        ok_nogate = [x for x in ok if not x["gate"]]
        out = []
        for tag, x in (("best gated", ok[0] if ok else None), ("best ungated", ok_nogate[0] if ok_nogate else None),
                       ("deployed", dict(OFF, measure="area", growth=0.40, window_s=0.10, persist=1))):
            if x is None:
                continue
            r = {k: x[k] for k in RULE_KEYS}
            out.append(dict(tag=tag, rule=rname(r), cal=score(r, L, N, p["tune_L"], p["tune_N"]),
                            test={k: score(r, L, N, [k] if k in L else [], [k] if k in N else []) for k in p["test_L"] + p["test_N"]},
                            test_all=score(r, L, N, p["test_L"], p["test_N"])))
        res[pn] = dict(rules=out, front=[dict(rule=rname(x), **x["cal"]) for x in ok[:10]])
        print(pn, json.dumps([(o["rule"], o["tag"], o["cal"].get("recall"), o["cal"].get("fp_per_5min")) for o in out]), flush=True)
    NAMED = dict(
        deployed=dict(OFF, measure="area", growth=0.40, window_s=0.10, persist=1),
        gate_pooled=dict(OFF, measure="height", growth=0.12, window_s=0.3, persist=1, gate=0.02, gate_w=0.5),   # = [strike] closing_* study values
        gate_tuned_on_D4=dict(OFF, measure="height", growth=0.08, window_s=0.3, persist=2, gate=0.02, gate_w=0.5),
        ungated_pooled=dict(OFF, measure="area", growth=0.90, window_s=0.2, persist=1))
    res["named"] = {n: dict(rule=rname(r), **{k: score(r, L, N, [k] if k in L else [], [k] if k in N else []) for k in list(L) + list(N)})
                    for n, r in NAMED.items()}
    res["named_pooled_negatives"] = {n: score(r, L, N, [], ["D4_neg", "L1210_gaps", "D6D7", "d3b_1205", "d3_1211_moving"]) for n, r in NAMED.items()}
    res["negatives_at_live_fps_s"] = round(sum(p.secs for k in ("D4_neg", "L1210_gaps", "D6D7", "d3b_1205", "d3_1211_moving") for p in N[k]), 1)
    # the real LungeDetector (config flag) must give the same counts as the study scorer
    from sentry.perception.pose import LungeDetector, LungeSettings
    chk = []
    for n, kw in (("deployed", {}), ("gate_pooled", dict(closing_drop_fraction=0.02))):
        f = lambda kw=kw: LungeDetector(LungeSettings(**kw))
        for setname, ls, ns in (("L1210", [L["L1210"]], []), ("d3_1211_moving", [], N["d3_1211_moving"]), ("D6D7", [], N["D6D7"])):
            h = sr.score(f, [(p.samples, p.onsets) for p in ls], [(p.samples, p.ivals) for p in ns])
            fs = fast_score(NAMED[n], ls, ns)
            chk.append(dict(rule=n, set=setname, detector=dict(matched=h.get("matched"), false_triggers=h.get("false_triggers")),
                            study=dict(matched=fs.get("matched"), false_triggers=fs.get("false_triggers")),
                            same=all(h.get(q) == fs.get(q) for q in ("matched", "false_triggers"))))
    res["detector_vs_study"] = chk
    print(json.dumps(chk))
    Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
