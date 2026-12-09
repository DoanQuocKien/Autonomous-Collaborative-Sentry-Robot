"""Compare InsightFace packs on the D2-style door frames (data/door_recog/door_1114), small-face regime.
Gallery = 5 evenly spaced 1.8 m straight frames per person (enrolment stand-in: stored whitelist npz has vectors only);
genuine = 2.4 m and 3.0 m straight frames of the same person (missing face = miss); impostor = all straight frames of the others.
Variants: pack (buffalo_s / buffalo_l), upscale x1/x2 before detection, 3-frame embedding fusion (mean of 3 consecutive frames)."""
import sys, json
from pathlib import Path
import cv2, numpy as np
from insightface.app import FaceAnalysis
R = Path(sys.argv[1]); SPD = Path(sys.argv[2])
ROOT = R / 'data' / 'door_recog' / 'door_1114'
IDS = ['DQK', 'HNHL', 'KR']
cache = SPD / 'emb_cache.npz'
emb = {}
def run(pack, up):
    app = FaceAnalysis(name=pack, root=str(Path.home() / '.insightface'), providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], allowed_modules=['detection', 'recognition'])
    app.prepare(ctx_id=0, det_size=(640, 640))
    out = {}
    for pid in IDS:
        for f in sorted((ROOT / pid).glob('*straight_*.jpg')):
            im = cv2.imread(str(f))
            if up != 1: im = cv2.resize(im, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
            fs = app.get(im)
            if fs:
                b = max(fs, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))
                e = b.normed_embedding; w = (b.bbox[2] - b.bbox[0]) / up
                out[(pid, f.name)] = (e, float(w))
            else:
                out[(pid, f.name)] = (None, 0.0)
    return out
def auc(g, i):
    g, i = np.asarray(g), np.asarray(i)
    return float(((g[:, None] > i[None]).mean() + 0.5 * (g[:, None] == i[None]).mean()))
rows = []
for pack in ('buffalo_s', 'buffalo_l'):
    for up in (1, 2):
        E = run(pack, up)
        for fuse in (1, 3):
            gal, gen, imp = {}, {}, []
            for pid in IDS:
                names = sorted(n for p, n in E if p == pid)
                g18 = [n for n in names if n.startswith('1.8_') and E[(pid, n)][0] is not None]
                sel = [g18[i] for i in np.linspace(0, len(g18) - 1, 5).astype(int)]
                gal[pid] = np.stack([E[(pid, n)][0] for n in sel])
            def seq(pid, pref):
                return [E[(pid, n)][0] for n in sorted(n for p, n in E if p == pid and n.startswith(pref))]
            def fused(vs):
                out = []
                for i in range(0, len(vs) - fuse + 1, fuse):
                    w = [v for v in vs[i:i + fuse] if v is not None]
                    out.append(None if not w else (lambda m: m / np.linalg.norm(m))(np.mean(w, 0)))
                return out
            G, I = [], []
            for pid in IDS:
                for pref in ('2.4_', '3.0_'):
                    for v in fused(seq(pid, pref)):
                        G.append(-1.0 if v is None else float((gal[pid] @ v).max()))
                for other in IDS:
                    if other == pid: continue
                    for pref in ('1.8_', '2.4_', '3.0_'):
                        for v in fused(seq(other, pref)):
                            if v is not None: I.append(float((gal[pid] @ v).max()))
            G, I = np.array(G), np.array(I)
            r = dict(pack=pack, up=up, fuse=fuse, n_gen=len(G), miss=float((G < 0).mean()), tar045=float((G >= 0.45).mean()), tar040=float((G >= 0.40).mean()),
                     far045=float((I >= 0.45).mean()), max_imp=float(I.max()), tar_at_far0=float((G > I.max()).mean()), auc=auc(G, I))
            rows.append(r); print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}), flush=True)
json.dump(rows, open(SPD / 'face_compare.json', 'w'), indent=1)
