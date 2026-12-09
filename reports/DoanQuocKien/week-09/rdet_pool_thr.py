"""Distance-dependent lock threshold from a LARGE public impostor pool (Market-1501 test + MSMT17 test strangers), independent of the three of us.
Each pool crop is shrunk to the person-box height seen at each tape mark (mean hold-box heights of the 12-05 runs) when it is taller than that, JPEG q60 (the robot stream), then embedded
with the deployed encoder and scored against each team gallery (max cosine). Threshold(mark, person) = 99th percentile of the pool scores. The three-person recordings are then the TEST:
own TAR and the real teammate FAR at those thresholds. Emulation severity is an assumption (no upward tilt, no fisheye, native crop height <= 256 px caps the near marks).
PYTHONPATH=. python reports/DoanQuocKien/week-09/rdet_pool_thr.py [N=1500]"""
import random, sys
from pathlib import Path
import cv2, numpy as np
from sentry.perception.reid import OSNetEncoder
N = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8); H = dict(zip(MARKS, (308, 235, 191, 160, 135, 119, 106))); P = ("dqk", "kr", "hnhl"); RUNS = {"dqk": "dqk_1", "kr": "kr_2", "hnhl": "hnhl_1"}
cache = Path("data/rdet/_pool_emb.npz")
if cache.exists(): pool = dict(np.load(cache))
else:
    rnd = random.Random(0)
    mk = Path("data/public/market1501/extracted/Market-1501-v15.09.15/bounding_box_test"); ms = Path("data/public/msmt17/extracted/MSMT17_V1/test")
    byid = {}
    for f in mk.glob("*.jpg"):
        if not f.name.startswith(("-1", "0000")): byid.setdefault("m" + f.name[:4], []).append(f)
    for d in ms.iterdir(): byid["s" + d.name] = sorted(d.glob("*.jpg"))
    files = [rnd.choice(v) for v in byid.values()]; rnd.shuffle(files); files = files[:N]
    imgs = [cv2.imread(str(f)) for f in files]; enc = OSNetEncoder.from_config(); pool = {}
    for m in MARKS:
        crops = []
        for im in imgs:
            if im.shape[0] > H[m]: im = cv2.resize(im, (max(8, int(im.shape[1] * H[m] / im.shape[0])), H[m]), interpolation=cv2.INTER_AREA)
            crops.append(cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], 1))
        pool[str(m)] = np.concatenate([enc.encode(crops[i:i + 64]) for i in range(0, len(crops), 64)])
    np.savez(cache, **pool)
print("pool crops per mark: %d (native height median %s px)" % (len(pool[str(MARKS[0])]), "see script"))
Z = {g: np.load("data/rdet/_emb_%s.npz" % v) for g, v in RUNS.items()}
thr_pool = {g: {m: np.percentile((pool[str(m)] @ Z[g]["gal"].T).max(1), 99) for m in MARKS} for g in P}
sc = {(g, f): {m: (Z[f]["emb"][(Z[f]["mark"] == m) & Z[f]["ok"]] @ Z[g]["gal"].T).max(1) for m in MARKS} for g in P for f in P}
print("\nthreshold from the public pool (99th pct), per gallery person:")
for g in P: print("  %-5s %s" % (g, " ".join("%.2f" % thr_pool[g][m] for m in MARKS)))
print("team impostors, per-mark 99th pct (pooled over pairs): " + " ".join("%.2f" % np.percentile(np.concatenate([sc[(g, f)][m] for g in P for f in P if g != f]), 99) for m in MARKS))
print("\nTEST on the real recordings at the pool thresholds:   marks " + " ".join("%4.1f" % m for m in MARKS))
for g in P:
    tar = [np.mean(sc[(g, g)][m] >= thr_pool[g][m]) for m in MARKS]; far = [np.mean(np.concatenate([sc[(g, f)][m] for f in P if f != g]) >= thr_pool[g][m]) for m in MARKS]
    r = None
    for m, t in zip(MARKS, tar):
        if t >= 0.9: r = m
        else: break
    print("  %-5s r_det %s | own TAR %s | teammate FAR %s" % (g, "-" if r is None else "%.1f" % r, " ".join("%4.0f" % (100 * t) for t in tar), " ".join("%4.1f" % (100 * f) for f in far)))
print("\nsingle global threshold = max over marks of the pool threshold (pool FAR <= 1 %% at every mark):")
for g in P:
    t = max(thr_pool[g].values()); tar = [np.mean(sc[(g, g)][m] >= t) for m in MARKS]; far = np.mean(np.concatenate([sc[(g, f)][m] for f in P if f != g for m in MARKS]) >= t)
    print("  %-5s thr %.3f | own TAR %s | teammate FAR %.1f %%" % (g, t, " ".join("%4.0f" % (100 * v) for v in tar), 100 * far))
