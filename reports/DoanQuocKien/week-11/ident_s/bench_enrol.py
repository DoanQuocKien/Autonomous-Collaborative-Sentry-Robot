"""Agent S: enrolment-domain trick on PUBLIC pairs (no training). Image 1 = enrolment photo (clean), image 2 = probe shrunk to NxN.
Template variants: clean only | mean of embeddings of {clean, 28, 20, 14 px down-up copies} | probe-matched copy only (oracle resolution).
Run: python reports/DoanQuocKien/week-11/ident_s/bench_enrol.py [--models a,b]"""
import argparse, json, os, sys
import numpy as np
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from bench_face import down, kfold_acc, tar_far, load_bin  # noqa: E402
from tools.ident_models import load

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--models", default="adaface_ir50,buffalo_s,edgeface_s"); ap.add_argument("--n", type=int, default=2000)
    a = ap.parse_args()
    imgs, same = load_bin("lfw"); sel = np.sort(np.random.RandomState(0).choice(len(same), a.n, replace=False))
    A = [imgs[2 * i] for i in sel]; B = [imgs[2 * i + 1] for i in sel]; same = same[sel]
    out = {}
    for m in a.models.split(","):
        enc = load(m); r = {}
        copies = {n: enc(A if n == 112 else [down(x, n) for x in A], flip=True) for n in (112, 28, 20, 14)}
        for pn in (28, 20, 14):
            eb = enc([down(x, pn) for x in B], flip=True)
            mix = copies[112] + copies[28] + copies[20] + copies[14]; mix /= np.linalg.norm(mix, axis=1, keepdims=True)
            for lab, ea in (("clean", copies[112]), ("mix4", mix), ("matched", copies[pn])):
                s = (ea * eb).sum(1); r["probe%d:%s" % (pn, lab)] = {"acc": round(kfold_acc(s, same), 4), "tar@1%": round(tar_far(s, same), 4)}
        out[m] = r; print(m, json.dumps(r), flush=True)
        json.dump(out, open(os.path.join(os.path.dirname(__file__), "enrol_bench.json"), "w"), indent=1)
        del enc
        import torch; torch.cuda.empty_cache()
