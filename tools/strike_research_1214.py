"""Strike detection research (2026-12-14, issue #167, offline): keypoint / raw-box / gated rules and a small logistic
regression on windowed pose features, scored with a grouped, nested held-out protocol (seeds fixed).

  python -m tools.strike_research_1214 --data <repo>/data --d3-off <offline pose jsonl of d3_1211_1> --out reports/DoanQuocKien/week-11/strike_research_1214.json

Reuses tools.strike_rule_1211 (loaders, Wilson / Garwood intervals, harness-equivalent trigger semantics).
Units (one recording each) are split in 3 outer folds; in every fold the rule family (grid search or LR + threshold)
is fitted ONLY on the other units and scored on the held-out ones. The LR threshold is chosen on inner leave-one-unit-out
scores of the training units. Nothing here is tuned on a held-out unit. Frames hold faces: only derived numbers are written.
"""
import argparse
import json
import logging
from collections import deque
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

from tools import strike_rule_1211 as sr

SEED = 1214
WINS = (0.1, 0.2, 0.3, 0.5)
MEAS = ("area", "height", "width", "shoulder", "torso")
KPC = 0.5
# base vector columns
B = {n: i for i, n in enumerate("area height width shoulder torso bottom cx lwx lwy rwx rwy lax lay rax ray".split())}


def base_vec(s):
    """Raw cues of one sample or None when the box is unusable (edge cut / too small, as LungeDetector)."""
    if sr.measure(s, "height") is None:
        return None
    b = s["bbox"]
    w, h = b[2] - b[0], b[3] - b[1]
    v = np.full(len(B), np.nan)
    v[B["area"]], v[B["height"]], v[B["width"]] = w * h, h, w
    v[B["bottom"]], v[B["cx"]] = b[3], 0.5 * (b[0] + b[2])
    v[B["shoulder"]], v[B["torso"]] = [np.nan if x is None else x for x in (sr.measure(s, "shoulder"), sr.measure(s, "torso"))]
    k, c = s.get("keypoints_xy"), s.get("keypoints_conf")
    if k is not None and c is not None:
        for j, nm in ((9, "lw"), (10, "rw"), (15, "la"), (16, "ra")):
            if c[j] >= KPC:
                v[B[nm + "x"]], v[B[nm + "y"]] = k[j]
    return v


def _min_ratio(H, j, now):
    x = H[:, j]
    x = x[np.isfinite(x) & (x > 0)]
    return 0.0 if len(x) == 0 or not np.isfinite(now) or now <= 0 else now / x.min() - 1.0


def feature_names():
    n = ["g_%s_%.1f" % (m, w) for m in MEAS for w in WINS]
    n += ["drop_0.3", "drop_0.5", "wrist_0.1", "wrist_0.2", "ankle_0.2", "sep_up_0.3", "ankle_dy", "dcx_0.3", "h_norm", "bottom_norm", "kp_ok"]
    return n


def features(samples):
    """Causal per-frame features -> (X [n, d], valid [n]). History resets on an invalid box, a duplicate/back step or a track change."""
    n, names = len(samples), feature_names()
    X, valid = np.zeros((n, len(names))), np.zeros(n, bool)
    hist, last_t, key = deque(), None, None
    for i, s in enumerate(samples):
        t = float(s.get("t_cap", s["t"]))
        k2 = (s.get("epoch", 0), s.get("track_id", 0))
        if (last_t is not None and t <= last_t) or k2 != key:
            hist.clear()
        dup = last_t is not None and t == last_t
        last_t, key = t, k2
        if dup:
            continue
        v = base_vec(s)
        if v is None:
            hist.clear()
            continue
        while hist and t - hist[0][0] > WINS[-1] + 1e-6:
            hist.popleft()
        valid[i] = True
        h, row = v[B["height"]], []
        if hist:
            ts = np.array([a for a, _ in hist])
            Hall = np.array([b for _, b in hist])
        for m in MEAS:
            for w in WINS:
                if hist:
                    Hw = Hall[t - ts <= w + 1e-6]
                    row.append(_min_ratio(Hw, B[m], v[B[m]]) if len(Hw) else 0.0)
                else:
                    row.append(0.0)
        f = dict(zip(names, np.zeros(len(names))))
        f.update(zip(names[:len(row)], row))
        if hist:
            for w, nm in ((0.3, "drop_0.3"), (0.5, "drop_0.5")):
                Hw = Hall[t - ts <= w + 1e-6]
                if len(Hw):
                    f[nm] = (v[B["bottom"]] - Hw[:, B["bottom"]].min()) / h
            for w, nm in ((0.1, "wrist_0.1"), (0.2, "wrist_0.2")):
                Hw = Hall[t - ts <= w + 1e-6]
                if len(Hw):
                    d = [np.hypot(v[B[p + "x"]] - Hw[0, B[p + "x"]], v[B[p + "y"]] - Hw[0, B[p + "y"]]) for p in ("lw", "rw")]
                    d = [x for x in d if np.isfinite(x)]
                    f[nm] = max(d) / h if d else 0.0
            Hw = Hall[t - ts <= 0.2 + 1e-6]
            if len(Hw):
                d = [np.hypot(v[B[p + "x"]] - Hw[0, B[p + "x"]], v[B[p + "y"]] - Hw[0, B[p + "y"]]) for p in ("la", "ra")]
                d = [x for x in d if np.isfinite(x)]
                f["ankle_0.2"] = max(d) / h if d else 0.0
            Hw = Hall[t - ts <= 0.3 + 1e-6]
            if len(Hw):
                sep = np.abs(Hw[:, B["lay"]] - Hw[:, B["ray"]]) / Hw[:, B["height"]]
                cur = abs(v[B["lay"]] - v[B["ray"]]) / h
                f["sep_up_0.3"] = cur - np.nanmin(sep) if np.isfinite(sep).any() and np.isfinite(cur) else 0.0
                f["dcx_0.3"] = (v[B["cx"]] - Hw[0, B["cx"]]) / h
        cur = abs(v[B["lay"]] - v[B["ray"]]) / h
        f["ankle_dy"] = cur if np.isfinite(cur) else 0.0
        f["h_norm"], f["bottom_norm"] = h / 480.0, v[B["bottom"]] / 480.0
        f["kp_ok"] = float(np.isfinite(v[B["shoulder"]]))
        X[i] = [0.0 if not np.isfinite(f[nm]) else f[nm] for nm in names]
        hist.append((t, v))
    return X, valid


class Unit(sr.Prepared):
    """One recording: samples + cached features, optional lunge onsets / negative intervals, per-rule flags."""

    def __init__(self, name, samples, onsets=None, ivals=None, pre_s=sr.PRE_S, pos_win=(0.0, 0.5)):
        super().__init__(samples, onsets, ivals)
        self.name, self.pre_s, self.pos_win = name, pre_s, pos_win
        self.X, self.valid = features(samples)
        self.S = {}
        self.cols = {c: i for i, c in enumerate(feature_names())}
        self.lab = np.zeros(len(samples), bool)           # training positives (onset window)
        for o in self.onsets:
            self.lab |= (self.t >= o + pos_win[0]) & (self.t <= o + pos_win[1])
        self.neg_mask = self.mask & ~self.lab if ivals is not None or onsets is None else np.zeros(len(samples), bool)

    def matched(self, f):
        trig, used, delays = self.triggers(f), set(), []
        for o in self.onsets:
            hits = [j for j, x in enumerate(trig) if j not in used and o - self.pre_s <= x <= o + sr.POST_S]
            if hits:
                used.add(hits[0])
                delays.append((trig[hits[0]] - o) * 1000.0)
        return delays

    def hit(self, rule):
        k, c = rule["kind"], self.cols
        if k == "grow":
            h = self.X[:, c["g_%s_%.1f" % (rule["m"], rule["w"])]] > rule["thr"]
        elif k == "gate":       # height growth AND bottom edge drop (the 12-12 closing-range cue)
            h = (self.X[:, c["g_height_%.1f" % rule["w"]]] > rule["thr"]) & (self.X[:, c["drop_%.1f" % rule["gw"]]] > rule["d"])
        elif k == "wrist":
            h = self.X[:, c["wrist_%.1f" % rule["w"]]] > rule["thr"]
        elif k == "wrist_and":  # wrist speed AND shoulder growth
            h = (self.X[:, c["wrist_0.2"]] > rule["thr"]) & (self.X[:, c["g_shoulder_0.3"]] > rule["g2"])
        elif k == "lr":
            h = self.S[rule["src"]] > rule["thr"]
        else:
            raise ValueError(k)
        return h & self.valid

    def flags(self, rule):
        hit = self.hit(rule)
        if rule["persist"] == 1:
            return hit
        run, prev, out = 0, -2, np.zeros_like(hit)
        for i in np.flatnonzero(hit):
            run, prev = (run + 1 if i == prev + 1 else 1), i
            out[i] = run >= rule["persist"]
        return out


def rname(r):
    k = r["kind"]
    b = {"grow": "%s growth > %.2f in %.1fs" % (r.get("m"), r.get("thr", 0), r.get("w", 0)),
         "gate": "height growth > %.2f in %.1fs & bottom drop > %.3f in %.1fs" % (r.get("thr", 0), r.get("w", 0), r.get("d", 0), r.get("gw", 0)),
         "wrist": "wrist speed > %.2f h in %.1fs" % (r.get("thr", 0), r.get("w", 0)),
         "wrist_and": "wrist > %.2f h/0.2s & shoulder growth > %.2f/0.3s" % (r.get("thr", 0), r.get("g2", 0)),
         "lr": "LR logit > %.3g" % r.get("thr", 0)}[k]
    return "%s x%d" % (b, r["persist"])


# ------------------------------------------------------------------ grids
def grid(kind):
    for p in (1, 2, 3):
        if kind.startswith("grow:"):
            m = kind[5:]
            top = {"area": 1.5, "height": 0.6}.get(m, 1.0)
            for w in WINS:
                for thr in np.arange(0.04, top + 1e-9, 0.04 if m == "height" else 0.05):
                    yield dict(kind="grow", m=m, w=w, thr=round(float(thr), 3), persist=p)
        elif kind == "gate":
            for w in (0.2, 0.3, 0.5):
                for thr in np.arange(0.04, 0.31, 0.02):
                    for gw in (0.3, 0.5):
                        for d in (0.01, 0.02, 0.03, 0.04, 0.06):
                            yield dict(kind="gate", w=w, thr=round(float(thr), 3), gw=gw, d=d, persist=p)
        elif kind == "wrist":
            for w in (0.1, 0.2):
                for thr in np.arange(0.05, 1.01, 0.05):
                    yield dict(kind="wrist", w=w, thr=round(float(thr), 3), persist=p)
        elif kind == "wrist_and":
            for thr in np.arange(0.1, 0.81, 0.05):
                for g2 in np.arange(0.05, 0.51, 0.05):
                    yield dict(kind="wrist_and", thr=round(float(thr), 3), g2=round(float(g2), 3), persist=p)


def select(rules, L, N):
    """Best rule on the training units: max recall with <= 1 false trigger / 5 min, then fewer false triggers, then lower delay."""
    rows = [(r, sr.fast_score(r, L, N)) for r in rules]
    ok = [x for x in rows if x[1].get("fp_per_5min", 0) <= 1.0]
    if not ok:      # nothing meets the false-trigger limit: take the quietest rule, not the most sensitive one
        return min(rows, key=lambda x: (x[1].get("fp_per_5min", 0), -x[1].get("recall", 0)))
    return min(ok, key=lambda x: (-x[1].get("recall", 0), x[1].get("fp_per_5min", 0), x[1].get("median_delay_ms") or 1e9))


# ------------------------------------------------------------------ logistic regression (numpy / scipy, fixed seed)
class LR:
    def __init__(self, lam=1e-2, neg_frac=0.25, cols=None):
        self.lam, self.neg_frac, self.cols = lam, neg_frac, cols

    def fit(self, units):
        rng = np.random.RandomState(SEED)
        Xs, ys = [], []
        for u in units:
            pos = u.valid & u.lab
            neg = u.valid & u.neg_mask
            neg = neg & (rng.rand(len(neg)) < self.neg_frac)
            Xs += [u.X[pos], u.X[neg]]
            ys += [np.ones(pos.sum()), np.zeros(neg.sum())]
        X, y = np.vstack(Xs), np.concatenate(ys)
        if self.cols is not None:
            X = X[:, self.cols]
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        Z = np.hstack([(X - self.mu) / self.sd, np.ones((len(X), 1))])
        w = np.where(y == 1, 0.5 / max(y.sum(), 1), 0.5 / max((1 - y).sum(), 1))     # classes balanced
        def f(b):
            z = Z @ b
            ll = np.logaddexp(0, z) - y * z
            g = Z.T @ (w * (1 / (1 + np.exp(-z)) - y)) + self.lam * np.r_[b[:-1], 0.0]
            return (w * ll).sum() + 0.5 * self.lam * (b[:-1] ** 2).sum(), g
        self.b = minimize(f, np.zeros(Z.shape[1]), jac=True, method="L-BFGS-B", options=dict(maxiter=500)).x
        return self

    def predict(self, u):
        X = u.X if self.cols is None else u.X[:, self.cols]
        z = np.hstack([(X - self.mu) / self.sd, np.ones((len(X), 1))]) @ self.b
        return z      # logit: the probability saturates at 1.0 for the strongest frames and breaks the threshold search


COLS_BOX = [i for i, n in enumerate(feature_names()) if not (n.startswith(("g_shoulder", "g_torso", "wrist", "ankle", "sep_up", "kp_ok")))]


# ------------------------------------------------------------------ data
def load_units(data, d3_off, onsets_path, d4_pre):
    data = Path(data)
    w9 = data / "D4" / "w9"
    d4 = {s: sr.pose_samples(w9 / s / "pose" / "pose.jsonl") for s in ("cal-lunge", "test-lunge", "cal-neg", "test-neg")}
    ev = {s: sr.events(w9 / s / "events.csv") for s in d4}
    lp = sr.pursuit_samples(data / "pursuit" / "strike_1211_lunge_1", "pose")
    on1210, gaps = sr.onsets_csv(onsets_path, lp[-1]["t"])
    neg = lambda d: sr.pose_samples(data / d / "pose-strike1206" / "pose.jsonl")
    d3 = sr.pursuit_samples(data / "pursuit" / "d3_1211_1", "pose", off_path=d3_off)
    U = {}
    for s in ("cal-lunge", "test-lunge"):   # lunges and the negative intervals of the same recording are two scoring views of one unit
        U[s] = (Unit(s + "/L", d4[s], ev[s][0], pre_s=d4_pre, pos_win=(-0.6, 0.2)), Unit(s + "/N", d4[s], ivals=ev[s][1]))
    for s in ("cal-neg", "test-neg"):
        U[s] = (None, Unit(s, d4[s], ivals=ev[s][1]))
    U["L1210"] = (Unit("L1210/L", lp, on1210, pos_win=(0.0, 0.5)), Unit("L1210/N", lp, ivals=gaps))
    U["d3_moving"] = (None, Unit("d3_moving", d3))
    for k, d in (("D7", "D7_neg_1128"), ("D6s1", "D6_reid_1128_s1"), ("D6s1b", "D6_reid_1128_s1b"), ("D6s2", "D6_reid_1128_s2")):
        U[k] = (None, Unit(k, neg(d)))
    U["d3b"] = (None, Unit("d3b", neg("d3b_1205")))
    return U


FOLDS = {"A_D4cal": ["cal-lunge", "cal-neg", "D7", "D6s1"],
         "B_D4test": ["test-lunge", "test-neg", "d3b"],
         "C_1210": ["L1210", "d3_moving", "D6s1b", "D6s2"]}


def fam_rules(fam):
    if fam.startswith("grow:") or fam in ("gate", "wrist", "wrist_and"):
        return list(grid(fam))
    raise ValueError(fam)


FAMILIES = ["grow:area", "grow:height", "grow:width", "grow:shoulder", "grow:torso", "wrist", "wrist_and", "gate"]
FIXED = {"deployed (area>0.40 in 0.1s)": dict(kind="grow", m="area", w=0.1, thr=0.40, persist=1),
         "12-12 gate (height>0.12/0.3s & drop>0.02/0.5s)": dict(kind="gate", w=0.3, thr=0.12, gw=0.5, d=0.02, persist=1)}


def agg(rule, ls, ns):
    return sr.fast_score(rule, ls, ns)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--d3-off", required=True)
    ap.add_argument("--onsets", default="reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--d4-pre-s", type=float, default=0.8)
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    np.random.seed(SEED)
    U = load_units(a.data, a.d3_off, a.onsets, a.d4_pre_s)
    allL = [u[0] for u in U.values() if u[0]]
    allN = [u[1] for u in U.values() if u[1]]
    res = dict(seed=SEED, folds=FOLDS, lunges={k: len(v[0].onsets) for k, v in U.items() if v[0]},
               neg_s={k: round(v[1].secs, 1) for k, v in U.items()}, fixed_all={})
    for nm, r in FIXED.items():     # nothing selected: scored on every unit
        res["fixed_all"][nm] = dict(pooled=agg(r, allL, allN), per_unit={k: agg(r, [v[0]] if v[0] else [], [v[1]]) for k, v in U.items()})
    fams = FAMILIES + ["lr_box", "lr_all", "lr_all_l2"]
    oof = {f: dict(folds={}) for f in fams}
    for fold, held in FOLDS.items():
        trL = [u[0] for k, u in U.items() if k not in held and u[0]]
        trN = [u[1] for k, u in U.items() if k not in held and u[1]]
        teL = [u[0] for k, u in U.items() if k in held and u[0]]
        teN = [u[1] for k, u in U.items() if k in held and u[1]]
        tr_units = [u for k, uu in U.items() if k not in held for u in uu if u is not None]
        # a unit's lunge view and negative view share one X; LR trains once per sample file
        tr_files = {}
        for u in tr_units:
            tr_files.setdefault(id(u.samples), []).append(u)
        for f in fams:
            if f.startswith("lr_"):
                cols = COLS_BOX if f == "lr_box" else None
                lam = 1.0 if f == "lr_all_l2" else 1e-2
                # merge lunge and negative views of the same file: labels from the lunge view, neg_mask from the negative view
                merged = []
                for vs in tr_files.values():
                    m = vs[0]
                    if len(vs) == 2:
                        lv = [x for x in vs if x.onsets][0]
                        nv = [x for x in vs if not x.onsets][0]
                        m = Unit.__new__(Unit)
                        m.__dict__.update(nv.__dict__)
                        m.lab, m.onsets = lv.lab, lv.onsets
                        m.neg_mask = nv.neg_mask & ~lv.lab
                        m.S = {}
                    merged.append((m, vs))
                # inner OOF scores are written back to every view
                units = [m for m, _ in merged]
                for m in units:
                    m.S[f + "_oof"] = LR(lam=lam, cols=cols).fit([x for x in units if x is not m]).predict(m)
                for m, vs in merged:
                    for v in vs:
                        v.S[f + "_oof"] = m.S[f + "_oof"]
                negp = np.concatenate([v.S[f + "_oof"][v.valid & v.neg_mask] for v in trN])
                thrs = np.quantile(negp, 1 - np.geomspace(3e-2, 1e-5, 30))
                rules = [dict(kind="lr", src=f + "_oof", thr=float(t), persist=p) for t in thrs for p in (1, 2, 3)]
                r, sc = select(rules, trL, trN)
                model = LR(lam=lam, cols=cols).fit(units)
                for v in teL + teN:
                    v.S[f + "_final"] = model.predict(v)
                r = dict(r, src=f + "_final")
                top = sorted(np.abs(model.b[:-1]).argsort()[::-1][:6])
                coef = {feature_names()[(cols or list(range(len(model.b) - 1)))[i]]: round(float(model.b[i]), 2) for i in top}
            else:
                r, sc = select(fam_rules(f), trL, trN)
                coef = None
            te = dict(L=agg(r, teL, []) if teL else None, N=agg(r, [], teN))
            if f.startswith("lr_"):
                for v in teL + teN:
                    v.S[f + "_final"] = model.predict(v)
                orules = [dict(kind="lr", src=f + "_final", thr=float(t), persist=p)
                          for t in np.quantile(np.concatenate([v.S[f + "_final"][v.valid & v.neg_mask] for v in teN]), 1 - np.geomspace(3e-1, 3e-6, 60)) for p in (1, 2, 3)]
            else:
                orules = fam_rules(f)
            if teL:      # oracle: the rule picked ON the held-out fold (optimistic ceiling, NOT a result)
                orc = select(orules, teL, teN)
                te["oracle"] = dict(rule=rname(orc[0]), **{k: orc[1].get(k) for k in ("matched", "onsets", "false_triggers", "fp_per_5min")})
            oof[f]["folds"][fold] = dict(rule=rname(r), rule_dict={k: v for k, v in r.items() if k != "src"}, train=sc, test=te, coef=coef)
            oof[f].setdefault("_r", {})[fold] = (r, teL, teN)
        print("fold", fold, {f: (oof[f]["folds"][fold]["test"]["L"] or {}).get("matched") for f in fams}, flush=True)
    # pooled out-of-fold numbers: recall over all lunges, false triggers over all negatives
    for f in fams:
        n = k = fp = 0
        secs, delays = 0.0, []
        per = {}
        for fold, (r, teL, teN) in oof[f]["_r"].items():
            for u in teL:
                d = u.matched(u.flags(r))
                per[u.name] = (len(d), len(u.onsets))
                n, k, delays = n + len(u.onsets), k + len(d), delays + ([x for x in d] if u.name.startswith("L1210") else [])
            for u in teN:
                c = u.false_triggers(u.flags(r))
                per[u.name] = (c, round(u.secs, 1))
                fp, secs = fp + c, secs + u.secs
        oof[f]["pooled"] = dict(lunges=n, matched=k, recall=round(k / n, 3), recall_ci95=sr.wilson(k, n), false_triggers=fp, neg_s=round(secs, 1),
                                fp_per_5min=round(fp / secs * 300, 2), fp_ci95=sr.poisson_per5(fp, secs),
                                delay_1210_median_ms=round(float(np.median(delays)), 1) if delays else None, per_unit=per)
        k1210 = [x for x in oof[f]["_r"]["C_1210"][1] if x.name.startswith("L1210")]
        if k1210:
            r = oof[f]["_r"]["C_1210"][0]
            oof[f]["pooled"]["recall_1210"] = len(k1210[0].matched(k1210[0].flags(r)))
        del oof[f]["_r"]
    res["oof"] = oof
    for f in fams:
        o = [x["test"]["oracle"] for x in oof[f]["folds"].values() if "oracle" in x["test"]]
        oof[f]["oracle_matched"] = sum(x["matched"] for x in o)
        oof[f]["oracle_fp_max_per_5min"] = max(x["fp_per_5min"] or 0 for x in o)
    # box source on the 12-10 lunge run: tracker (Kalman) vs raw detector vs pose box, fixed rules, no selection
    data = Path(a.data)
    src = {}
    for k in ("tracker", "det", "pose"):
        smp = sr.pursuit_samples(data / "pursuit" / "strike_1211_lunge_1", k)
        on, gaps = sr.onsets_csv(a.onsets, smp[-1]["t"])
        ul, un = Unit("L1210_" + k, smp, on), Unit("gaps_" + k, smp, ivals=gaps)
        src[k] = {nm: dict(L=agg(r, [ul], []), N=agg(r, [], [un])) for nm, r in FIXED.items()}
    res["box_source_1210"] = src
    Path(a.out).write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    print(json.dumps({f: oof[f]["pooled"] | {"per_unit": None} for f in fams}, indent=1, default=float))
    print(json.dumps({n: v["pooled"] for n, v in res["fixed_all"].items()}, indent=1, default=float))


if __name__ == "__main__":
    main()
