"""Cross-day face check: enrol from the 2026-11-14 door session (data/door_recog/door_1114, ESP32), test on the 2026-12-05 door walk-ins
(data/d3b_1205 esp32 frames inside the '<NAME> s1 door' segments). Same camera, 3 weeks apart, different lighting/pose/clothes; faces only.
Models: buffalo_s (deployed), AdaFace IR50. Detector/aligner: buffalo_s for all. TAR counts frames with no face found as misses.
Run: PYTHONPATH=. python reports/DoanQuocKien/week-10/face_crossday.py [--enrol 5] [--seed 0]"""
import argparse, glob, json, os, sys
import numpy as np, cv2, torch
sys.path.insert(0, os.path.dirname(__file__))
from face_lfw_check import load_cvl, embed_cvl, ROOT
from face_door_check import crops_and_emb, PEOPLE

ap = argparse.ArgumentParser(); ap.add_argument("--enrol", type=int, default=5); ap.add_argument("--seed", type=int, default=0); a = ap.parse_args()
np.random.seed(a.seed); torch.manual_seed(a.seed)
from insightface.app import FaceAnalysis
app = FaceAnalysis(name="buffalo_s", allowed_modules=["detection", "recognition"], providers=["CUDAExecutionProvider", "CPUExecutionProvider"]); app.prepare(ctx_id=0, det_size=(640, 640))
ir50 = load_cvl("adaface_ir50_wf4m")

def embs(files):
    ce = crops_and_emb(app, files); ok = [i for i, (c, _) in enumerate(ce) if c is not None]
    return ok, {"buffalo_s": np.stack([ce[i][1] for i in ok]) if ok else np.zeros((0, 512)), "ir50": embed_cvl(ir50, [ce[i][0] for i in ok]) if ok else np.zeros((0, 512))}

gal = {}
for p in PEOPLE:
    files = sorted(glob.glob(os.path.join(ROOT, "data/door_recog/door_1114", p, "1.8_straight_*.jpg")))
    pick = [files[i] for i in np.linspace(0, len(files) - 1, a.enrol).astype(int)]
    ok, e = embs(pick); gal[p] = e
    print("enrol", p, len(ok), "/", len(pick), flush=True)
d3 = os.path.join(ROOT, "data/d3b_1205"); meta = [json.loads(l) for l in open(os.path.join(d3, "esp32_meta.jsonl"))]; seg = {}
for l in open(os.path.join(d3, "segments.csv")):
    t, k, lab = l.strip().split(",", 2)
    if lab.endswith(" s1 door"): seg.setdefault(lab.split()[0], {})[k] = float(t)
test = {}; found = {}
for p in PEOPLE:
    s = seg[p]; files = [os.path.join(d3, "esp32", m["file"]) for m in meta if s["start"] <= m["t_local"] <= s["end"]]
    ok, e = embs(files); test[p] = e; found[p] = (len(ok), len(files)); print("test", p, found[p], flush=True)
res = {"enrol_frames": a.enrol, "face_found": {p: found[p] for p in PEOPLE}}
for mk in ("buffalo_s", "ir50"):
    gen, imp = [], []
    for p in PEOPLE:
        for q in PEOPLE:
            sc = (test[p][mk] @ gal[q][mk].T).max(1) if len(test[p][mk]) else np.array([])
            (gen if p == q else imp).extend(sc.tolist())
    gen, imp = np.array(gen), np.array(imp); n_tot = sum(v[1] for v in found.values())
    thr = {"fixed_0.45": 0.45, "fixed_0.38": 0.38, "far0": float(imp.max()) + 1e-6, "far1": float(np.quantile(imp, 0.99))}
    r = {"n_gen": len(gen), "n_imp": len(imp), "median_gen": float(np.median(gen)), "median_imp": float(np.median(imp)), "max_imp": float(imp.max()),
         "auc": float(np.mean(gen[:, None] > imp[None, ::max(1, len(imp) // 500)]))}
    for k, t in thr.items():
        r["tar_" + k] = float((gen >= t).sum() / n_tot); r["thr_" + k] = t
        r["far_" + k] = float((imp >= t).mean())
    res[mk] = r; print(mk, json.dumps(r), flush=True)
json.dump(res, open(os.path.join(os.path.dirname(__file__), "face_crossday.json"), "w"), indent=1)
