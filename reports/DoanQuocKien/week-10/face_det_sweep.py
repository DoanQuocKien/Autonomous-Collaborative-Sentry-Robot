"""Why are 11 % of the 12-05 door walk-in frames faceless? Sweep the buffalo_s detector (det_thresh, det_size, 2x upscale) on the same
walk-in frames and gallery as face_crossday.py; report found rate and TAR (buffalo_s, threshold 0.45, FAR on the impostor frames).
Run: PYTHONPATH=. python reports/DoanQuocKien/week-10/face_det_sweep.py"""
import glob, json, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(__file__))
from face_lfw_check import ROOT
PEOPLE = ["DQK", "HNHL", "KR"]
from insightface.app import FaceAnalysis
from insightface.utils import face_align

def make(size, thr):
    a = FaceAnalysis(name="buffalo_s", allowed_modules=["detection", "recognition"], providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    a.prepare(ctx_id=0, det_size=(size, size), det_thresh=thr); return a

def emb(app, im, up=1.0):
    if up != 1.0: im = cv2.resize(im, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
    fs = app.get(im)
    return max(fs, key=lambda r: (r.bbox[2] - r.bbox[0]) * (r.bbox[3] - r.bbox[1])).normed_embedding if fs else None

base = make(640, 0.5)
gal = {}
for p in PEOPLE:
    fl = sorted(glob.glob(os.path.join(ROOT, "data/door_recog/door_1114", p, "1.8_straight_*.jpg")))
    gal[p] = np.stack([emb(base, cv2.imread(fl[i])) for i in np.linspace(0, len(fl) - 1, 5).astype(int)])
d3 = os.path.join(ROOT, "data/d3b_1205"); meta = [json.loads(l) for l in open(os.path.join(d3, "esp32_meta.jsonl"))]; seg = {}
for l in open(os.path.join(d3, "segments.csv")):
    t, k, lab = l.strip().split(",", 2)
    if lab.endswith(" s1 door"): seg.setdefault(lab.split()[0], {})[k] = float(t)
frames = {p: [cv2.imread(os.path.join(d3, "esp32", m["file"])) for m in meta if seg[p]["start"] <= m["t_local"] <= seg[p]["end"]] for p in PEOPLE}
n_tot = sum(len(v) for v in frames.values()); res = {}
for size, thr, up in ((640, 0.5, 1), (640, 0.3, 1), (640, 0.2, 1), (320, 0.5, 1), (960, 0.5, 1), (640, 0.5, 2), (640, 0.3, 2)):
    app = make(size, thr); gen, imp, found = [], [], 0
    for p in PEOPLE:
        for im in frames[p]:
            e = emb(app, im, up)
            if e is None: continue
            found += 1
            for q in PEOPLE: (gen if p == q else imp).append(float((gal[q] @ e).max()))
    gen, imp = np.array(gen), np.array(imp)
    r = dict(found=found, found_rate=round(found / n_tot, 3), tar_045=round(float((gen >= 0.45).sum() / n_tot), 3), far_045=round(float((imp >= 0.45).mean()), 4), max_imp=round(float(imp.max()), 3))
    res["det%d_thr%.1f_up%d" % (size, thr, up)] = r; print("det %d thr %.1f up %d" % (size, thr, up), r, flush=True)
json.dump(res, open(os.path.join(os.path.dirname(__file__), "face_det_sweep.json"), "w"), indent=1)
