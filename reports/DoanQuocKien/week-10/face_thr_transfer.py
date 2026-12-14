"""Threshold chosen on day A, applied to day B (removes the in-sample optimism of face_crossday.py).
Day A = 2026-11-14 door session (thresholds from face_door_check.json: FAR 0 and FAR 1 % on its impostors). Day B = 2026-12-05 walk-ins,
gallery = 5 straight 1.8 m frames of day A. Reports TAR (all frames and frames with a face) and FAR at those thresholds.
Run: PYTHONPATH=. python reports/DoanQuocKien/week-10/face_thr_transfer.py"""
import glob, json, os, sys
import numpy as np, cv2, torch
sys.path.insert(0, os.path.dirname(__file__))
from face_lfw_check import load_cvl, embed_cvl, ROOT
from face_door_check import crops_and_emb, PEOPLE
from insightface.app import FaceAnalysis
app = FaceAnalysis(name="buffalo_s", allowed_modules=["detection", "recognition"], providers=["CUDAExecutionProvider", "CPUExecutionProvider"]); app.prepare(ctx_id=0, det_size=(640, 640))
ir50 = load_cvl("adaface_ir50_wf4m")
thr = json.load(open(os.path.join(os.path.dirname(__file__), "face_door_check.json")))["door_1114"]
def embs(files):
    ce = crops_and_emb(app, files); ok = [i for i, (c, _) in enumerate(ce) if c is not None]
    return len(files), {"buffalo_s": np.stack([ce[i][1] for i in ok]), "ir50": embed_cvl(ir50, [ce[i][0] for i in ok])}
gal = {}
for p in PEOPLE:
    fl = sorted(glob.glob(os.path.join(ROOT, "data/door_recog/door_1114", p, "1.8_straight_*.jpg")))
    gal[p] = embs([fl[i] for i in np.linspace(0, len(fl) - 1, 5).astype(int)])[1]
d3 = os.path.join(ROOT, "data/d3b_1205"); meta = [json.loads(l) for l in open(os.path.join(d3, "esp32_meta.jsonl"))]; seg = {}
for l in open(os.path.join(d3, "segments.csv")):
    t, k, lab = l.strip().split(",", 2)
    if lab.endswith(" s1 door"): seg.setdefault(lab.split()[0], {})[k] = float(t)
test, n_tot = {}, 0
for p in PEOPLE:
    n, e = embs([os.path.join(d3, "esp32", m["file"]) for m in meta if seg[p]["start"] <= m["t_local"] <= seg[p]["end"]]); test[p] = e; n_tot += n
res = {}
for mk in ("buffalo_s", "ir50"):
    gen, imp = [], []
    for p in PEOPLE:
        for q in PEOPLE: (gen if p == q else imp).extend((test[p][mk] @ gal[q][mk].T).max(1).tolist())
    gen, imp = np.array(gen), np.array(imp)
    for nm, t in (("far0_dayA", thr[mk]["thr_far0"]), ("far1_dayA", thr[mk]["thr_far1"])):
        res["%s|%s" % (mk, nm)] = dict(threshold=round(t, 3), tar_all_frames=round(float((gen >= t).sum() / n_tot), 3), tar_face_found=round(float((gen >= t).mean()), 3), far=round(float((imp >= t).mean()), 4), n_imp=len(imp))
        print(mk, nm, res["%s|%s" % (mk, nm)], flush=True)
json.dump(res, open(os.path.join(os.path.dirname(__file__), "face_thr_transfer.json"), "w"), indent=1)
