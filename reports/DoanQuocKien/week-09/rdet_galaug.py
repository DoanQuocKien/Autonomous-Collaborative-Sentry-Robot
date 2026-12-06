"""Far-view gallery augmentation: re-embed every 2nd ENROL frame after a down-up resample of the whole frame (scale s in SCALES: the person keeps its size in the
image but loses the detail a far person has), add those vectors to the gallery, and redo the r_det / impostor analysis on the cached HOLD embeddings.
PYTHONPATH=. python reports/DoanQuocKien/week-09/rdet_galaug.py"""
import csv, sys
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, "reports/DoanQuocKien/week-09")
from rdet_cross import RUNS, ROOT
from sentry.perception.reid import PersonReID
reid = PersonReID.from_config(); MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8); SCALES = (0.7, 0.5, 0.35); P = ("dqk", "kr", "hnhl")
def emb(img):
    pp = [p for p in reid(img, 0.0).people if p.embedding is not None]
    return max(pp, key=lambda p: (p.xyxy[2] - p.xyxy[0]) * (p.xyxy[3] - p.xyxy[1]), default=None)
aug = {}
for g in P:
    name = RUNS[g]; cache = ROOT / ("_gal_aug_%s.npz" % name)
    if cache.exists(): aug[g] = dict(np.load(cache)); continue
    rows = [r for r in csv.DictReader(open(ROOT / name / "frames.csv")) if r["phase"] == "ENROL"][::2]
    out = {str(s): [] for s in SCALES}
    for r in rows:
        img = cv2.imread(str(ROOT / name / "frames" / ("%06d.jpg" % int(r["frame"]))))
        for s in SCALES:
            small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
            p = emb(cv2.resize(small, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR))
            if p is not None: out[str(s)].append(p.embedding)
    aug[g] = {k: np.stack(v) for k, v in out.items()}; np.savez(cache, **aug[g])
Z = {g: np.load(ROOT / ("_emb_%s.npz" % RUNS[g])) for g in P}
def run(variant):
    gal = {g: np.concatenate([Z[g]["gal"]] + [aug[g][str(s)] for s in variant]) for g in P}
    sc = {(g, f): {m: (Z[f]["emb"][(Z[f]["mark"] == m) & Z[f]["ok"]] @ gal[g].T).max(1) for m in MARKS} for g in P for f in P}
    imp = np.concatenate([sc[(g, f)][m] for g in P for f in P if g != f for m in MARKS]); thr = np.percentile(imp, 99)
    res = []
    for g in P:
        r = None
        for m in MARKS:
            if np.mean(sc[(g, g)][m] >= thr) >= 0.9: r = m
            else: break
        res.append("-" if r is None else "%.1f" % r)
    tar = " / ".join(" ".join("%3.0f" % (100 * np.mean(sc[(g, g)][m] >= thr)) for m in MARKS) for g in P)
    return thr, imp.max(), res, tar
print("gallery scales      thr(FAR1%)  max_imp | r_det dqk kr hnhl | own TAR per mark (dqk / kr / hnhl)")
for v in ((), (0.7,), (0.5,), (0.7, 0.5), (0.7, 0.5, 0.35), (0.5, 0.35)):
    t, mx, res, tar = run(v); print("%-18s  %.3f  %.3f | %s | %s" % ("1.0 +" + str(v), t, mx, " ".join(res), tar))
