"""Agent F step 1: where is the 12-05 loss? Decompose the 807 walk-in frames (enrolment = 5 straight 1.8 m frames of 11-14, as face_crossday.py)
into detector misses (split: recoverable by a fallback detector / head visible / head not visible), embedding misses (genuine score < thr) and accepted;
break the detected frames down by face width, yaw, pitch, blur, brightness, identity. Diagnostic only (nothing is tuned here).
Run: PYTHONPATH=. python tools/ident_f_step1.py"""
import json, os
import numpy as np
from tools.ident_f_common import *

THR = {"mbf": 0.38, "ir50": 0.38}
items, rec, stats, emb = load("s640")
best = best_faces(rec, 0.5); best_lo = best_faces(rec, 0.2)
fb = {}
for v in ("l640", "s640up2"):
    _, r2, _, e2 = load(v); fb[v] = (r2, e2, best_faces(r2, 0.5))
# gallery: 5 evenly spaced 1.8_straight frames per person that have a face (as face_crossday.py)
gal = {m: {} for m in THR}
idx = {(r["key"]): i for i, r in enumerate(rec)}
for p in PEOPLE:
    fl = sorted((it for it in items if it["set"] == "d14" and it["pid"] == p and it["dist"] == 1.8 and it["pose"] == "straight"), key=lambda it: it["n"])
    pick = [fl[i] for i in np.linspace(0, len(fl) - 1, 5).astype(int)]
    for m in THR: gal[m][p] = np.stack([emb[m][best[it["key"]]] for it in pick if it["key"] in best])
fr = frames(items, "d05"); res = {"n_frames": len(fr)}
for m, thr in THR.items():
    rows = []
    for f in fr:
        p = f["pid"]; st = stats[f["key"]]; row = dict(pid=p, person_h=st.get("person_h"), bright=st["bright"], t=f["t"])
        hk = st.get("head_kp", [0] * 5); row["head_vis"] = bool(st.get("person_conf", 0) > 0.5 and max(hk[:3]) > 0.5)
        if f["key"] in best:
            i = best[f["key"]]; r = rec[i]; b = r["bbox"]; sc = float((gal[m][p] @ emb[m][i]).max())
            yaw, pit = yaw_pitch(r["kps"]); crop_lap = None
            row.update(found=True, score=sc, width=b[2] - b[0], yaw=abs(yaw), pitch=pit, det=r["score"], imp=max(float((gal[m][q] @ emb[m][i]).max()) for q in PEOPLE if q != p))
            row["cat"] = "accepted" if sc >= thr else "embedding_miss"
        else:
            row["found"] = False; rescue = []
            for v, (r2, e2, b2) in fb.items():
                if f["key"] in b2: rescue.append(float((gal[m][p] @ e2[m][b2[f["key"]]]).max()))
            if f["key"] in best_lo:
                rescue.append(float((gal[m][p] @ emb[m][best_lo[f["key"]]]).max()))
            row["rescue"] = max(rescue) if rescue else None
            row["cat"] = ("det_miss_recoverable_ge_thr" if rescue and max(rescue) >= thr else "det_miss_found_by_fallback_lt_thr" if rescue else
                          "det_miss_head_visible_unrecovered" if row["head_vis"] else "det_miss_no_head_visible")
        rows.append(row)
    cats = {}
    for r in rows: cats[r["cat"]] = cats.get(r["cat"], 0) + 1
    out = {"thr": thr, "cats": cats, "tar_frame": cats.get("accepted", 0) / len(rows), "tar_wilson": wilson(cats.get("accepted", 0), len(rows)), "by_identity": {}}
    for p in PEOPLE:
        rp = [r for r in rows if r["pid"] == p]; c = {}
        for r in rp: c[r["cat"]] = c.get(r["cat"], 0) + 1
        out["by_identity"][p] = dict(n=len(rp), **c)

    def bucket(name, key, edges, only_found=True):
        o = {}
        for lo, hi in zip(edges[:-1], edges[1:]):
            sel = [r for r in rows if r.get(key) is not None and lo <= r[key] < hi and (r["found"] or not only_found)]
            o["%g-%g" % (lo, hi)] = dict(n=len(sel), accepted=sum(r["cat"] == "accepted" for r in sel), emb_miss=sum(r["cat"] == "embedding_miss" for r in sel))
        out["by_" + name] = o
    bucket("width_px", "width", [0, 24, 30, 36, 44, 60, 400]); bucket("abs_yaw", "yaw", [0, .1, .2, .35, .5, 5]); bucket("pitch", "pitch", [-5, .35, .45, .55, .7, 5])
    bucket("brightness", "bright", [0, 60, 90, 120, 160, 256]); bucket("det_score", "det", [.5, .6, .7, .8, .9, 1.01])
    # all frames (found or not): person height as distance proxy; share of misses
    o = {}
    ph = [r["person_h"] for r in rows if r["person_h"]]; q = np.append(np.quantile(ph, [0, .25, .5, .75]), 1e9) if ph else []
    for lo, hi in zip(q[:-1], q[1:]):
        sel = [r for r in rows if r["person_h"] and lo <= r["person_h"] < hi]
        o["%.0f-%.0f" % (lo, hi)] = dict(n=len(sel), accepted=sum(r["cat"] == "accepted" for r in sel), det_miss=sum(not r["found"] for r in sel), emb_miss=sum(r["cat"] == "embedding_miss" for r in sel))
    out["by_person_height_px_quartile"] = o
    # blur from the cached crop would need crops: use frame-level Laplacian variance as a proxy
    lv = np.array([stats[f["key"]]["lapvar"] for f in fr]); qs = np.append(np.quantile(lv, [0, .25, .5, .75]), 1e12); o = {}
    for lo, hi in zip(qs[:-1], qs[1:]):
        sel = [rows[i] for i in range(len(fr)) if lo <= lv[i] < hi]
        o["%.0f-%.0f" % (lo, hi)] = dict(n=len(sel), accepted=sum(r["cat"] == "accepted" for r in sel), det_miss=sum(not r["found"] for r in sel), emb_miss=sum(r["cat"] == "embedding_miss" for r in sel))
    out["by_frame_laplacian_quartile"] = o
    # time in segment (is the loss at the start/end of the walk-in?)
    o = {}
    for lo in (0, 5, 10, 15, 20):
        sel = [r for r in rows if lo <= r["t"] < lo + 5]
        o["t%d-%d" % (lo, lo + 5)] = dict(n=len(sel), accepted=sum(r["cat"] == "accepted" for r in sel), det_miss=sum(not r["found"] for r in sel), emb_miss=sum(r["cat"] == "embedding_miss" for r in sel))
    out["by_time_s"] = o
    fnd = [r for r in rows if r["found"]]
    out["found_median"] = dict(width=float(np.median([r["width"] for r in fnd])), abs_yaw=float(np.median([r["yaw"] for r in fnd])))
    res[m] = out; print(m, json.dumps(out["cats"]), out["tar_frame"], flush=True)
json.dump(res, open(os.path.join(REP, "step1_decomposition.json"), "w"), indent=1)
