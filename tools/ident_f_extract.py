"""Agent F: cache face detections, aligned 112 crops and frame stats for the door-face study (numbers only leave this machine, crops stay in the scratch dir).
Sets: d14 = 11-14 door session (enrolment/dev, ESP32), d05 = 12-05 walk-ins (held-out test), x05 = 12-05 'HNHL cross with KR' (impostor-ish).
Variants: s640 (buffalo_s det, thr 0.2, all sets), l640 (buffalo_l det_10g) and s640up2 (2x upscale) on d05/x05 only.
Run: PYTHONPATH=. python tools/ident_f_extract.py"""
import glob, json, os, pickle, sys
import numpy as np, cv2
import torch  # noqa: F401  (load CUDA libs before onnxruntime)
from insightface.app import FaceAnalysis
from insightface.utils import face_align

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT = r"C:\Users\admin\AppData\Local\Temp\claude\s\626197433697\scratchpad\ident_F"
PEOPLE = ["DQK", "HNHL", "KR"]


def items():
    it = []
    for p in PEOPLE:
        for f in sorted(glob.glob(os.path.join(ROOT, "data/door_recog/door_1114", p, "*.jpg"))):
            b = os.path.basename(f)[:-4]; d, pose, n = b.split("_")
            it.append(dict(key="d14/%s/%s" % (p, b), set="d14", pid=p, path=f, dist=float(d), pose=pose, n=int(n)))
    d3 = os.path.join(ROOT, "data/d3b_1205"); meta = [json.loads(l) for l in open(os.path.join(d3, "esp32_meta.jsonl"))]; seg = {}
    for l in open(os.path.join(d3, "segments.csv")):
        t, k, lab = l.strip().split(",", 2); seg.setdefault(lab, {})[k] = float(t)
    for lab, s in seg.items():
        if lab.endswith("s1 door") or lab.endswith("cross with KR"):
            st = "d05" if lab.endswith("door") else "x05"; pid = lab.split()[0]
            for m in meta:
                if s["start"] <= m["t_local"] <= s["end"]:
                    it.append(dict(key="%s/%s/%s" % (st, pid, m["file"][:-4]), set=st, pid=pid, path=os.path.join(d3, "esp32", m["file"]), t=m["t_local"] - s["start"], n=m["seq"]))
    return it


def detect(det, im, up=1.0):
    x = cv2.resize(im, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC) if up != 1.0 else im
    bb, kp = det.detect(x, max_num=0, metric="default")
    if kp is None: return []
    return [(bb[i, :4] / up, float(bb[i, 4]), kp[i] / up) for i in range(len(bb))]


def main():
    mk = lambda name, thr: (lambda a: (a.prepare(ctx_id=0, det_size=(640, 640), det_thresh=thr), a.models["detection"])[1])(
        FaceAnalysis(name=name, allowed_modules=["detection"], providers=["CUDAExecutionProvider", "CPUExecutionProvider"]))
    dets = {"s640": (mk("buffalo_s", 0.2), 1.0, None), "l640": (mk("buffalo_l", 0.2), 1.0, "test"), "s640up2": (mk("buffalo_s", 0.2), 2.0, "test")}
    from ultralytics import YOLO
    yp = YOLO(os.path.join(ROOT, "data/models/yolov8n-pose.pt"))
    its = items(); print("items", len(its), flush=True)
    rec = {v: [] for v in dets}; crops = {v: [] for v in dets}; stats = {}
    for i, it in enumerate(its):
        im = cv2.imread(it["path"])
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        stats[it["key"]] = dict(bright=float(g.mean()), lapvar=float(cv2.Laplacian(g, cv2.CV_64F).var()))
        if it["set"] != "d14":
            r = yp.predict(im, verbose=False, device=0, conf=0.1)[0]
            if r.keypoints is not None and len(r.boxes):
                j = int(np.argmax(r.boxes.conf.cpu().numpy())); kc = r.keypoints.conf.cpu().numpy()[j]
                stats[it["key"]].update(person_conf=float(r.boxes.conf[j]), person_h=float(r.boxes.xyxy[j][3] - r.boxes.xyxy[j][1]), head_kp=[float(v) for v in kc[:5]])
            else: stats[it["key"]].update(person_conf=0.0)
        for v, (det, up, only) in dets.items():
            if only and it["set"] == "d14": continue
            for k, (bb, sc, kp) in enumerate(detect(det, im, up)[:4]):
                rec[v].append(dict(key=it["key"], k=k, bbox=bb.tolist(), score=sc, kps=kp.tolist())); crops[v].append(face_align.norm_crop(im, kp.astype(np.float32), 112))
        if i % 500 == 0: print(i, flush=True)
    pickle.dump(dict(items=its, rec=rec, stats=stats), open(os.path.join(OUT, "det.pkl"), "wb"))
    for v in dets: np.save(os.path.join(OUT, "crops_%s.npy" % v), np.stack(crops[v]))
    print({v: len(rec[v]) for v in rec}, "done", flush=True)


if __name__ == "__main__":
    main()
