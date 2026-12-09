"""Clothes-change fine-tune on REAL outfit changes: PRCC train+val (same id in outfit 1 = cams A/B and outfit 2 = cam C, one label per person)
+ Market/MSMT17 train (<=12 imgs/id). Each image used clean and robot-view emulated (fisheye, lower crop, downscale). PRCC test ids and Market/MSMT test ids stay unseen.
Init: the Market osnet_x0_25 weights. Fixed epochs and seed, no test-based selection.
usage: python finetune4.py <market_root> <repo_root> <work_dir> <msmt_root> <prcc_rgb_root> [epochs] [seed] [vcclothes_train_dir]
With vcclothes_train_dir (files iiii-cc-kk-nn.jpg = id-cam-clothes-img, synthetic outfit changes, <=30 imgs/id) the checkpoint is osnet_x0_25_prcc_vc_ft.pth.
"""
import random, sys, time
from multiprocessing import Pool
from pathlib import Path
import cv2, numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import finetune as F      # parses argv[2] as repo root
import finetune3 as F3


def collect_prcc(root, cap=30, seed=0):
    rnd, items = random.Random(seed), []
    for split in ('train', 'val'):
        for d in sorted((root / split).iterdir()):
            fs = sorted(d.glob('*.jpg'))
            by = {c: [f for f in fs if f.name[0] == c] for c in 'ABC'}
            for c, l in by.items():
                rnd.shuffle(l)
                items += [('p' + d.name, str(f)) for f in l[:cap // 2 if c != 'C' else cap]]    # outfit 2 (cam C) weighted up
    return items


def collect_vc(root, cap=30, seed=0):
    rnd, by = random.Random(seed), {}
    for f in sorted(Path(root).glob('*.jpg')):
        by.setdefault(f.name[:4], []).append(str(f))
    items = []
    for pid, fs in sorted(by.items()):
        rnd.shuffle(fs)
        items += [('v' + pid, f) for f in fs[:cap]]
    return items


def main():
    import torch, torchreid
    from sentry.config import DEFAULT_PATH, load
    from sentry.perception.reid import load_reid_state, preprocess
    market, work, msmt, prcc = Path(sys.argv[1]), Path(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5])
    epochs = int(sys.argv[6]) if len(sys.argv) > 6 else 8
    seed = int(sys.argv[7]) if len(sys.argv) > 7 else 0
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    t0 = time.time()
    vc = Path(sys.argv[8]) if len(sys.argv) > 8 else None
    raw = F3.collect(market, msmt, seed=seed) + collect_prcc(prcc, seed=seed) + (collect_vc(vc, seed=seed) if vc else [])
    cls = {p: i for i, p in enumerate(sorted({p for p, _ in raw}))}
    d = work / ('tr4vc_emul' if vc else 'tr4_emul'); d.mkdir(parents=True, exist_ok=True)
    jobs = [(f, str(d / ('%d.jpg' % i)), i % 2, seed * 1000003 + i) for i, (_, f) in enumerate(raw)]
    with Pool(6) as pool:
        done = {x for x in pool.imap_unordered(F3.job, jobs, chunksize=64) if x}
    items = [(raw[i][1], cls[raw[i][0]]) for i in range(len(raw))] + [(x, cls[raw[int(Path(x).stem)][0]]) for x in done]
    print('train images', len(items), 'classes', len(cls), 'build %.0fs' % (time.time() - t0), flush=True)
    settings = load(DEFAULT_PATH)['reid']
    model = torchreid.models.build_model(name='osnet_x0_25', num_classes=len(cls), pretrained=False)
    st = {k: v for k, v in load_reid_state(F.REPO / settings['small_weights']).items() if not k.startswith('classifier.')}
    print('load', model.load_state_dict(st, strict=False), flush=True)
    dev, bs = 'cuda:0', 64
    model.to(dev).train()
    opt = torch.optim.Adam(model.parameters(), lr=3e-4, weight_decay=5e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=3e-4, total_steps=epochs * (len(items) // bs))
    ce, rnd = torch.nn.CrossEntropyLoss(label_smoothing=0.1), random.Random(seed)
    for ep in range(epochs):
        rnd.shuffle(items); tot = n = 0
        for b in range(len(items) // bs):
            batch = items[b * bs:(b + 1) * bs]
            crops = [np.ascontiguousarray(im[:, ::-1] if rnd.random() < 0.5 else im) for im in (cv2.imread(p) for p, _ in batch)]
            x = torch.from_numpy(preprocess(crops, settings)).to(dev)
            y = torch.tensor([c for _, c in batch], device=dev)
            loss = ce(model(x), y); opt.zero_grad(); loss.backward(); opt.step(); sched.step()
            tot += float(loss); n += 1
        print('epoch %d loss %.3f t %.0fs' % (ep + 1, tot / n, time.time() - t0), flush=True)
        torch.save({'state_dict': model.state_dict()}, str(work / ('osnet_x0_25_prcc_vc_ft.pth' if vc else 'osnet_x0_25_prcc_ft.pth')))
    print('saved', flush=True)


if __name__ == '__main__':
    sys.path.insert(0, str(F.REPO)); main()
