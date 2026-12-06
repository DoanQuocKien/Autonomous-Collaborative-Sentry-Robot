"""Track pooling on the cached 12-05 r_det embeddings: mean of K consecutive frame embeddings (non-overlapping windows inside one mark), then max cosine to the gallery.
Threshold = 99th percentile of pooled impostor scores (different people, all marks). r_det rule as in rdet_cross.py. numpy only."""
import numpy as np
RUNS = {"dqk": "dqk_1", "kr": "kr_2", "hnhl": "hnhl_1"}; MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
Z = {k: np.load("data/rdet/_emb_%s.npz" % v) for k, v in RUNS.items()}
def pooled(g, f, K):
    out = {}
    for m in MARKS:
        E = Z[f]["emb"][(Z[f]["mark"] == m) & Z[f]["ok"]]
        n = len(E) // K
        P = E[:n * K].reshape(n, K, -1).mean(1) if n else np.zeros((0, E.shape[1]))
        P /= np.linalg.norm(P, axis=1, keepdims=True) + 1e-9
        out[m] = (P @ Z[g]["gal"].T).max(1)
    return out
print("K  thr(FAR1%%)  max_imp | r_det dqk kr hnhl | own TAR per mark (dqk / kr / hnhl)")
for K in (1, 4, 8, 16, 32):
    imp = np.concatenate([pooled(g, f, K)[m] for g in RUNS for f in RUNS if g != f for m in MARKS])
    thr = np.percentile(imp, 99); res, tars = [], []
    for g in RUNS:
        s = pooled(g, g, K); r = None
        for m in MARKS:
            if len(s[m]) >= 3 and np.mean(s[m] >= thr) >= 0.9: r = m
            else: break
        res.append("-" if r is None else "%.1f" % r); tars.append(" ".join("%3.0f" % (100 * np.mean(s[m] >= thr)) for m in MARKS))
    print("%2d  %.3f  %.3f | %s | %s" % (K, thr, imp.max(), " ".join(res), " / ".join(tars)))
