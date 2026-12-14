"""Person-detector hit rate on ESP32 door frames (head+chest at about 2 m), 12-05 walk-ins.
Segments from data/d3b_1205/segments.csv ('<NAME> s1 door'); every STEP-th frame inside a segment.
Usage: python reports/DoanQuocKien/week-10/door_person_detectors.py --step 8 --out reports/DoanQuocKien/week-10/door_person_detectors.json
"""
import argparse, csv, json, random
from pathlib import Path
import numpy as np
from ultralytics import YOLO

ap = argparse.ArgumentParser()
ap.add_argument("--root", default="data/d3b_1205")
ap.add_argument("--step", type=int, default=8)
ap.add_argument("--out", default="reports/DoanQuocKien/week-10/door_person_detectors.json")
ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()
random.seed(a.seed); np.random.seed(a.seed)
root = Path(a.root)
meta = [json.loads(l) for l in open(root / "esp32_meta.jsonl")]
segs, cur = [], {}
for t, kind, label in csv.reader(open(root / "segments.csv")):
    if kind == "start": cur[label] = float(t)
    else: segs.append((label, cur.pop(label), float(t)))
frames = []
for label, t0, t1 in segs:
    if not label.endswith(" door"): continue
    sel = [m for m in meta if t0 <= m["t_local"] <= t1][::a.step]
    frames += [(label.split()[0], str(root / "esp32" / m["file"])) for m in sel]
print(len(frames), "frames", {n: sum(1 for x in frames if x[0] == n) for n in {x[0] for x in frames}})
out = {"step": a.step, "n_frames": len(frames), "models": {}}
for name in ("yolov8n.pt", "yolov8s.pt", "yolov8n-pose.pt"):
    m = YOLO("data/models/" + name)
    best = {p: [] for p in {x[0] for x in frames}}
    for who, f in frames:
        r = m.predict(f, classes=[0], conf=0.01, verbose=False)[0]
        best[who].append(float(r.boxes.conf.max()) if len(r.boxes) else 0.0)
    res = {}
    for who, c in best.items():
        c = np.array(c)
        res[who] = {"n": len(c), **{"found@%.2f" % th: round(float((c >= th).mean()), 3) for th in (0.25, 0.5)}, "median_conf": round(float(np.median(c)), 3)}
    out["models"][name] = res
    print(name, res)
json.dump(out, open(a.out, "w"), indent=1)
