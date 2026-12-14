"""Agent S: is the low60 collapse a stretch artefact? Market-1501, bottom-60 % probe, stretched to 256x128 (default) vs letterboxed (aspect kept,
mean-grey padding, crop anchored at the TOP of the canvas like a body that starts where the crop starts). Gallery unchanged (full body).
Run: python reports/DoanQuocKien/week-11/ident_s/bench_letterbox.py"""
import json, os, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_body import market, evaluate, read
from tools.ident_models import load

def letterbox(img, H=256, W=128, pad=124):
    h, w = img.shape[:2]; s = min(H / h, W / w)
    r = cv2.resize(img, (max(1, int(round(w * s))), max(1, int(round(h * s)))), interpolation=cv2.INTER_LINEAR)
    c = np.full((H, W, 3), pad, np.uint8); y0, x0 = 0, (W - r.shape[1]) // 2
    c[y0:y0 + r.shape[0], x0:x0 + r.shape[1]] = r
    return c

if __name__ == "__main__":
    (qf, qp, qc), (gf, gp, gc) = market(); Q, G = read(qf), read(gf); out = {}
    low = [x[int(round(0.4 * x.shape[0])):] for x in Q]
    for m in ("osnet_ain_x1_0_msmt17", "personvit_s_msmt17"):
        enc = load(m); ge = enc(G, flip=True)
        out[m] = {"stretch": evaluate(enc(low, flip=True), qp, qc, ge, gp, gc, True), "letterbox": evaluate(enc([letterbox(x) for x in low], flip=True), qp, qc, ge, gp, gc, True)}
        print(m, out[m], flush=True)
        del enc
        import torch; torch.cuda.empty_cache()
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "letterbox_bench.json"), "w"), indent=1)
