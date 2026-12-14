"""Homework step 2/3 (face_finetune_research.md s7): LFW 10-fold accuracy of AdaFace IR18/IR50 vs buffalo_s w600k_mbf.
Bins are insightface-style (aligned 112x112 BGR jpeg). Pretrained models use RGB, (x/255-0.5)/0.5.
Run: python reports/DoanQuocKien/week-10/face_lfw_check.py [--bin lfw] [--n 6000] [--seed 0]
"""
import argparse, os, pickle, sys, json
import numpy as np, cv2, torch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def load_xqlfw():
    """XQLFW (cross-quality LFW: one high-quality face, one low-quality) from HF LSIbabnikz/xqlfw_bin shards; 6000 pairs, aligned 112."""
    import tarfile, glob
    imgs, issame = [], []
    for f in sorted(glob.glob(os.path.join(ROOT, "data/public/xqlfw_bin/shard-*.tar"))):
        t = tarfile.open(f); d = {}
        for m in t:
            if m.isfile():
                d[m.name] = t.extractfile(m).read()
        for k in sorted(x for x in d if x.endswith(".cls")):
            b = k[:-4]
            issame.append(d[k].strip() == b"1")
            for e in (".img1", ".img2"):
                imgs.append(cv2.imdecode(np.frombuffer(d[b + e], np.uint8), cv2.IMREAD_COLOR))
    return imgs, np.array(issame, bool)


def load_bin(name):
    if name == "xqlfw":
        return load_xqlfw()
    with open(os.path.join(ROOT, "data/public/fr_eval", name + ".bin"), "rb") as f:
        bins, issame = pickle.load(f, encoding="bytes")
    imgs = [cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR) for b in bins]  # BGR
    return imgs, np.array(issame, bool)


def load_cvl(repo):
    d = os.path.join(ROOT, "data/public/models", repo)
    cwd = os.getcwd(); os.chdir(d); sys.path.insert(0, d)
    import importlib.util
    spec = importlib.util.spec_from_file_location("cvl_wrapper", os.path.join(d, "wrapper.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    model = m.CVLFaceRecognitionModel(m.ModelConfig()).eval().cuda()
    os.chdir(cwd)
    return model


@torch.no_grad()
def embed_cvl(model, imgs, bs=256):
    out = []
    for i in range(0, len(imgs), bs):
        x = np.stack([im[:, :, ::-1] for im in imgs[i:i + bs]]).astype(np.float32)
        x = torch.from_numpy((x / 255 - 0.5) / 0.5).permute(0, 3, 1, 2).contiguous().cuda()
        e = model(x)
        e = e[0] if isinstance(e, (tuple, list)) else e
        out.append(torch.nn.functional.normalize(e, dim=1).cpu().numpy())
    return np.concatenate(out)


def embed_buffalo(imgs):
    import onnxruntime as ort
    p = os.path.expanduser("~/.insightface/models/buffalo_s/w600k_mbf.onnx")
    s = ort.InferenceSession(p, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    out = []
    for im in imgs:
        x = ((im[:, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]
        e = s.run(None, {s.get_inputs()[0].name: x})[0][0]
        out.append(e / np.linalg.norm(e))
    return np.stack(out)


def kfold_acc(emb, issame, k=10):
    a, b = emb[0::2], emb[1::2]
    sim = (a * b).sum(1)
    n = len(sim); idx = np.arange(n); accs = []
    for f in range(k):
        te = (idx % k) == f
        ths = np.sort(sim[~te])
        best = max(ths, key=lambda t: ((sim[~te] >= t) == issame[~te]).mean())
        accs.append(((sim[te] >= best) == issame[te]).mean())
    return float(np.mean(accs)), float(np.std(accs))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bin", default="lfw"); ap.add_argument("--seed", type=int, default=0); ap.add_argument("--down", type=int, default=0)
    a = ap.parse_args()
    torch.manual_seed(a.seed); np.random.seed(a.seed)
    imgs, issame = load_bin(a.bin)
    if a.down:  # degrade: shrink to down x down (area) then back to 112 (bilinear), mimics a far robot-view face
        imgs = [cv2.resize(cv2.resize(i, (a.down, a.down), interpolation=cv2.INTER_AREA), (112, 112), interpolation=cv2.INTER_LINEAR) for i in imgs]
    print(a.bin, a.down, len(imgs), "images", len(issame), "pairs", flush=True)
    res = {}
    for name in ("adaface_ir18_wf4m", "adaface_ir50_wf4m"):
        res[name] = kfold_acc(embed_cvl(load_cvl(name), imgs), issame); print(name, res[name], flush=True)
    res["buffalo_s"] = kfold_acc(embed_buffalo(imgs), issame); print("buffalo_s", res["buffalo_s"], flush=True)
    os.makedirs(os.path.join(ROOT, "reports/DoanQuocKien/week-10"), exist_ok=True)
    json.dump(res, open(os.path.join(ROOT, f"reports/DoanQuocKien/week-10/face_{a.bin}_d{a.down}.json"), "w"), indent=1)
