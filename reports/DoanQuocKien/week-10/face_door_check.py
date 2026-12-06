"""Gate check (face_finetune_research.md s7): buffalo_s vs AdaFace IR18/IR50 on the door_1114 ESP32 frames, plus GPU latency.
Same protocol for every model: enrol each person from ENROL straight frames at 1.8 m (evenly spaced, excluded from the test),
test on the other straight frames. Face found/aligned by the buffalo_s detector (same crop for all models). Threshold per model
is set from the impostor scores (FAR 0 and 1 %), because cosine scales differ. The 5-vector webcam enrolment of the original
D2 run (TAR 0.937) is not reusable (images were not kept), so numbers are comparable between models, not with 0.937.
Run: python reports/DoanQuocKien/week-10/face_door_check.py [--enrol 5] [--seed 0]
"""
import argparse, glob, json, os, sys, time
import numpy as np, cv2, torch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.dirname(__file__))
from face_lfw_check import load_cvl, embed_cvl  # noqa: E402
from tools.gpu_pipeline_check import run_unthrottled  # noqa: E402

PEOPLE = ["DQK", "HNHL", "KR"]


def crops_and_emb(app, files):
    from insightface.utils import face_align
    out = []
    for f in files:
        im = cv2.imread(f); fs = app.get(im)
        if not fs:
            out.append((None, None)); continue
        b = max(fs, key=lambda r: (r.bbox[2] - r.bbox[0]) * (r.bbox[3] - r.bbox[1]))
        out.append((face_align.norm_crop(im, b.kps, 112), b.normed_embedding))
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--enrol", type=int, default=5); ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(); np.random.seed(a.seed); torch.manual_seed(a.seed); run_unthrottled()
    from insightface.app import FaceAnalysis
    app = FaceAnalysis(name="buffalo_s", allowed_modules=["detection", "recognition"], providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    app.prepare(ctx_id=0, det_size=(640, 640))
    models = {"ir18": load_cvl("adaface_ir18_wf4m"), "ir50": load_cvl("adaface_ir50_wf4m")}
    data = {}
    for p in PEOPLE:
        files = sorted(glob.glob(os.path.join(ROOT, "data/door_recog/door_1114", p, "*_straight_*.jpg")))
        ce = crops_and_emb(app, files)
        names = [os.path.basename(f) for f in files]
        ok = [i for i, (c, _) in enumerate(ce) if c is not None]
        crops = [ce[i][0] for i in ok]
        emb = {"buffalo_s": np.stack([ce[i][1] for i in ok])}
        for k, m in models.items():
            emb[k] = embed_cvl(m, crops)
        dist = np.array([float(names[i].split("_")[0]) for i in ok])
        data[p] = dict(emb=emb, dist=dist, n_total=len(files), n_found=len(ok))
        print(p, "frames", len(files), "face found", len(ok), flush=True)
    res = {}
    for mk in ["buffalo_s", "ir18", "ir50"]:
        gal, test = {}, {}
        for p in PEOPLE:
            d = data[p]; idx18 = np.where(d["dist"] == 1.8)[0]
            pick = idx18[np.linspace(0, len(idx18) - 1, a.enrol).astype(int)]
            gal[p] = d["emb"][mk][pick]
            rest = np.setdiff1d(np.arange(len(d["dist"])), pick)
            test[p] = (d["emb"][mk][rest], d["dist"][rest])
        gen, imp, gen_d = [], [], []
        for p in PEOPLE:
            e, dd = test[p]
            gen += list((e @ gal[p].T).max(1)); gen_d += list(dd)
            for q in PEOPLE:
                if q != p:
                    imp += list((e @ gal[q].T).max(1))
        gen, imp, gen_d = np.array(gen), np.array(imp), np.array(gen_d)
        n_miss = sum(d["n_total"] - d["n_found"] for d in data.values())
        n_tot = sum(d["n_total"] for d in data.values()) - a.enrol * len(PEOPLE)
        t0 = imp.max() + 1e-6                       # FAR 0 on these impostors
        t1 = np.quantile(imp, 0.99)                 # FAR 1 %
        r = {"thr_far0": float(t0), "thr_far1": float(t1), "n_gen": int(len(gen)), "n_imp": int(len(imp))}
        for nm, t in (("far0", t0), ("far1", t1)):  # TAR counts frames with no face found as misses
            r["tar_" + nm] = float((gen >= t).sum() / (n_tot))
            r["tar_" + nm + "_by_dist"] = {str(dd): float((gen[gen_d == dd] >= t).mean()) for dd in (1.8, 2.4, 3.0)}
        r["auc_sep"] = float(np.mean(gen[:, None] > imp[None, ::max(1, len(imp) // 500)]))
        res[mk] = r
        print(mk, json.dumps(r), flush=True)
    # latency: batch 1, CUDA, 200 runs after warm-up, median and p95
    lat = {}
    x = torch.randn(1, 3, 112, 112).cuda()
    for k, m in models.items():
        with torch.no_grad():
            for _ in range(30): m(x)
            ts = []
            for _ in range(200):
                torch.cuda.synchronize(); t = time.perf_counter(); m(x); torch.cuda.synchronize(); ts.append((time.perf_counter() - t) * 1e3)
        lat[k] = {"median_ms": float(np.median(ts)), "p95_ms": float(np.percentile(ts, 95)), "params_M": sum(p.numel() for p in m.parameters()) / 1e6}
    import onnxruntime as ort
    s = ort.InferenceSession(os.path.expanduser("~/.insightface/models/buffalo_s/w600k_mbf.onnx"), providers=["CUDAExecutionProvider"])
    xx = np.random.randn(1, 3, 112, 112).astype(np.float32); nm = s.get_inputs()[0].name
    for _ in range(30): s.run(None, {nm: xx})
    ts = []
    for _ in range(200):
        t = time.perf_counter(); s.run(None, {nm: xx}); ts.append((time.perf_counter() - t) * 1e3)
    lat["buffalo_s_onnx"] = {"median_ms": float(np.median(ts)), "p95_ms": float(np.percentile(ts, 95))}
    print("latency", json.dumps(lat), flush=True)
    json.dump({"door_1114": res, "latency_ms_rtx_laptop": lat, "enrol": a.enrol, "seed": a.seed, "gpu": torch.cuda.get_device_name(0)},
              open(os.path.join(os.path.dirname(__file__), "face_door_check.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
