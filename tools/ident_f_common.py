"""Agent F shared loaders and metrics (python 3.12, laptop only). Seed 1214."""
import os, pickle, math
import numpy as np

OUT = r"C:\Users\admin\AppData\Local\Temp\claude\s\626197433697\scratchpad\ident_F"
REP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "reports", "DoanQuocKien", "week-11", "ident_f")
PEOPLE = ["DQK", "HNHL", "KR"]
SEED = 1214
MODELS = ("mbf", "r50", "ir50", "ir18")
BLOCK = 24          # frames per 'window' (about 2 s at the ESP32 rate of ~12 fps)


def wilson(k, n, z=1.96):
    if n == 0: return (float("nan"),) * 2
    p = k / n; d = 1 + z * z / n; c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(c - h, 4), round(c + h, 4)


def load(variant="s640"):
    d = pickle.load(open(os.path.join(OUT, "det.pkl"), "rb"))
    return d["items"], d["rec"][variant], d["stats"], dict(np.load(os.path.join(OUT, "emb_%s.npz" % variant)))


def best_faces(rec, minscore=0.5):
    """key -> index (into rec/emb) of the largest face with det score >= minscore."""
    best = {}
    for i, r in enumerate(rec):
        if r["score"] < minscore: continue
        b = r["bbox"]; a = (b[2] - b[0]) * (b[3] - b[1])
        if r["key"] not in best or a > best[r["key"]][0]: best[r["key"]] = (a, i)
    return {k: v[1] for k, v in best.items()}


def frames(items, setname):
    """Ordered frames of one set: list of dicts (key, pid, n, t, block)."""
    out = []
    for p in PEOPLE:
        fr = sorted((it for it in items if it["set"] == setname and it["pid"] == p), key=lambda it: it["n"])
        for j, it in enumerate(fr): out.append(dict(it, j=j, block=j // BLOCK))
    return out


def yaw_pitch(kps):
    """Yaw ratio (nose offset from eye midpoint / eye distance) and pitch ratio (nose-eyeline over eyes-mouth)."""
    k = np.asarray(kps, float); le, re, no, lm, rm = k
    ed = max(abs(re[0] - le[0]), 1e-6); yaw = (no[0] - (le[0] + re[0]) / 2) / ed
    ey = (le[1] + re[1]) / 2; my = (lm[1] + rm[1]) / 2
    return float(yaw), float((no[1] - ey) / max(my - ey, 1e-6))
