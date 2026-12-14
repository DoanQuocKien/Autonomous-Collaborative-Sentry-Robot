"""C3b lock replay (2026-12-05): TargetLock enrolled from the DOOR crops (ESP32 walk-ins, data/d3b_1205 `<NAME> s1 door`), replayed on the real two-person crossing HNHL+KR
(segment `HNHL s1 cross with KR`, robot camera, 10 Hz = every 2nd frame). Truth per frame (oracle): the track closest to today's robot-view reference (r_det gallery mean) of the target
rather than the other person. Reports locked fraction, wrong-person fraction of locked frames, identity switches (per minute), with and without hold_similarity.
Run: PYTHONPATH=. python reports/DoanQuocKien/week-09/door_lock_replay.py   (tracks cached in data/d3b_1205/_cross_tracks.pkl; limits: 3 identities, same day, in-sample, both in dark jackets)"""
import json
import pickle
from pathlib import Path

import cv2
import numpy as np

from sentry.config import load
from sentry.perception.tracker import PersonTrack, PersonTracker, TargetLock

ROOT = Path("data/d3b_1205"); LAB = "HNHL s1 cross with KR"; cache = ROOT / "_cross_tracks.pkl"
u = lambda v: v / np.linalg.norm(v)
s = e = None
for l in open(ROOT / "segments.csv"):
    t, k, lab = l.strip().split(",", 2)
    if lab == LAB:
        s, e = (float(t), e) if k == "start" else (s, float(t))
if cache.exists():
    D = pickle.load(open(cache, "rb"))
else:
    tr = PersonTracker.from_config("config.toml"); D = []
    meta = [json.loads(l) for l in open(ROOT / "jetbot_meta.jsonl")]
    for m in [m for m in meta if s <= m["t_local"] < e][::2]:
        r = tr(cv2.imread(str(ROOT / "jetbot" / m["file"])), m["t_local"])
        D.append(dict(t=m["t_local"], tracks=[(p.track_id, p.xyxy, p.confidence, None if p.embedding is None else p.embedding.copy()) for p in r.tracks]))
    pickle.dump(D, open(cache, "wb"))
door = np.load(ROOT / "_door_emb.npz"); door_ref = {k: u(np.mean([u(v) for v in door[k]], 0)) for k in ("HNHL", "KR")}
rob_ref = {"HNHL": u(np.mean([u(v) for v in np.load("data/rdet/_emb_hnhl_1.npz")["gal"]], 0)), "KR": u(np.mean([u(v) for v in np.load("data/rdet/_emb_kr_2.npz")["gal"]], 0))}
base = load("config.toml")["tracking"]; out = {"frames": len(D), "seconds": round(e - s, 1), "two_plus_tracks_frac": round(float(np.mean([len(f["tracks"]) >= 2 for f in D])), 3)}
print(out)
for who, other in (("HNHL", "KR"), ("KR", "HNHL")):
    for name, hold in (("per_frame", None), ("hold", base.get("hold_similarity"))):
        cfg = dict(base); cfg.pop("hold_similarity", None)
        if hold is not None:
            cfg["hold_similarity"] = hold
        lock = TargetLock("m", cfg); lock.set_target(door_ref[who], "m"); keys = []; wrong = judged = 0
        for f in D:
            trs = [PersonTrack(t[0], 0, tuple(t[1]), t[2], t[3]) for t in f["tracks"]]
            tg, _ = lock.update(trs, f["t"]); keys.append(None if tg is None else tg.track_id)
            emb = [(float(u(t[3]) @ rob_ref[who]) - float(u(t[3]) @ rob_ref[other]), t[0]) for t in f["tracks"] if t[3] is not None]
            if tg is not None and emb:
                judged += 1; wrong += (max(emb)[1] != tg.track_id)
        ids = [k for k in keys if k is not None]; sw = sum(a != b for a, b in zip(ids, ids[1:]))
        r = dict(locked_frac=round(len(ids) / len(D), 3), wrong_person_frac_of_locked=round(wrong / max(judged, 1), 3), id_switches=int(sw), switches_per_min=round(sw * 60.0 / (e - s), 2))
        out["%s|%s" % (who, name)] = r; print(who, name, r)
json.dump(out, open("reports/DoanQuocKien/week-09/door_lock_replay.json", "w"), indent=1)

# sweep of lock_similarity (per-frame rule, margin and confirm as config): the door enrolment cannot reach the provisional 0.70, so show the trade-off
sweep = {}
for thr in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
    for who, other in (("HNHL", "KR"), ("KR", "HNHL")):
        cfg = dict(base); cfg.pop("hold_similarity", None); cfg["lock_similarity"] = thr
        lock = TargetLock("m", cfg); lock.set_target(door_ref[who], "m"); keys = []; wrong = judged = 0
        for f in D:
            trs = [PersonTrack(t[0], 0, tuple(t[1]), t[2], t[3]) for t in f["tracks"]]
            tg, _ = lock.update(trs, f["t"]); keys.append(None if tg is None else tg.track_id)
            emb = [(float(u(t[3]) @ rob_ref[who]) - float(u(t[3]) @ rob_ref[other]), t[0]) for t in f["tracks"] if t[3] is not None]
            if tg is not None and emb:
                judged += 1; wrong += (max(emb)[1] != tg.track_id)
        ids = [k for k in keys if k is not None]
        sweep["%.2f|%s" % (thr, who)] = dict(locked_frac=round(len(ids) / len(D), 3), wrong_person_frac_of_locked=round(wrong / max(judged, 1), 3), id_switches=int(sum(a != b for a, b in zip(ids, ids[1:]))))
        print("thr %.2f" % thr, who, sweep["%.2f|%s" % (thr, who)])
out["sweep_lock_similarity"] = sweep
json.dump(out, open("reports/DoanQuocKien/week-09/door_lock_replay.json", "w"), indent=1)
