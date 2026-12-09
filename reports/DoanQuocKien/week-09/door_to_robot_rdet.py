"""C3b score without new robot passes (2026-12-05): door crops (ESP32 walk-ins, data/d3b_1205) as the gallery, today's r_det robot frames (data/rdet/_emb_*.npz, HOLD frames per tape mark) as queries.
Run: PYTHONPATH=. python reports/DoanQuocKien/week-09/door_to_robot_rdet.py   Assumes nobody changed clothes between the r_det runs and the door walk-ins (to be confirmed by the team)."""
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path("data/d3b_1205"); RUNS = {"DQK": "dqk_1", "KR": "kr_2", "HNHL": "hnhl_1"}; MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
meta = [json.loads(l) for l in open(ROOT / "esp32_meta.jsonl")]
segs = {}
for l in open(ROOT / "segments.csv"):
    t, k, lab = l.strip().split(",", 2)
    if lab.endswith(" door"):
        segs.setdefault(lab.split()[0], {})[k] = float(t)
cache = ROOT / "_door_emb.npz"
if cache.exists():
    z = np.load(cache); G = {k: z[k] for k in RUNS}
else:
    from sentry.perception.reid import PersonReID
    reid = PersonReID.from_config(); G = {}
    for who, s in segs.items():
        v = []
        for m in meta:
            if s["start"] <= m["t_local"] <= s["end"]:
                pp = [p for p in reid(cv2.imread(str(ROOT / "esp32" / m["file"])), 0.0).people if p.embedding is not None]
                if pp:
                    v.append(max(pp, key=lambda p: (p.xyxy[2] - p.xyxy[0]) * (p.xyxy[3] - p.xyxy[1])).embedding)
        G[who] = np.stack(v)
    np.savez(cache, **G)
names = list(RUNS)
print("door gallery vectors:", {k: len(v) for k, v in G.items()})
out = ["| person | " + " | ".join("%.1f m" % m for m in MARKS) + " | all |", "|---|" + "---|" * (len(MARKS) + 1)]
tot_c = tot_n = 0
for who, run in RUNS.items():
    z = np.load("data/rdet/_emb_%s.npz" % run); E, mk, ok = z["emb"], z["mark"], z["ok"]
    S = np.stack([(E @ G[n].T).max(1) for n in names], 1)          # frames x identities
    hit = (S.argmax(1) == names.index(who))
    cells = []
    for m in MARKS:
        sel = (mk == m) & ok
        cells.append("%.2f (n %d)" % (hit[sel].mean(), sel.sum()))
    sel = ok
    out.append("| %s | " % who + " | ".join(cells) + " | %.2f |" % hit[sel].mean())
    tot_c += hit[ok].sum(); tot_n += ok.sum()
    print(who, "own sim median %.2f, best impostor median %.2f" % (np.median(S[ok, names.index(who)]), np.median(np.delete(S[ok], names.index(who), 1).max(1))))
print("\n".join(out)); print("overall rank-1 %.3f over %d frames, 3 identities, chance 0.333" % (tot_c / tot_n, tot_n))
