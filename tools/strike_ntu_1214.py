"""Strike detection with external NTU RGB+D 120 skeletons added to the training side only (2026-12-14, issue #167, offline).

  python -m tools.strike_ntu_1214 --data data --d3-off <jsonl> --out reports/DoanQuocKien/week-11/strike_ntu_1214.json

Same grouped 3-fold leave-recordings-out protocol as tools.strike_research_1214. For each fold a logistic regression is
fitted (a) on the training recordings only and (b) on the same recordings plus the NTU clips (punch/kick/push/hit as
positives in the arm-extension phase, walking towards / apart and other classes as negatives); the threshold is chosen
on inner leave-one-unit-out scores of the training recordings (the NTU part is always in training). Only camera-free
features are used (no box height / bottom edge, which are scene variables). NTU never enters a held-out fold.
Pickles are read with a restricted unpickler (tools/_safe_pkl.py)."""
import argparse
import json
import logging
from pathlib import Path

import numpy as np

from tools import strike_research_1214 as R
from tools import strike_rule_1211 as sr
from tools._safe_pkl import load

SEED = 1214
POS = {49: "punch", 50: "kick", 51: "push", 105: "hit_obj"}      # 0-indexed NTU labels (A50, A51, A52, A106)
HARD_NEG = {58: "walk_toward", 59: "walk_apart"}
FPS = 30.0
CAMERA_FREE = [i for i, n in enumerate(R.feature_names())
               if n not in ("h_norm", "bottom_norm", "kp_ok") and not n.startswith("drop_")]


def clip_samples(a):
    """pyskl annotation -> sample dicts like pose.jsonl (bbox from confident keypoints, keypoints_xy/conf, t)."""
    kp, sc = np.asarray(a["keypoint"], float), np.asarray(a["keypoint_score"], float)
    if kp.shape[0] > 1:     # two people: take the one who moves more (the actor)
        mv = [np.nanstd(np.diff(kp[m][:, [9, 10, 15, 16]], axis=0)) if kp.shape[1] > 2 else 0 for m in range(kp.shape[0])]
        kp, sc = kp[int(np.argmax(mv))][None], sc[int(np.argmax(mv))][None]
    kp, sc = kp[0], sc[0]
    out = []
    for i in range(kp.shape[0]):
        ok = sc[i] > 0.3
        if ok.sum() < 8:
            out.append(dict(t=i / FPS, bbox=None, keypoints_xy=None, keypoints_conf=None))
            continue
        x, y = kp[i][ok, 0], kp[i][ok, 1]
        pad_y, pad_x = 0.08 * (y.max() - y.min()), 0.08 * (x.max() - x.min())
        out.append(dict(t=i / FPS, bbox=[x.min() - pad_x, y.min() - pad_y, x.max() + pad_x, y.max() + pad_y],
                        keypoints_xy=kp[i].tolist(), keypoints_conf=sc[i].tolist()))
    return out


def ntu_block(path, n_pos, n_neg_other, seed=SEED):
    d = load(path)
    A = d["annotations"]
    rng = np.random.RandomState(seed)
    byl = {}
    for a in A:
        byl.setdefault(a["label"], []).append(a)
    pick = []
    for l in POS:
        idx = rng.permutation(len(byl[l]))[:n_pos]
        pick += [(byl[l][i], 1) for i in idx]
    for l in HARD_NEG:
        idx = rng.permutation(len(byl[l]))[:n_pos]
        pick += [(byl[l][i], 0) for i in idx]
    others = [a for a in A if a["label"] not in POS and a["label"] not in HARD_NEG]
    for i in rng.permutation(len(others))[:n_neg_other]:
        pick.append((others[i], 0))
    X, V, L, N = [], [], [], []
    for a, pos in pick:
        s = clip_samples(a)
        Xc, Vc = R.features(s)
        n = len(s)
        lab = np.zeros(n, bool)
        if pos:     # the arm-extension / step phase: 20-55 % of the clip (onset is not labelled in NTU)
            lab[int(0.2 * n):int(0.55 * n)] = True
        X.append(Xc), V.append(Vc), L.append(lab & Vc), N.append(~lab & Vc & (not pos))
    u = type("Ext", (), {})()
    u.X, u.valid, u.lab, u.neg_mask = np.vstack(X), np.concatenate(V), np.concatenate(L), np.concatenate(N)
    return u


class Ext:
    pass


def fit_lr(units, ext, w_ext):
    """LR on units + ext; ext rows are weighted by repeating nothing: instead its negatives/positives are subsampled by w_ext."""
    lr = R.LR(lam=1e-2, cols=CAMERA_FREE)
    if ext is None:
        return lr.fit(units)
    rng = np.random.RandomState(SEED)
    keep = rng.rand(len(ext.valid)) < w_ext
    e = Ext()
    e.X, e.valid, e.lab, e.neg_mask = ext.X[keep], ext.valid[keep], ext.lab[keep], ext.neg_mask[keep]
    return lr.fit(units + [e])


GATE = R.FIXED["12-12 gate (height>0.12/0.3s & drop>0.02/0.5s)"]


def masked(u, z, gm):
    """gate & model: the 12-12 gate must hold, then the model score ranks (the gate values were set on these data: optimistic)."""
    return np.where(u.hit(GATE), z, -50.0) if gm else z


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True)
    ap.add_argument("--d3-off", required=True)
    ap.add_argument("--onsets", default="reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv")
    ap.add_argument("--ntu", default="data/ext/ntu_pyskl/ntu120_hrnet.pkl")
    ap.add_argument("--n-pos", type=int, default=250)
    ap.add_argument("--n-neg", type=int, default=1200)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    logging.disable(logging.CRITICAL)
    U = R.load_units(a.data, a.d3_off, a.onsets, 0.8)
    ext = ntu_block(a.ntu, a.n_pos, a.n_neg)
    print("ntu frames", len(ext.valid), "pos", int(ext.lab.sum()), "neg", int(ext.neg_mask.sum()), flush=True)
    variants = {"own_only": (None, 0.0, False), "own+ntu_w0.3": (ext, 0.3, False), "own+ntu_w1": (ext, 1.0, False),
                "gate&own": (None, 0.0, True), "gate&own+ntu_w0.3": (ext, 0.3, True)}
    res = {"seed": SEED, "variants": {}}
    for vn, (e, w, gm) in variants.items():
        n = k = fp = 0
        secs, per, folds = 0.0, {}, {}
        for fold, held in R.FOLDS.items():
            trL = [u[0] for kk, u in U.items() if kk not in held and u[0]]
            trN = [u[1] for kk, u in U.items() if kk not in held and u[1]]
            teL = [u[0] for kk, u in U.items() if kk in held and u[0]]
            teN = [u[1] for kk, u in U.items() if kk in held and u[1]]
            files = {}
            for kk, uu in U.items():
                if kk in held:
                    continue
                for u in uu:
                    if u is not None:
                        files.setdefault(id(u.samples), []).append(u)
            merged = []
            for vs in files.values():
                m = vs[0]
                if len(vs) == 2:
                    lv = [x for x in vs if x.onsets][0]
                    nv = [x for x in vs if not x.onsets][0]
                    m = R.Unit.__new__(R.Unit)
                    m.__dict__.update(nv.__dict__)
                    m.lab, m.onsets, m.neg_mask, m.S = lv.lab, lv.onsets, nv.neg_mask & ~lv.lab, {}
                merged.append((m, vs))
            units = [m for m, _ in merged]
            key = "oof_" + vn
            for m in units:
                m.S[key] = masked(m, fit_lr([x for x in units if x is not m], e, w).predict(m), gm)
            for m, vs in merged:
                for v in vs:
                    v.S[key] = m.S[key]
            negp = np.concatenate([v.S[key][v.valid & v.neg_mask] for v in trN])
            negp = negp[negp > -50] if gm else negp
            thrs = np.quantile(negp, 1 - np.geomspace(3e-2, 1e-5, 30))
            rules = [dict(kind="lr", src=key, thr=float(t), persist=p) for t in thrs for p in (1, 2, 3)]
            r, sc = R.select(rules, trL, trN)
            model = fit_lr(units, e, w)
            for v in teL + teN:
                v.S["fin_" + vn] = masked(v, model.predict(v), gm)
            r = dict(r, src="fin_" + vn)
            for u in teL:
                d = u.matched(u.flags(r))
                per[u.name] = (len(d), len(u.onsets))
                n, k = n + len(u.onsets), k + len(d)
            for u in teN:
                c = u.false_triggers(u.flags(r))
                per[u.name] = (c, round(u.secs, 1))
                fp, secs = fp + c, secs + u.secs
            folds[fold] = dict(rule=R.rname(r), train=sc)
            print(vn, fold, per, flush=True)
        res["variants"][vn] = dict(lunges=n, matched=k, recall=round(k / n, 3), recall_ci95=sr.wilson(k, n), false_triggers=fp,
                                   neg_s=round(secs, 1), fp_per_5min=round(fp / secs * 300, 2), fp_ci95=sr.poisson_per5(fp, secs),
                                   per_unit=per, folds=folds)
        print("==", vn, {x: res["variants"][vn][x] for x in ("matched", "lunges", "recall", "fp_per_5min")}, flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main()
