"""Agent S: face encoders on PUBLIC pair sets at degraded resolution (no private data).
sym = both images shrunk to NxN then back to 112 (area down, bilinear up); asym = only image 2 shrunk (clean enrolment vs far probe).
Metrics: 10-fold accuracy (threshold picked on 9 folds) and TAR at FAR 1 % (pooled). 2000 random pairs per set (seed 0).
Run: python reports/DoanQuocKien/week-11/ident_s/bench_face.py [--models a,b] [--n 3000]
"""
import argparse, json, os, sys, time
import numpy as np, cv2
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "reports/DoanQuocKien/week-10"))
from face_lfw_check import load_bin  # reuse the loader (LFW-style .bin and XQLFW shards)
from tools.ident_models import load, FACE

def down(img, n):
    return img if n >= 112 else cv2.resize(cv2.resize(img, (n, n), interpolation=cv2.INTER_AREA), (112, 112), interpolation=cv2.INTER_LINEAR)

def kfold_acc(sim, same, k=10):
    idx = np.arange(len(sim)); accs = []
    for f in range(k):
        te = (idx % k) == f
        ths = np.unique(sim[~te]); ths = ths[::max(1, len(ths) // 400)]
        best = ths[np.argmax([((sim[~te] >= t) == same[~te]).mean() for t in ths])]
        accs.append(((sim[te] >= best) == same[te]).mean())
    return float(np.mean(accs))

def tar_far(sim, same, far=0.01):
    thr = np.quantile(sim[~same], 1 - far)
    return float((sim[same] > thr).mean())

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--models", default="adaface_ir50,edgeface_s,buffalo_s,sface,buffalo_l,edgeface_xs,adaface_ir18"); ap.add_argument("--n", type=int, default=2000)
    a = ap.parse_args()
    conds = [("lfw", "clean", 112, 112), ("lfw", "sym28", 28, 28), ("lfw", "sym20", 20, 20), ("lfw", "sym14", 14, 14), ("lfw", "asym20", 112, 20), ("lfw", "asym14", 112, 14),
             ("cfp_fp", "clean", 112, 112), ("cfp_fp", "sym20", 20, 20), ("cfp_fp", "asym14", 112, 14), ("xqlfw", "clean", 112, 112)]
    data = {}
    for s in {c[0] for c in conds}:
        imgs, same = load_bin(s); rng = np.random.RandomState(0); sel = np.sort(rng.choice(len(same), min(a.n, len(same)), replace=False))
        data[s] = ([imgs[2 * i] for i in sel], [imgs[2 * i + 1] for i in sel], same[sel])
    out = {}
    path = os.path.join(os.path.dirname(__file__), "face_bench.json")
    if os.path.exists(path): out = json.load(open(path))
    for m in a.models.split(","):
        t0 = time.time(); enc = load(m); out.setdefault(m, {})
        for s, tag, da, db in conds:
            A, B, same = data[s]
            A2, B2 = [down(x, da) for x in A], [down(x, db) for x in B]
            ea, eb = enc(A2), enc(B2); fa, fb = enc(A2, flip=True), enc(B2, flip=True)
            r = {}
            for lab, (x, y) in (("plain", (ea, eb)), ("flip", (fa, fb))):
                sim = (x * y).sum(1); r[lab] = {"acc": round(kfold_acc(sim, same), 4), "tar@1%": round(tar_far(sim, same), 4)}
            if m.startswith("adaface"):  # norm-gated: drop the 30 % of pairs with the lowest min(feature norm)
                q = np.minimum(enc.norm(A2), enc.norm(B2)); keep = q >= np.quantile(q, 0.3); sim = (ea * eb).sum(1)
                r["gate70"] = {"acc": round(kfold_acc(sim[keep], same[keep]), 4), "tar@1%": round(tar_far(sim[keep], same[keep]), 4)}
            out[m][s + ":" + tag] = r
            print(m, s, tag, r["plain"], r["flip"], flush=True)
        out[m]["_sec"] = round(time.time() - t0)
        json.dump(out, open(path, "w"), indent=1)
        del enc
        import torch; torch.cuda.empty_cache()
