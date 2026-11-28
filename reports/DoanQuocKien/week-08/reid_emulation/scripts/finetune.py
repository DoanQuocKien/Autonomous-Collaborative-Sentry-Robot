"""Fine-tune osnet_x0_25 on emulated robot-view crops of Market-1501 *train* ids (disjoint from the 100 test ids), then score once.
usage: python finetune.py <market_root> <repo_root> <work_dir> [epochs] [seed]
Test protocol = the m100 manifests (never used for selection: fixed epochs, single evaluation).
"""
import json
import random
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)
REPO = Path(sys.argv[2])
cam = json.loads((REPO / 'calib' / 'camera.json').read_text())
K, D = np.array(cam['K']), np.array(cam['D'])[:4].reshape(4, 1)
W, H = cam['image_size']
FP, CW, CH = 309.0, 2560, 1920
uu, vv = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
_n = cv2.fisheye.undistortPoints(np.stack([uu.ravel(), vv.ravel()], 1).reshape(-1, 1, 2).astype(np.float64), K, D).reshape(H, W, 2)
MAPX = (_n[..., 0] * FP + CW / 2).astype(np.float32)
MAPY = (_n[..., 1] * FP + CH / 2).astype(np.float32)


def emulate(img, rng, lower=0.4, hgt=60, blur=False):
    h, w = img.shape[:2]
    ph = int(rng.uniform(330, 520)); pw = max(8, int(w * ph / h))
    person = cv2.resize(img, (pw, ph), interpolation=cv2.INTER_AREA)
    canvas = np.full((CH, CW, 3), 127, np.uint8)
    ang = np.deg2rad(rng.uniform(-45, 45))
    cx = int(CW / 2 + FP * np.tan(ang)); cy = int(CH / 2 - 150)
    x0, y0 = cx - pw // 2, cy - ph // 2
    canvas[y0:y0 + ph, x0:x0 + pw] = person
    fish = cv2.remap(canvas, MAPX, MAPY, cv2.INTER_LINEAR, borderValue=(127, 127, 127))
    c = np.array([[x0, y0], [x0 + pw, y0], [x0, y0 + ph], [x0 + pw, y0 + ph]], np.float64)
    f = cv2.fisheye.distortPoints(((c - [CW / 2, CH / 2]) / FP).reshape(-1, 1, 2), K, D).reshape(-1, 2)
    fx0, fx1 = int(max(0, f[:, 0].min())), int(min(W, f[:, 0].max()))
    fy0, fy1 = int(max(0, f[:, 1].min())), int(min(H, f[:, 1].max()))
    if fx1 - fx0 < 10 or fy1 - fy0 < 10:
        return None
    patch = fish[fy0 + int(lower * (fy1 - fy0)):fy1, fx0:fx1]
    if patch.shape[0] < 8:
        return None
    patch = cv2.resize(patch, (max(8, int(patch.shape[1] * hgt / patch.shape[0])), hgt), interpolation=cv2.INTER_AREA)
    if blur:
        patch = cv2.blur(patch, (5, 1))
    return cv2.imdecode(cv2.imencode('.jpg', patch, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], 1)


def job(a):
    src, dst, seed = a
    e = emulate(cv2.imread(src), random.Random(seed))
    if e is None:
        return None
    cv2.imwrite(dst, e)
    return dst


def build(market, work, seed):
    files = sorted((market / 'bounding_box_train').glob('*.jpg'))
    pids = {p: i for i, p in enumerate(sorted({f.name[:4] for f in files}))}
    out = work / 'train_emul'; out.mkdir(parents=True, exist_ok=True)
    jobs = [(str(f), str(out / ('%d_%s' % (v, f.name))), seed * 1000003 + v * 7919 + i)
            for v in range(2) for i, f in enumerate(files)]
    with Pool(6) as pool:
        done = [d for d in pool.imap_unordered(job, jobs, chunksize=64) if d]
    items = [(d, pids[Path(d).name.split('_', 1)[1][:4]]) for d in done]
    items += [(str(f), pids[f.name[:4]]) for f in files]          # clean originals too
    return items, len(pids)


def main():
    import torch
    import torchreid
    from sentry.config import DEFAULT_PATH, load
    from sentry.perception.reid import OSNetEncoder, preprocess
    from tools.evaluate_reid import evaluate_vectors, read_manifest
    market, work = Path(sys.argv[1]), Path(sys.argv[3])
    epochs = int(sys.argv[4]) if len(sys.argv) > 4 else 10
    seed = int(sys.argv[5]) if len(sys.argv) > 5 else 0
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    items, ncls = build(market, work, seed)
    print('train images', len(items), 'classes', ncls, 'build %.0fs' % (time.time() - t0), flush=True)
    settings = load(DEFAULT_PATH)['reid']
    base_w = REPO / settings['small_weights']
    model = torchreid.models.build_model(name='osnet_x0_25', num_classes=ncls, pretrained=False)
    from sentry.perception.reid import load_reid_state
    st = {k: v for k, v in load_reid_state(base_w).items() if not k.startswith('classifier.')}
    print('load', model.load_state_dict(st, strict=False), flush=True)
    dev = 'cuda:0'
    model.to(dev).train()
    opt = torch.optim.Adam(model.parameters(), lr=3e-4, weight_decay=5e-4)
    steps = epochs * (len(items) // 64)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=3e-4, total_steps=steps)
    ce = torch.nn.CrossEntropyLoss(label_smoothing=0.1)
    rnd = random.Random(seed)
    for ep in range(epochs):
        rnd.shuffle(items)
        tot, n = 0.0, 0
        for b in range(len(items) // 64):
            batch = items[b * 64:(b + 1) * 64]
            crops = []
            for p, _ in batch:
                im = cv2.imread(p)
                if rnd.random() < 0.5:
                    im = im[:, ::-1]
                crops.append(np.ascontiguousarray(im))
            x = torch.from_numpy(preprocess(crops, settings)).to(dev)
            y = torch.tensor([c for _, c in batch], device=dev)
            loss = ce(model(x), y)
            opt.zero_grad(); loss.backward(); opt.step(); sched.step()
            tot += float(loss); n += 1
        print('epoch %d loss %.3f t %.0fs' % (ep + 1, tot / n, time.time() - t0), flush=True)
    wp = work / 'osnet_x0_25_emul_ft.pth'
    torch.save({'state_dict': model.state_dict()}, str(wp))
    res = {}
    for name, w in (('baseline', base_w), ('finetuned', wp)):
        enc = OSNetEncoder('osnet_x0_25', w, settings)
        for view in ('clean', 'emul'):
            rows = read_manifest(work.parent / 'm100' / view / 'manifest.csv')
            crops = [cv2.imread(str(r['_path'])) for r in rows]
            vec = np.concatenate([enc.encode(crops[i:i + 16]) for i in range(0, len(crops), 16)])
            r = evaluate_vectors(rows, vec, settings)
            res['%s_%s' % (name, view)] = dict(test_rank1=r['test']['rank1'], cmc=r['test']['cmc_by_identity'],
                                               cal_rank1=r['calibration']['rank1'], tar=r['test_at_frozen_threshold']['tar'],
                                               far=r['test_at_frozen_threshold']['far'])
            print(name, view, res['%s_%s' % (name, view)], flush=True)
    (work / 'ft_result.json').write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    sys.path.insert(0, str(REPO))
    main()
