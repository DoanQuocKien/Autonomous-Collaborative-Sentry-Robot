"""Plan fallback for C3b: enrol the TargetLock from the ROBOT's own view (today's r_det gallery, half A = every 2nd vector) and replay the
12-05 HNHL+KR crossing (cached tracks data/d3b_1205/_cross_tracks.pkl). Truth per frame (oracle) = the track closer to the OTHER half (B) of the
gallery means. Limits: same day/outfit, 3 identities, in-sample, both in dark jackets, truth is appearance-based (no independent label).
Run: PYTHONPATH=. python reports/DoanQuocKien/week-10/robot_enrol_lock_replay.py"""
import json, pickle
from pathlib import Path
import numpy as np
from sentry.config import load
from sentry.perception.tracker import PersonTrack, TargetLock

ROOT = Path("data/d3b_1205"); u = lambda v: v / np.linalg.norm(v)
D = pickle.load(open(ROOT / "_cross_tracks.pkl", "rb")); secs = D[-1]["t"] - D[0]["t"]
G = {"HNHL": np.load("data/rdet/_emb_hnhl_1.npz")["gal"], "KR": np.load("data/rdet/_emb_kr_2.npz")["gal"]}
A = {k: u(np.mean([u(v) for v in g[::2]], 0)) for k, g in G.items()}; B = {k: u(np.mean([u(v) for v in g[1::2]], 0)) for k, g in G.items()}
base = load("config.toml")["tracking"]; out = {"frames": len(D), "seconds": round(secs, 1), "gallery_vectors": {k: int(len(v)) for k, v in G.items()},
                                               "enrol_vs_other_ref_cos": {k: round(float(A[k] @ B[k]), 3) for k in A}}
print(out)
for thr in (0.50, 0.55, 0.60, 0.65, 0.70):
    for who, other in (("HNHL", "KR"), ("KR", "HNHL")):
        cfg = dict(base); cfg.pop("hold_similarity", None); cfg["lock_similarity"] = thr
        lock = TargetLock("m", cfg); lock.set_target(A[who], "m"); keys = []; wrong = judged = 0
        for f in D:
            trs = [PersonTrack(t[0], 0, tuple(t[1]), t[2], t[3]) for t in f["tracks"]]
            tg, _ = lock.update(trs, f["t"]); keys.append(None if tg is None else tg.track_id)
            emb = [(float(u(t[3]) @ B[who]) - float(u(t[3]) @ B[other]), t[0]) for t in f["tracks"] if t[3] is not None]
            if tg is not None and emb:
                judged += 1; wrong += (max(emb)[1] != tg.track_id)
        ids = [k for k in keys if k is not None]; sw = sum(a != b for a, b in zip(ids, ids[1:]))
        r = dict(locked_frac=round(len(ids) / len(D), 3), wrong_person_frac_of_locked=round(wrong / max(judged, 1), 3), id_switches=int(sw), switches_per_min=round(sw * 60.0 / secs, 2))
        out["%.2f|%s" % (thr, who)] = r; print("thr %.2f" % thr, who, r, flush=True)
json.dump(out, open("reports/DoanQuocKien/week-10/robot_enrol_lock_replay.json", "w"), indent=1)
