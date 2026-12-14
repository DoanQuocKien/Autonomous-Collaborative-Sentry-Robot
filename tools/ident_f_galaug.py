"""Agent F: embed augmented versions of the 5 baseline enrolment crops per person (11-14, 1.8 m straight, evenly spaced as face_crossday.py).
Saves emb_galaug.npz with arrays per model + meta (person, source index 0-4, op name; op 'orig' = the plain crop)."""
import os, sys, json
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tools.ident_f_common import *
from tools.ident_f_aug import augment
from tools.ident_f_embed import embed_all


def enrol_keys(items, best, p, n=5):
    fl = sorted((it for it in items if it["set"] == "d14" and it["pid"] == p and it["dist"] == 1.8 and it["pose"] == "straight" and it["key"] in best), key=lambda it: it["n"])
    # same picks as face_crossday.py: linspace over ALL straight frames (faces not found are dropped afterwards)
    allf = sorted((it for it in items if it["set"] == "d14" and it["pid"] == p and it["dist"] == 1.8 and it["pose"] == "straight"), key=lambda it: it["n"])
    return [allf[i] for i in np.linspace(0, len(allf) - 1, n).astype(int) if allf[i]["key"] in best]


if __name__ == "__main__":
    items, rec, stats, emb = load("s640"); best = best_faces(rec, 0.5)
    crops_all = np.load(os.path.join(OUT, "crops_s640.npy"), mmap_mode="r"); rng = np.random.default_rng(SEED)
    cr, meta = [], []
    for p in PEOPLE:
        for si, it in enumerate(enrol_keys(items, best, p)):
            c = np.array(crops_all[best[it["key"]]]); cr.append(c); meta.append((p, si, "orig"))
            for nm, a in augment(c, rng): cr.append(a); meta.append((p, si, nm))
    r = embed_all(np.stack(cr), models=("mbf", "r50", "ir50")); r["meta"] = np.array([json.dumps(m) for m in meta])
    np.savez(os.path.join(OUT, "emb_galaug.npz"), **r); print("done", len(cr), flush=True)
