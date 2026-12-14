"""Agent R angle 2/3: cues and decision rules on the moving run data/pursuit/d3_1211_1 (HNHL target, KR distractor; 90 s, 2037 tracked boxes in the live log).
Labels (identity per tracked box) come from eye-checked frame montages of every tracklet (2026-12-14), NOT from any embedding: KR = ids 10, 14, 48, 59, 60, 64, 66, id 23 before 39.4 s and id 5
in 39.4-39.95 s (the tracker moved ids onto his legs); everything else is HNHL; the merged box (id 48, 66.54-66.69 s, both people) counts as KR (a lock there is the 66.7 s wrong lock).
Dev = t < 45 s, held-out = t >= 45 s (the run has one wrong-person episode in each half). Seeds 1214. Local data only; the script writes numbers.
Stages: embed (band embeddings of every box, cached) | cues (separation AUC by cue) | rules (lock replay)   PYTHONPATH=. python tools/ident_r_lock.py cues"""
import json
import pickle
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, ".")
from tools.ident_r_synth import SEED, encode_batched, load_encoder  # noqa: E402

CACHE = Path("C:/Users/admin/AppData/Local/Temp/claude/s/626197433697/scratchpad/ident_R")
RUN = Path("data/pursuit/d3_1211_1")
KR_IDS = {10, 14, 48, 59, 60, 64, 66}
SPLIT_T = 45.0


def label(tid, t):
    """1 = target (HNHL), 0 = distractor (KR, or the merged box)."""
    if tid in KR_IDS or (tid == 23 and t < 39.4) or (tid == 5 and 39.4 <= t <= 39.95):
        return 0
    return 1


def load_dets():
    D = pickle.load(open(CACHE / "dets.pkl", "rb"))
    for d in D:
        d["y"] = label(d["tid"], d["t"])
    return D


def bands(d, img):
    """crops of one box: full, torso (shoulder..hip from the pose), legs (hip..box bottom); None when the pose does not give them."""
    x1, y1, x2, y2 = [int(round(v)) for v in d["box"]]
    x1, y1 = max(x1, 0), max(y1, 0); x2, y2 = min(x2, img.shape[1]), min(y2, img.shape[0])
    out = {"full": img[y1:y2, x1:x2] if (y2 - y1 >= 32 and x2 - x1 >= 12) else None, "torso": None, "legs": None}
    if "kxy" in d:
        k, c = np.array(d["kxy"]), np.array(d["kc"])
        if c[5] > .5 and c[6] > .5 and c[11] > .5 and c[12] > .5:
            sy, hy = int(min(k[5][1], k[6][1])), int(max(k[11][1], k[12][1]))
            if hy - sy >= 24 and out["full"] is not None:
                out["torso"] = img[max(sy, y1):min(hy, y2), x1:x2]
        if c[11] > .5 and c[12] > .5:
            hy = int(min(k[11][1], k[12][1]))
            if y2 - hy >= 32 and out["full"] is not None:
                out["legs"] = img[max(hy, y1):y2, x1:x2]
    for n in ("torso", "legs"):
        if out[n] is not None and (out[n].shape[0] < 16 or out[n].shape[1] < 12):
            out[n] = None
    return out


def embed(enc_name="ain"):
    f = CACHE / ("lock_bands_%s.npz" % enc_name)
    if f.exists():
        return dict(np.load(f))
    encode = load_encoder(enc_name); D = load_dets(); res = {}
    for part in ("full", "torso", "legs"):
        res[part] = np.zeros((len(D), 512), np.float32); res[part + "_ok"] = np.zeros(len(D), bool)
    byt = {}
    for i, d in enumerate(D):
        byt.setdefault(round(d["t"], 3), []).append(i)
    for part in ("full", "torso", "legs"):
        crops, idx = [], []
        for t, ii in byt.items():
            img = cv2.imread(str(RUN / "frames" / ("%.3f.jpg" % t)))
            for i in ii:
                c = bands(D[i], img)[part]
                if c is not None:
                    crops.append(c); idx.append(i)
        V = encode_batched(encode, crops)
        res[part][idx] = V; res[part + "_ok"][idx] = True
        print(part, len(idx), flush=True)
    np.savez(f, **res)
    return res


def auc(pos, neg):
    """P(score_pos > score_neg) over all pairs (ties 0.5)."""
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    s = np.concatenate([pos, neg]); r = s.argsort().argsort() + 1.0
    # average ranks for ties
    _, inv, cnt = np.unique(s, return_inverse=True, return_counts=True)
    csum = np.cumsum(cnt); avg = (csum - (cnt - 1) / 2.0)[inv]
    return float((avg[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2.0) / (len(pos) * len(neg)))


def boot_auc(pos, neg, n=1000):
    rng = np.random.RandomState(SEED); v = []
    for _ in range(n):
        v.append(auc(pos[rng.randint(0, len(pos), len(pos))], neg[rng.randint(0, len(neg), len(neg))]))
    return float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5))


def enrol_refs(D, E, n=60):
    """Reference(s) from the first n boxes of the first locked person (id 1, nobody else in view in that stretch): mean vector per part."""
    idx = [i for i, d in enumerate(D) if d["tid"] == 1][:n]
    ref = {}
    for p in ("full", "torso", "legs"):
        ii = [i for i in idx if E[p + "_ok"][i]]
        if ii:
            m = E[p][ii].mean(0); ref[p] = m / np.linalg.norm(m)
    return ref, idx


def cues(enc_name="ain"):
    D = load_dets(); E = embed(enc_name)
    ref, enrol = enrol_refs(D, E)
    t = np.array([d["t"] for d in D]); y = np.array([d["y"] for d in D])
    use = np.ones(len(D), bool); use[enrol] = False             # the enrolment boxes are not scored
    sc = {p: np.where(E[p + "_ok"], E[p] @ ref[p], np.nan) for p in ref}
    sc["parts_mean"] = np.nanmean(np.stack([sc["torso"], sc["legs"]]), 0) if True else None
    sc["full+parts"] = np.nanmean(np.stack([sc["full"], sc["torso"], sc["legs"]]), 0)
    out = {"n_boxes": len(D), "n_target": int(y.sum()), "n_distractor": int((1 - y).sum()), "enrol_boxes": len(enrol)}
    for half, sel in (("dev(t<45)", t < SPLIT_T), ("heldout(t>=45)", t >= SPLIT_T), ("all", np.ones(len(D), bool))):
        for cue, s in sc.items():
            m = use & sel & np.isfinite(s)
            pos, neg = s[m & (y == 1)], s[m & (y == 0)]
            lo, hi = boot_auc(pos, neg) if len(pos) and len(neg) else (float("nan"),) * 2
            out["%s|%s" % (half, cue)] = dict(auc=auc(pos, neg), lo=lo, hi=hi, n_target=int(len(pos)), n_distractor=int(len(neg)),
                                              target_median=float(np.median(pos)) if len(pos) else None, distractor_median=float(np.median(neg)) if len(neg) else None,
                                              distractor_max=float(neg.max()) if len(neg) else None)
            print("%-16s %-11s AUC %.3f [%.3f-%.3f]  n %d/%d  med %.2f/%.2f  maxdistr %.2f" % (half, cue, out["%s|%s" % (half, cue)]["auc"], lo, hi, len(pos), len(neg),
                  np.median(pos) if len(pos) else np.nan, np.median(neg) if len(neg) else np.nan, neg.max() if len(neg) else np.nan), flush=True)
    return out


if __name__ == "__main__":
    st = sys.argv[1] if len(sys.argv) > 1 else "cues"
    enc = sys.argv[2] if len(sys.argv) > 2 else "ain"
    if st == "embed":
        embed(enc)
    elif st == "cues":
        json.dump(cues(enc), open("reports/DoanQuocKien/week-11/ident_r/lock_cues_%s.json" % enc, "w"), indent=1)


# ---------------------------------------------------------------- lock replay (angle 2): a small simulator of the lock-change rules on the logged tracks
def frames(D):
    """per frame (all 1789 log rows): (t, [(tid, box, index into D)]); frames with no track are kept (nothing to lock)."""
    import csv
    ts = [float(r["t"]) for r in csv.DictReader(open(RUN / "log.csv"))]
    byt = {}
    for i, d in enumerate(D):
        byt.setdefault(round(d["t"], 3), []).append((d["tid"], d["box"], i))
    return [(t, byt.get(round(t, 3), [])) for t in ts]


def iou_box(a, b):
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]); i = max(0, x2 - x1) * max(0, y2 - y1)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def cover(big, small):
    """fraction of `small` inside `big`"""
    x1, y1, x2, y2 = max(big[0], small[0]), max(big[1], small[1]), min(big[2], small[2]), min(big[3], small[3])
    return max(0, x2 - x1) * max(0, y2 - y1) / ((small[2] - small[0]) * (small[3] - small[1]) + 1e-9)


def simulate(F, D, V, ref, rule, p=None, neg=False):
    """Lock-change simulator. Held id kept while visible (no veto), as the deployed code. A change happens (a) when the held id has been missing: a candidate near the last position
    (|dcx| <= 0.6 * 320 px, height ratio within 2) may be taken, (b) when nothing is held: any candidate. `rule(cands, ctx)` picks one candidate or None.
    ctx: cos (per tid, current frame), pool (per tid, mean cos over the last k boxes of that id), other (per tid cos to the online negative reference or None), prev_boxes, target_prev_box, sole."""
    p = p or {}
    T, last_t, last_box, out = None, -1e9, None, []
    hist, prev, negs = {}, {}, []
    for t, trs in F:
        cos = {tid: float(np.max(V[i] @ ref.T)) for tid, b, i in trs}
        for tid, c in cos.items():
            hist.setdefault(tid, []).append(c)
        ctx = dict(cos=cos, pool={tid: float(np.mean(hist[tid][-p.get("k", 10):])) for tid in cos}, prev=prev, tbox=last_box, trs=trs, t=t, nref=None)
        if neg and len(negs) >= 5:
            m = np.mean(negs, 0); ctx["nref"] = m / np.linalg.norm(m)
            ctx["nsc"] = {tid: float(V[i] @ ctx["nref"]) for tid, b, i in trs}
        ids = {tid: b for tid, b, i in trs}
        chosen = None
        if T is not None and T in ids:
            chosen = T
        else:
            if T is not None and t - last_t > 3.0:
                T = None
            if trs:
                if T is not None and last_box is not None:
                    lc = (last_box[0] + last_box[2]) / 2; lh = last_box[3] - last_box[1]
                    cands = [(tid, b, i) for tid, b, i in trs if abs((b[0] + b[2]) / 2 - lc) <= 192 and 0.5 <= (b[3] - b[1]) / max(lh, 1) <= 2.0]
                else:
                    cands = list(trs)
                chosen = rule(cands, ctx, p, T is None)
        if chosen is not None:
            T, last_t, last_box = chosen, t, ids[chosen]
            # online negative reference: other boxes in view that do not touch the held box while it is held and uncontested
            if neg:
                for tid, b, i in trs:
                    if tid != chosen and iou_box(b, ids[chosen]) == 0.0 and cos[tid] < 0.7:
                        negs.append(V[i])
                negs = negs[-200:]
        out.append(chosen)
        prev = {tid: b for tid, b, i in trs}
        prev["_T"] = ids.get(T)
    return out


def r0_geo(cands, ctx, p, fresh):
    """deployed geometry rule: the only person in view (re-acquire) / the largest box (nothing held)."""
    trs = ctx["trs"]
    if fresh:
        return max(cands, key=lambda c: (c[1][3] - c[1][1]) * (c[1][2] - c[1][0]))[0] if cands else None
    return cands[0][0] if len(trs) == 1 and len(cands) == 1 else None


def make_gate(thr, margin, use_pool=False, merged_guard=False, nref_w=0.0):
    """appearance rule (deployed gate when use_pool=False, nref_w=0, merged_guard=False): the candidate needs cos >= thr and a margin over every other VISIBLE person; geometry as r0
    (sole person for re-acquire is NOT required: the margin takes over); fresh lock = best score."""
    def rule(cands, ctx, p, fresh):
        trs = ctx["trs"]
        if not cands:
            return None
        sc = ctx["pool"] if use_pool else ctx["cos"]
        def s(tid):
            v = sc[tid]
            return v - nref_w * (float(ctx.get("nsc", {}).get(tid, 0.0)))
        best = max(cands, key=lambda c: s(c[0]))
        tid, b, i = best
        others = [s(o[0]) for o in trs if o[0] != tid]
        if merged_guard and ctx["prev"]:
            pb = [v for k, v in ctx["prev"].items() if k != "_T" and v is not None]
            tb = ctx["prev"].get("_T") or ctx["tbox"]
            if tb is not None and cover(b, tb) > 0.7 and any(cover(b, q) > 0.7 for q in pb if q is not tb and iou_box(q, tb) > 0):
                return None
        if s(tid) >= thr and all(s(tid) - o >= margin for o in others):
            return tid
        return None
    return rule


def score_seq(F, D, seq, lo=-1e9, hi=1e9):
    """locked fraction, wrong-person fraction of locked frames, identity switches (a switch = the label of the locked box changes between two consecutive LOCKED frames, unlocked gaps skipped,
    both transitions of a wrong-person episode count) and switches per minute, over the frames with lo <= t < hi."""
    sel = [(t, trs, c) for (t, trs), c in zip(F, seq) if lo <= t < hi]
    lab = [None if c is None else next(D[i]["y"] for tid, b, i in trs if tid == c) for t, trs, c in sel]
    locked = [l for l in lab if l is not None]
    sw = sum(1 for a, b in zip(locked, locked[1:]) if a != b)
    secs = sel[-1][0] - sel[0][0] if len(sel) > 1 else 1.0
    return dict(locked=round(len(locked) / max(len(sel), 1), 3), wrong=round(sum(1 for l in locked if l == 0) / max(len(locked), 1), 3), switches=sw, per_min=round(sw * 60.0 / secs, 2), secs=round(secs, 1))


def lock_cli(enrol_n=10):
    import csv
    D = load_dets(); E = embed("ain"); F = frames(D); ref, enrol = enrol_refs(D, E, enrol_n); V = E["full"]; r = ref["full"]
    live = [int(x["track_id"]) if x["track_id"] else None for x in csv.DictReader(open(RUN / "log.csv"))]
    res = {}
    def rec(name, seq):
        res[name] = dict(dev=score_seq(F, D, seq, -1e9, SPLIT_T), held=score_seq(F, D, seq, SPLIT_T, 1e9), all=score_seq(F, D, seq))
    rec("live", live); rec("R0_geometry", simulate(F, D, V, r, r0_geo))
    grid = []
    for thr in (0.5, 0.55, 0.6, 0.65):
        for mg in (0.0, 0.05, 0.1):
            for pool in (False, True):
                for guard in (False, True):
                    for neg in (False, True):
                        name = "gate thr%.2f m%.2f pool%d guard%d neg%d" % (thr, mg, pool, guard, neg)
                        seq = simulate(F, D, V, r, make_gate(thr, mg, pool, guard, 1.0 if neg else 0.0), {"k": 10}, neg=neg)
                        rec(name, seq); grid.append(name)
    def key(name, half):                                    # lower is better: switches, then wrong fraction, then unlocked fraction
        d = res[name][half]; return (d["switches"], d["wrong"], 1 - d["locked"])
    out = {"results": res, "enrol_boxes": enrol_n}
    for a, b in (("dev", "held"), ("held", "dev")):
        ok = [n for n in grid if res[n][a]["locked"] >= 0.90] or grid          # a priori constraint: a lock rule that rarely locks is useless
        pick = min(ok, key=lambda n: key(n, a))
        out["choose_on_%s" % a] = dict(chosen=pick, on_choice_half=res[pick][a], on_other_half=res[pick][b])
        print("chosen on", a, pick, res[pick][a], "->", b, res[pick][b])
    for n in ("live", "R0_geometry", "gate thr0.65 m0.05 pool0 guard0 neg0", "gate thr0.50 m0.05 pool0 guard1 neg0", "gate thr0.50 m0.10 pool1 guard1 neg0"):
        print(n, res[n]["dev"], res[n]["held"], res[n]["all"])
    json.dump(out, open("reports/DoanQuocKien/week-11/ident_r/lock_rules_e%d.json" % enrol_n, "w"), indent=1)


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "lock":
    lock_cli(int(sys.argv[2]) if len(sys.argv) > 2 else 10)


# ---------------------------------------------------------------- multi-prototype robot-view enrolment (angle 1 on the robot enrolment crops)
def proto_refs(enc_name="ain", n=60):
    """Prototype per synthetic op from the first n enrolment boxes of the first locked person (cached): plain mean, then one mean per op in OPS plus two close-up crops."""
    f = CACHE / ("lock_protos_%s_%d.npz" % (enc_name, n))
    if f.exists():
        return dict(np.load(f))
    from tools.ident_r_synth import OPS, part
    encode = load_encoder(enc_name); D = load_dets(); rng = np.random.RandomState(SEED)
    idx = [i for i, d in enumerate(D) if d["tid"] == 1][:n]
    crops = []
    for i in idx:
        img = cv2.imread(str(RUN / "frames" / ("%.3f.jpg" % D[i]["t"]))); c = bands(D[i], img)["full"]
        if c is not None:
            crops.append(c)
    ops = dict(OPS); ops["legs"] = lambda c, r: [part(c, 0.45, 1.0), part(c, 0.25, 0.8)]; ops["upper"] = lambda c, r: [part(c, 0.0, 0.5)]
    out = {"plain": encode_batched(encode, crops)}
    for name, fn in ops.items():
        aug = [a for c in crops for a in fn(c, rng)]
        out[name] = encode_batched(encode, aug)
    res = {}
    for k, v in out.items():
        m = v.mean(0); res[k] = m / np.linalg.norm(m)
    np.savez(f, **res)
    return res


def protos_cli(enc_name="ain"):
    D = load_dets(); E = embed(enc_name); V = E["full"]; F = frames(D); P = proto_refs(enc_name)
    t = np.array([d["t"] for d in D]); y = np.array([d["y"] for d in D]); enrol = [i for i, d in enumerate(D) if d["tid"] == 1][:60]
    use = np.ones(len(D), bool); use[enrol] = False
    sets = {"plain": ["plain"], "plain+legs": ["plain", "legs"], "plain+far": ["plain", "far"], "plain+key": ["plain", "key"], "plain+dark": ["plain", "dark"], "plain+cut": ["plain", "cut"],
            "plain+legs+far": ["plain", "legs", "far"], "all": [k for k in P]}
    out = {}
    for name, ks in sets.items():
        M = np.stack([P[k] for k in ks]); s = (V @ M.T).max(1)
        row = {}
        for half, sel in (("dev", t < SPLIT_T), ("held", t >= SPLIT_T)):
            m = use & sel; pos, neg = s[m & (y == 1)], s[m & (y == 0)]
            row[half] = dict(auc=round(auc(pos, neg), 3), n=[int(len(pos)), int(len(neg))], target_p5=round(float(np.percentile(pos, 5)), 3), distractor_max=round(float(neg.max()), 3), distractor_p95=round(float(np.percentile(neg, 95)), 3))
        # lock replay at the deployed gate (0.65, 0.05) and at 0.60 with the multi-prototype score (cos = max over prototypes)
        for thr in (0.60, 0.65):
            Vp = V; seq = simulate(F, D, V, M, make_gate(thr, 0.05), {"k": 10})
            row["gate%.2f" % thr] = dict(dev=score_seq(F, D, seq, -1e9, SPLIT_T), held=score_seq(F, D, seq, SPLIT_T, 1e9))
        out[name] = row
        print(name, row["dev"], row["held"], row["gate0.65"]["held"], row["gate0.60"]["held"], flush=True)
    json.dump(out, open("reports/DoanQuocKien/week-11/ident_r/lock_protos_%s.json" % enc_name, "w"), indent=1)


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "protos":
    protos_cli(sys.argv[2] if len(sys.argv) > 2 else "ain")
