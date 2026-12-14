"""Agent S: body re-ID encoders on PUBLIC sets with a robot-like probe degradation (no private data).
Market-1501 (standard protocol: same pid+cam and junk removed; images are natively 128x64 H x W) and PRCC test (gallery cam A, query cam C = clothes
change, cam B = same clothes; 71 ids, identity-level protocol like Market, no cam rule).
Probe conditions (queries only, gallery stays clean like a door enrolment): native; h64 and h32 (shrunk to Hx(H/2) with INTER_AREA, the encoder upsizes
back to 256x128); low60 (bottom 60 % of the box, the upward-looking camera sees legs/torso, then native height); low60+h64.
Metrics: rank-1 and mAP. flip=True averages the embedding of the crop and its mirror (probe-time TTA).
Run: python reports/DoanQuocKien/week-11/ident_s/bench_body.py [--models a,b] [--sets market,prcc]
"""
import argparse, glob, json, os, re, sys, time
import numpy as np, cv2
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from tools.ident_models import load, BODY
MK = os.path.join(ROOT, "data/public/market1501/extracted/Market-1501-v15.09.15")
PR = os.path.join(ROOT, "data/public/clothes_change/prcc/prcc/rgb/test")

def degrade(img, cond):
    h, w = img.shape[:2]
    if "low60" in cond:
        img = img[int(round(0.4 * h)):]
        h = img.shape[0]
    t = {"h64": 64, "h32": 32}.get(cond.split("+")[-1])
    if t:
        img = cv2.resize(img, (max(2, t // 2), t), interpolation=cv2.INTER_AREA)
    return img

def read(paths):
    return [cv2.imread(p) for p in paths]

def market():
    def lst(d):
        fs = sorted(glob.glob(os.path.join(MK, d, "*.jpg")))
        pid = np.array([int(os.path.basename(f).split("_")[0]) for f in fs]); cam = np.array([int(re.search(r"_c(\d)", f).group(1)) for f in fs])
        return fs, pid, cam
    return lst("query"), lst("bounding_box_test")

def prcc(qcam):
    def lst(c):
        fs = sorted(glob.glob(os.path.join(PR, c, "*", "*.jpg")))
        return fs, np.array([int(f.replace("\\", "/").split("/")[-2]) for f in fs]), np.zeros(len(fs), int)
    return lst(qcam), lst("A")

def evaluate(qe, qpid, qcam, ge, gpid, gcam, use_cam):
    sim = qe @ ge.T; r1 = []; ap = []
    for i in range(len(qe)):
        ok = gpid != -1
        if use_cam: ok = ok & ~((gpid == qpid[i]) & (gcam == qcam[i]))
        s = sim[i][ok]; match = (gpid[ok] == qpid[i])[np.argsort(-s)]
        if not match.any(): continue
        r1.append(match[0]); hits = np.cumsum(match); ap.append(((hits / (np.arange(len(match)) + 1))[match]).mean())
    return round(float(np.mean(r1)), 4), round(float(np.mean(ap)), 4)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--models", default=",".join(BODY)); ap.add_argument("--sets", default="market,prcc_C,prcc_B")
    a = ap.parse_args()
    conds = ["native", "h64", "h32", "low60", "low60+h64"]
    path = os.path.join(os.path.dirname(__file__), "body_bench.json")
    out = json.load(open(path)) if os.path.exists(path) else {}
    sets = {}
    for s in a.sets.split(","):
        (qf, qp, qc), (gf, gp, gc) = market() if s == "market" else prcc(s.split("_")[1])
        sets[s] = (qf, qp, qc, gf, gp, gc)
    imgs = {s: (read(v[0]), read(v[3])) for s, v in sets.items()}
    for m in a.models.split(","):
        t0 = time.time(); enc = load(m); out.setdefault(m, {})
        for s, (qf, qp, qc, gf, gp, gc) in sets.items():
            Q, G = imgs[s]
            ge = {fl: enc(G, flip=fl) for fl in (False, True)}
            for cond in conds:
                Qd = [degrade(x, cond) for x in Q]
                r = {}
                for fl in (False, True):
                    r["flip" if fl else "plain"] = evaluate(enc(Qd, flip=fl), qp, qc, ge[fl], gp, gc, s == "market")
                out[m][s + ":" + cond] = r; print(m, s, cond, r, flush=True)
        out[m]["_sec"] = round(time.time() - t0); json.dump(out, open(path, "w"), indent=1)
        del enc
        import torch; torch.cuda.empty_cache()
