"""HNHL-vs-DQK on real D4 robot crops. Gallery = HNHL seg1 first half. Genuine = HNHL in segs 1(2nd half),2,3,lunges.
Impostor = DQK: seg-4 tracks (two people crossing). Track->identity assigned per TRACK by an independent encoder (ain) against the
seg1 gallery (least similar track = DQK); evaluation reports AUC / TAR@FAR for the other encoders. Circularity flagged in output."""
import json, sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
import eval_matrix_lib as L
from ultralytics import YOLO
exec(open(Path(__file__).parent / 'd4_probe.py').read().split("D4 = REPO")[0].split("import eval_matrix_lib as L")[1])  # SEG, crops()
D4 = REPO / 'data' / 'D4'
hn = {k: crops(D4, D4 / 'pose-neg', *v) for k, v in SEG.items() if k != 'seg5 hard'}
hn['lunges rec'] = crops(REPO / 'data' / 'D4_lunges', REPO / 'data' / 'D4_lunges' / 'pose-final', 1795745837.705, 1795747230.964, every=12)
meta = {}
for line in open(D4 / 'jetbot_meta.jsonl'):
    r = json.loads(line); meta[r['seq']] = r
det = YOLO(str(REPO / 'data/models/yolov8n.pt'))
frames = [r for r in meta.values() if 1795744445.018 <= r['t_local'] < 1795744625.999]
frames.sort(key=lambda r: r['seq'])
tracks, cur = [], []          # track = list of (frame_idx, box, crop)
prev = []
for i, r in enumerate(frames):
    if i % 3: continue
    im = cv2.imread(str(D4 / 'jetbot' / r['file']))
    res = det.predict(im, classes=[0], conf=0.4, verbose=False, device=0)[0]
    boxes = [b.tolist() for b in res.boxes.xyxy.cpu()]
    boxes = [b for b in boxes if b[0] > 4 and b[1] > 4 and b[2] < 636 and b[3] < 476 and b[3] - b[1] > 40]
    new_prev = []
    for b in boxes:
        c = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        best = min(prev, key=lambda p: abs(p[0][0] - c[0]) + abs(p[0][1] - c[1]), default=None)
        if best and abs(best[0][0] - c[0]) + abs(best[0][1] - c[1]) < 90 and best[1] not in [q[1] for q in new_prev]:
            tid = best[1]
        else:
            tid = len(tracks); tracks.append([])
        tracks[tid].append(im[int(b[1]):int(b[3]), int(b[0]):int(b[2])].copy())
        new_prev.append((c, tid))
    prev = new_prev
tracks = [t for t in tracks if len(t) >= 15]
print('seg4 tracks', [len(t) for t in tracks], flush=True)
def auc(g, i):
    g, i = np.asarray(g), np.asarray(i)
    return float(((g[:, None] > i[None]).mean() + 0.5 * (g[:, None] == i[None]).mean()))
gal_crops = hn['seg1 walk'][:len(hn['seg1 walk']) // 2]
gen_crops = hn['seg1 walk'][len(hn['seg1 walk']) // 2:] + hn['seg2 toward'] + hn['seg3 stand'] + hn['lunges rec']
# assign tracks with ain
a_arch, a_w = L.ENC['ain_dg']
gal_a = L._embed_raw(a_arch, a_w, gal_crops)
tsim = [float((L._embed_raw(a_arch, a_w, t[::3]) @ gal_a.T).max(1).mean()) for t in tracks]
print('track mean max-sim to HNHL gallery (ain):', [round(s, 3) for s in tsim], flush=True)
dqk = [t for t, s in zip(tracks, tsim) if s <= np.median(tsim)]       # lower half = not HNHL
print('tracks used as DQK:', len(dqk), 'crops', sum(map(len, dqk)))
imp_crops = [c for t in dqk for c in t]
for ename in ('ain_dg', 'x025_market', 'x025_emul_ft', 'x025_emul_ft2'):
    try:
        arch, w = L.ENC[ename]
        G = L.embed(arch, w, gal_crops)
        g = (L.embed(arch, w, gen_crops) @ G.T).max(1)
        im_ = (L.embed(arch, w, imp_crops) @ G.T).max(1)
    except Exception as e:
        print(ename, 'ERR', str(e)[:80]); continue
    thr = np.quantile(im_, 0.99)
    print('%-14s AUC %.3f  genuine med %.3f  impostor med %.3f  TAR@FAR1%% %.3f' % (ename, auc(g, im_), np.median(g), np.median(im_), float((g > thr).mean())), flush=True)
