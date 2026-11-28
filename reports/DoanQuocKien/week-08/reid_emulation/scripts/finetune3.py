"""Clothes-independent fine-tune: Market-train + MSMT17-train (<=12 imgs/id). Per image two views, both with clothing randomised
(SegFormer clothes mask: random recolour 50 % / grey-out 50 %, mask level 1 or 2) so identity must come from skin/hair/shoes/build:
  V1 = randomised clean view, V2 = robot-view emulation (fisheye warp, lower crop, downscale; severity alternates) of an independent randomisation.
Train ids are disjoint from the test ids of both datasets. Fixed epochs, no test-based selection.
usage: python finetune3.py <market_root> <repo_root> <work_dir> <msmt_root> [epochs] [seed] [arch: osnet_x0_25 | osnet_x1_0]
"""
import random
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import finetune as F   # parses argv[2] as the repo root


def job(a):
    src, dst, sev, seed = a
    e = F.emulate(cv2.imread(src), random.Random(seed), *((0.6, 40, True) if sev else (0.4, 60, False)))
    if e is None:
        return None
    cv2.imwrite(dst, e)
    return dst


def collect(market, msmt, cap=12, seed=0):
    rnd = random.Random(seed)
    items = [('m' + f.name[:4], str(f)) for f in sorted((market / 'bounding_box_train').glob('*.jpg'))]
    by = {}
    for line in open(msmt / 'list_train.txt'):
        p, _ = line.split()
        by.setdefault(p.split('/')[0], []).append(str(msmt / 'train' / p))
    for pid, fs in sorted(by.items()):
        rnd.shuffle(fs)
        items += [('s' + pid, f) for f in fs[:cap]]
    return items


def build(market, msmt, work, seed):
    import seg_mask as SM
    raw = collect(market, msmt, seed=seed)
    cls = {p: i for i, p in enumerate(sorted({p for p, _ in raw}))}
    v1d, v2src, v2d = work / 'tr3_v1', work / 'tr3_v2src', work / 'tr3_v2'
    for d in (v1d, v2src, v2d):
        d.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    jobs, v1 = [], []
    for b in range(0, len(raw), 64):
        part = raw[b:b + 64]
        imgs = [cv2.imread(f) for _, f in part]
        labs = SM.parse(imgs)
        for k, ((pid, f), im, lab) in enumerate(zip(part, imgs, labs)):
            i = b + k
            lvl = rng.choice((1, 2))
            a = SM.recolour(im, lab, rng, lvl) if rng.random() < 0.5 else SM.mask_gray(im, lab, lvl)
            c = SM.recolour(im, lab, rng, lvl) if rng.random() < 0.5 else SM.mask_gray(im, lab, lvl)
            p1, p2 = v1d / ('%d.jpg' % i), v2src / ('%d.jpg' % i)
            cv2.imwrite(str(p1), a)
            cv2.imwrite(str(p2), c)
            v1.append((str(p1), cls[pid]))
            jobs.append((str(p2), str(v2d / ('%d.jpg' % i)), i % 2, seed * 1000003 + i))
        if b % 3200 == 0:
            print('parsed', b, flush=True)
    with Pool(6) as pool:
        done = {d for d in pool.imap_unordered(job, jobs, chunksize=64) if d}
    v2 = [(d, cls[raw[int(Path(d).stem)][0]]) for d in done]
    return v1 + v2, len(cls)


def main():
    import torch
    import torchreid
    from sentry.config import DEFAULT_PATH, load
    from sentry.perception.reid import load_reid_state, preprocess
    market, work, msmt = Path(sys.argv[1]), Path(sys.argv[3]), Path(sys.argv[4])
    epochs = int(sys.argv[5]) if len(sys.argv) > 5 else 8
    seed = int(sys.argv[6]) if len(sys.argv) > 6 else 0
    arch = sys.argv[7] if len(sys.argv) > 7 else 'osnet_x0_25'
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    t0 = time.time()
    items, ncls = build(market, msmt, work, seed)
    print('train images', len(items), 'classes', ncls, 'build %.0fs' % (time.time() - t0), flush=True)
    settings = load(DEFAULT_PATH)['reid']
    init = F.REPO / settings['small_weights'] if arch == 'osnet_x0_25' else next((F.REPO / 'data/public/osnet_weights_extra').glob('osnet_x1_0_msmt17*.pth'))
    model = torchreid.models.build_model(name=arch, num_classes=ncls, pretrained=False)
    st = {k: v for k, v in load_reid_state(init).items() if not k.startswith('classifier.')}
    print('load', model.load_state_dict(st, strict=False), flush=True)
    dev = 'cuda:0'
    model.to(dev).train()
    bs = 64 if arch == 'osnet_x0_25' else 32
    opt = torch.optim.Adam(model.parameters(), lr=3e-4 if arch == 'osnet_x0_25' else 1.5e-4, weight_decay=5e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=opt.param_groups[0]['lr'], total_steps=epochs * (len(items) // bs))
    ce = torch.nn.CrossEntropyLoss(label_smoothing=0.1)
    rnd = random.Random(seed)
    for ep in range(epochs):
        rnd.shuffle(items)
        tot = n = 0
        for b in range(len(items) // bs):
            batch = items[b * bs:(b + 1) * bs]
            crops = []
            for p, _ in batch:
                im = cv2.imread(p)
                crops.append(np.ascontiguousarray(im[:, ::-1] if rnd.random() < 0.5 else im))
            x = torch.from_numpy(preprocess(crops, settings)).to(dev)
            y = torch.tensor([c for _, c in batch], device=dev)
            loss = ce(model(x), y)
            opt.zero_grad(); loss.backward(); opt.step(); sched.step()
            tot += float(loss); n += 1
        print('epoch %d loss %.3f t %.0fs' % (ep + 1, tot / n, time.time() - t0), flush=True)
        torch.save({'state_dict': model.state_dict()}, str(work / ('%s_cloth_indep.pth' % arch)))   # overwritten each epoch; final = last
    print('saved', flush=True)


if __name__ == '__main__':
    sys.path.insert(0, str(F.REPO))
    main()
