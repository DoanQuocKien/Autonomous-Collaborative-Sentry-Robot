"""Distance-dependent threshold: per-mark 99th percentile of impostor scores (different people, same day) instead of one global value.
Pooled = all 6 impostor pairs; held-out = for target g only the pairs that do not involve g (2 pairs), the honest version. Gallery plain or far-view augmented (rdet_galaug.py cache).
PYTHONPATH=. python reports/DoanQuocKien/week-09/rdet_thr_by_mark.py"""
import numpy as np
RUNS = {"dqk": "dqk_1", "kr": "kr_2", "hnhl": "hnhl_1"}; P = tuple(RUNS); MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
Z = {g: np.load("data/rdet/_emb_%s.npz" % v) for g, v in RUNS.items()}; A = {g: np.load("data/rdet/_gal_aug_%s.npz" % v) for g, v in RUNS.items()}
for aug in (False, True):
    gal = {g: np.concatenate([Z[g]["gal"]] + ([A[g][k] for k in A[g].files] if aug else [])) for g in P}
    sc = {(g, f): {m: (Z[f]["emb"][(Z[f]["mark"] == m) & Z[f]["ok"]] @ gal[g].T).max(1) for m in MARKS} for g in P for f in P}
    print("\ngallery %s" % ("1.0 + scales 0.7/0.5/0.35" if aug else "plain"))
    for mode in ("pooled", "held-out"):
        print(" thresholds per mark, %s:" % mode, end=" ")
        rows = []
        for g in P:
            pairs = [(a, b) for a in P for b in P if a != b and (mode == "pooled" or g not in (a, b))]
            thr = {m: np.percentile(np.concatenate([sc[p][m] for p in pairs]), 99) for m in MARKS}
            tar = [np.mean(sc[(g, g)][m] >= thr[m]) for m in MARKS]
            far = [np.mean(np.concatenate([sc[(g, f)][m] for f in P if f != g]) >= thr[m]) for m in MARKS]   # target's gallery vs the others: actual FAR at this threshold
            r = None
            for m, t in zip(MARKS, tar):
                if t >= 0.9: r = m
                else: break
            rows.append((g, thr, tar, far, r))
        print(" ".join("%.2f" % rows[0][1][m] for m in MARKS), "(dqk; others similar)" if mode == "pooled" else "(thresholds from the other two people, per target)")
        for g, thr, tar, far, r in rows:
            print("   %-5s r_det %s | TAR %s | FAR %s" % (g, "-" if r is None else "%.1f" % r, " ".join("%3.0f" % (100 * t) for t in tar), " ".join("%4.1f" % (100 * f) for f in far)))
