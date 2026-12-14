"""Agent F: embed public impostor faces (LFW + CFP-FP aligned 112 crops, no team members) for FAR on strangers and cohort score normalisation."""
import os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from tools.ident_f_embed import embed_all, OUT
from face_lfw_check import load_bin

if __name__ == "__main__":
    ims = []
    for n in ("lfw", "cfp_fp"):
        i, _ = load_bin(n); ims += i; print(n, len(i), flush=True)
    c = np.stack(ims); del ims
    r = embed_all(c, models=("mbf", "r50", "ir50")); np.savez(os.path.join(OUT, "emb_cohort.npz"), **{k: v.astype(np.float16) for k, v in r.items()})
    print("done", c.shape, flush=True)
