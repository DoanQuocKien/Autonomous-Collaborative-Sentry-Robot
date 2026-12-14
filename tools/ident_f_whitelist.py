"""Agent F: deployed webcam whitelists (data/whitelist, data/whitelist_1116: 3-5 mbf vectors per person) scored on the 12-05 door walk-ins, fixed thresholds (no tuning)."""
import json, glob
from tools.ident_f_common import *
items, rec, stats, emb = load("s640"); best = best_faces(rec, 0.5); FR = frames(items, "d05"); out = {}
idx = [best.get(f["key"]) for f in FR]; v = np.array([i is not None for i in idx]); X = np.stack([emb["mbf"][i] if i is not None else np.zeros(512) for i in idx]); pid = np.array([PEOPLE.index(f["pid"]) for f in FR])
for d in ("data/whitelist", "data/whitelist_1116"):
    G = {}
    for p in PEOPLE:
        f = os.path.join(os.path.dirname(OUT) if False else os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."), d, p + ".npz")
        e = np.load(f, allow_pickle=False); k = e.files[0]; G[p] = e[k] / np.linalg.norm(e[k], axis=1, keepdims=True)
    S = np.stack([(X @ G[p].T).max(1) for p in PEOPLE], 1); g = S[np.arange(len(FR)), pid]; im = np.ones_like(S, bool); im[np.arange(len(FR)), pid] = False
    r = {"n_vectors": {p: int(len(G[p])) for p in PEOPLE}}
    for t in (0.38, 0.45):
        k = int(((g >= t) & v).sum()); fa = int(((S >= t) & im & v[:, None]).sum()); r["thr%.2f" % t] = dict(tar_inview=[k, int(v.sum()), round(k / v.sum(), 4), wilson(k, int(v.sum()))], tar_all=round(k / len(FR), 4), far_pairs=[fa, int(2 * v.sum())])
    out[d] = r; print(d, json.dumps(r))
json.dump(out, open(os.path.join(REP, "results_whitelist.json"), "w"), indent=1)
