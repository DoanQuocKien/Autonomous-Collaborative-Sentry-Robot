"""Build one person's OSNet-AIN body gallery for the robot-view lock recipe (tools.pursue_live --enrolled-dir, sentry/perception/lock_recipe.py).
Frames of ONE person from the Tower (door camera) -> largest person box of the door detector ([door_live] person_weights / person_confidence) ->
the whole visible-body box (head and chest at the door, as ident_r_door.door_crops) -> deployed OSNet extractor -> DIR/NAME.npz, key 'embeddings' (n, 512 unit vectors).
No image is written. Frames are picked evenly (deterministic); --seed is only stored in the npz for the record.
Run: PYTHONPATH=. python -m tools.build_body_gallery --frames data/door_recog/door_1114/DQK --person DQK [--out data/galleries/body_1215] [--n 20]"""
import argparse
from pathlib import Path

import cv2
import numpy as np


def pick_evenly(files, n):
    """n evenly spaced items of the sorted list (all of them when there are fewer)."""
    files = sorted(files)
    if n <= 0 or len(files) <= n:
        return files
    return [files[int(round(i))] for i in np.linspace(0, len(files) - 1, n)]


def save_gallery(out_dir, person, vectors, seed=1214):
    """-> path of <out_dir>/<person>.npz with 'embeddings' as unit rows (the format lock_recipe.load_galleries reads)."""
    v = np.asarray(vectors, np.float32).reshape(len(vectors), -1)
    if len(v) == 0:
        raise ValueError("no embeddings to save")
    v = v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    out = Path(out_dir) / (person + ".npz")
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, embeddings=v, seed=seed)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=Path, required=True, help="folder of Tower frames (jpg/png) of ONE person")
    ap.add_argument("--person", required=True)
    ap.add_argument("--out", type=Path, default=Path("data/galleries/body_1215"))
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1214)
    a = ap.parse_args(argv)
    files = pick_evenly([p for p in a.frames.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")], a.n)
    from sentry.config import DEFAULT_PATH, load
    from sentry.perception.obstacle import YOLOPredictor
    from sentry.perception.reid import OSNetEncoder, crop_person
    cfg = load(DEFAULT_PATH)
    rs, dl = cfg["reid"], cfg["door_live"]
    det = YOLOPredictor(Path(DEFAULT_PATH).resolve().parent / dl.get("person_weights", rs["person_weights"]),
                        dict(cfg["obstacle"], class_ids=[0], confidence=dl.get("person_confidence", rs["person_confidence"]), imgsz=rs["person_imgsz"], device=rs["person_device"]))
    enc = OSNetEncoder.from_config()
    crops, skipped = [], 0
    for f in files:
        img = cv2.imread(str(f))
        boxes = [d for d in det(img)] if img is not None else []
        if not boxes:
            skipped += 1
            continue
        d = max(boxes, key=lambda d: (d.xyxy[2] - d.xyxy[0]) * (d.xyxy[3] - d.xyxy[1]))
        c = crop_person(img, d.xyxy, 8, 8)
        if c is None:
            skipped += 1
        else:
            crops.append(c)
    if not crops:
        raise SystemExit("no person found in %d frames of %s" % (len(files), a.frames))
    out = save_gallery(a.out, a.person, enc.encode(crops), a.seed)
    print("%s: kept %d, skipped %d of %d frames -> %s" % (a.person, len(crops), skipped, len(files), out), flush=True)


if __name__ == "__main__":
    main()
