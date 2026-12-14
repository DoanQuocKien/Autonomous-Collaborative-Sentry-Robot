"""Agent F: embed cached crops with buffalo_s (mbf), buffalo_l (r50), AdaFace IR50/IR18, plain and horizontally flipped. Exposes embed_all(crops) for the experiments."""
import os, sys
import numpy as np, cv2, torch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = r"C:\Users\admin\AppData\Local\Temp\claude\s\626197433697\scratchpad\ident_F"
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "reports", "DoanQuocKien", "week-10"))


def _ort(name):
    import onnxruntime as ort
    return ort.InferenceSession(os.path.expanduser("~/.insightface/models/%s" % name), providers=["CUDAExecutionProvider", "CPUExecutionProvider"])


def _emb_ort(sess, crops, bs=128):
    nm = sess.get_inputs()[0].name; out = []
    for i in range(0, len(crops), bs):
        b = cv2.dnn.blobFromImages(list(crops[i:i + bs]), 1 / 127.5, (112, 112), (127.5,) * 3, swapRB=True)
        out.append(sess.run(None, {nm: b})[0])
    e = np.concatenate(out); return e / np.linalg.norm(e, axis=1, keepdims=True)


def embed_all(crops, models=("mbf", "r50", "ir50", "ir18")):
    from face_lfw_check import load_cvl, embed_cvl
    res = {}
    for m in models:
        if m == "mbf": f = lambda c, s=_ort("buffalo_s/w600k_mbf.onnx"): _emb_ort(s, c)
        elif m == "r50": f = lambda c, s=_ort("buffalo_l/w600k_r50.onnx"): _emb_ort(s, c)
        else:
            net = load_cvl({"ir50": "adaface_ir50_wf4m", "ir18": "adaface_ir18_wf4m"}[m]); f = lambda c, n=net: embed_cvl(n, list(c))
        res[m] = f(crops); res[m + "_flip"] = f(crops[:, :, ::-1].copy())
    return res


if __name__ == "__main__":
    for v in ("s640", "l640", "s640up2"):
        c = np.load(os.path.join(OUT, "crops_%s.npy" % v)); print(v, c.shape, flush=True)
        r = embed_all(c); np.savez(os.path.join(OUT, "emb_%s.npz" % v), **r)
