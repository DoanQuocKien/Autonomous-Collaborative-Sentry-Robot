import csv, json, numpy as np, cv2
from pathlib import Path
from sentry.perception.reid import PersonReID
reid = PersonReID.from_config()
def emb(frame, t=0.0):
    pp = [p for p in reid(frame, t).people if p.embedding is not None]
    return max(pp, key=lambda p: (p.xyxy[2]-p.xyxy[0])*(p.xyxy[3]-p.xyxy[1]), default=None)
run = Path("data/rdet/r2_1"); G = []
for r in csv.DictReader(open(run/"frames.csv")):
    if r["phase"] == "ENROL" and len(G) < 240:
        p = emb(cv2.imread(str(run/"frames"/("%06d.jpg" % int(r["frame"])))))
        if p is not None: G.append(p.embedding)
G = np.stack(G); print("gallery", G.shape)
d = Path("data/D7_neg_1128"); meta = [json.loads(l) for l in open(d/"jetbot_meta.jsonl")]
seg = list(csv.reader(open(d/"segments.csv")))
res = {}
for i in range(0, len(seg), 2):
    name = seg[i][2]
    if not (name.startswith("1 ") or name.startswith("2 ") or name.startswith("3 ")): continue
    t0, t1 = float(seg[i][0]), float(seg[i+1][0])
    ms = [m for m in meta if t0 <= m["t_local"] <= t1][::2]
    sims, hs = [], []
    for m in ms:
        p = emb(cv2.imread(str(d/"jetbot"/m["file"])))
        if p is None: continue
        sims.append(float((G @ p.embedding).max())); hs.append(p.xyxy[3]-p.xyxy[1])
    res[name] = (np.array(sims), np.array(hs)); s = res[name][0]
    print("%-58s n=%4d median %.2f p10 %.2f p90 %.2f max %.2f  >=0.45: %3.0f %%" % (name[:58], len(s), np.median(s), np.percentile(s,10), np.percentile(s,90), s.max(), 100*(s>=0.45).mean()))
