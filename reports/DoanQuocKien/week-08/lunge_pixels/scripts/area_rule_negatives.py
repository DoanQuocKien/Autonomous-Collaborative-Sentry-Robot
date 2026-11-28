"""Generalised: false triggers of the area rule (dA/A > 0.40 within 100 ms, bbox >= 400 px^2) on lunge-free walking recordings.
usage: python area_rule_negatives.py <repo_root> <recording_dir_name> <out.json>. Same rule as d7_area_rule.py on any lunge-free recording (segments from its segments.csv). Largest person box per frame (YOLOv8n-pose conf 0.5); triggers merged within 1 s."""
import json, sys
from collections import defaultdict
from pathlib import Path
import cv2
from ultralytics import YOLO
REPO = Path(sys.argv[1]); rec = REPO / 'data' / sys.argv[2]
segs, cur = [], None
for l in open(rec / 'segments.csv', encoding='utf-8'):
    t, k, lab = l.strip().split(',', 2)
    if k == 'start': cur = (float(t), lab)
    elif k == 'end' and cur: segs.append((cur[0], float(t), lab))
model = YOLO(str(REPO / 'yolov8n-pose.pt')); GROW, WIN, MINA = 0.40, 0.100, 400.0
meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8')]
res = {}
for a, b, lab in segs:
    fr = [m for m in meta if a <= m['t_local'] < b]; hist, trig = [], []
    for m in fr:
        r = model(cv2.imread(str(rec / 'jetbot' / m['file'])), conf=0.5, verbose=False, device=0)[0]
        ar = [(x2 - x1) * (y2 - y1) for (x1, y1, x2, y2), c in zip(r.boxes.xyxy.tolist(), r.boxes.cls.tolist()) if int(c) == 0]
        if not ar: hist = []; continue
        A, t = max(ar), m['t_local']; hist.append((t, A))
        hist = [h for h in hist if t - h[0] <= WIN + 0.05]
        old = [h for h in hist if t - h[0] >= WIN * 0.8]
        if old and A >= MINA and (A - old[-1][1]) / old[-1][1] > GROW and (not trig or t - trig[-1] > 1.0): trig.append(t)
    res[lab] = dict(seconds=b - a, frames=len(fr), triggers=len(trig), trigger_t_rel=[round(x - a, 2) for x in trig])
    print(lab, res[lab], flush=True)
tot_s = sum(v['seconds'] for v in res.values()); tot_t = sum(v['triggers'] for v in res.values())
res['_total'] = dict(seconds=tot_s, triggers=tot_t, per_5min=tot_t / tot_s * 300)
print(res['_total']); json.dump(res, open(sys.argv[3], 'w'), indent=1)
