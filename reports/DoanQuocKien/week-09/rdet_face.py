"""Face recognition by distance on the 12-05 r_det frames (InsightFace buffalo_s, the project's FaceVerifier encoder): gallery = faces found in ENROL frames,
queries = faces in HOLD frames after the settle time (every 2nd frame). Per mark: detection rate, own / impostor cosine, and the cross-outfit check (dqk gallery vs r2_1 frames).
Faces stay in data/ (embeddings cached in data/rdet/_face_*.npz). PYTHONPATH=. python reports/DoanQuocKien/week-09/rdet_face.py"""
import csv
from pathlib import Path
import cv2, numpy as np
from sentry.perception.face import InsightFaceEncoder
ROOT = Path("data/rdet"); RUNS = {"dqk": "dqk_1", "kr": "kr_2", "hnhl": "hnhl_1", "dqk_old": "r2_1"}; P = ("dqk", "kr", "hnhl"); MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
enc = None
def faces(name):
    global enc
    cache = ROOT / ("_face_%s.npz" % name)
    if cache.exists(): z = np.load(cache); return z["gal"], z["emb"], z["mark"], z["frames"], z["height"], z["n"]
    enc = enc or InsightFaceEncoder(device="cuda")
    rows = list(csv.DictReader(open(ROOT / name / "frames.csv"))); start = {}
    for r in rows: start.setdefault((r["phase"], r["mark_m"]), float(r["t"]))
    def best(r):
        f = enc.extract(cv2.imread(str(ROOT / name / "frames" / ("%06d.jpg" % int(r["frame"])))))
        return max(f, key=lambda d: (d["bbox"][2] - d["bbox"][0]) * (d["bbox"][3] - d["bbox"][1]), default=None)
    gal = [d["embedding"] for r in [r for r in rows if r["phase"] == "ENROL"][::2] for d in [best(r)] if d and d["confidence"] >= 0.5]
    E, mk, fw, n = [], [], [], {m: 0 for m in MARKS}
    for r in rows[::2]:
        if r["phase"] == "HOLD" and float(r["t"]) - start[("HOLD", r["mark_m"])] >= 1.5:
            m = float(r["mark_m"]); n[m] += 1; d = best(r)
            if d and d["confidence"] >= 0.5: E.append(d["embedding"]); mk.append(m); fw.append(d["bbox"][3] - d["bbox"][1])
    out = dict(gal=np.stack(gal), emb=np.stack(E), mark=np.array(mk), frames=np.array([n[m] for m in MARKS]), height=np.array(fw), n=len(gal)); np.savez(cache, **out)
    return tuple(out[k] for k in ("gal", "emb", "mark", "frames", "height", "n"))
D = {k: faces(v) for k, v in RUNS.items()}
print("face gallery vectors:", {k: D[k][0].shape[0] for k in D})
for k in D:
    G, E, mk, fr, h, _ = D[k]
    print("%-8s detected/queried per mark: %s | median face height px: %s" % (k, " ".join("%d/%d" % ((mk == m).sum(), f) for m, f in zip(MARKS, fr)), " ".join("%3.0f" % (np.median(h[mk == m]) if (mk == m).any() else 0) for m in MARKS)))
def sim(g, f, m):
    E = D[f][1][D[f][2] == m]; return (E @ D[g][0].T).max(1) if len(E) and len(D[g][0]) else np.array([])
print("\nmedian cosine at each mark (marks %s)" % (MARKS,))
for g in P:
    print(" gallery %-5s own %s | impostors %s | cross-outfit %s" % (g, " ".join("%.2f" % np.median(sim(g, g, m)) if len(sim(g, g, m)) else " -  " for m in MARKS),
          " ".join("%.2f" % np.max(np.concatenate([sim(g, f, m) for f in P if f != g] or [np.array([0])])) if any(len(sim(g, f, m)) for f in P if f != g) else " -  " for m in MARKS),
          " ".join("%.2f" % np.median(sim(g, "dqk_old", m)) if (g == "dqk" and len(sim(g, "dqk_old", m))) else " -  " for m in MARKS)))
print("(impostors column = MAXIMUM impostor cosine per mark)")
