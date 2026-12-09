"""Fine-tune osnet_x0_25 on Market-train + MSMT17-train (<=12 imgs/id), each image clean + one emulated view (50 % severe).
Train ids are disjoint from the test ids of both datasets. Fixed epochs, no test-based selection.
usage: python finetune2.py <market_root> <repo_root> <work_dir> <msmt_root> [epochs] [seed]
"""
import json, random, sys, time
from multiprocessing import Pool
from pathlib import Path
import cv2, numpy as np
sys.argv_backup = list(sys.argv)
import finetune as F   # parses argv[2] as repo root; same layout


def job(a):
    src, dst, seed, sev = a
    rng = random.Random(seed)
    e = F.emulate(cv2.imread(src), rng, *( (0.6, 40, True) if sev else (0.4, 60, False)))
    if e is None:
        return None
    cv2.imwrite(dst, e)
    return dst


def collect(market, msmt, cap=12, seed=0):
    rnd = random.Random(seed)
    items = []
    for f in sorted((market / 'bounding_box_train').glob('*.jpg')):
        items.append(('m' + f.name[:4], str(f)))
    by = {}
    for line in open(msmt / 'list_train.txt'):
        p, _ = line.split()
        by.setdefault(p.split('/')[0], []).append(str(msmt / 'train' / p))
    for pid, fs in sorted(by.items()):
        rnd.shuffle(fs)
        items += [('s' + pid, f) for f in fs[:cap]]
    return items


def build(market, msmt, work, seed):
    raw = collect(market, msmt)
    cls = {p: i for i, p in enumerate(sorted({p for p, _ in raw}))}
    out = work / 'train_emul2'; out.mkdir(parents=True, exist_ok=True)
    jobs = [(f, str(out / ('%d_%s' % (i, Path(f).name))), seed * 1000003 + i, i % 2) for i, (_, f) in enumerate(raw)]
    with Pool(6) as pool:
        done = {d for d in pool.imap_unordered(job, jobs, chunksize=64) if d}
    items = [(d, cls[raw[int(Path(d).name.split('_', 1)[0])][0]]) for d in done]
    items += [(f, cls[p]) for p, f in raw]
    return items, len(cls)


def main():
    import torch, torchreid
    from sentry.config import DEFAULT_PATH, load
    from sentry.perception.reid import load_reid_state, preprocess
    market, work, msmt = Path(sys.argv[1]), Path(sys.argv[3]), Path(sys.argv[4])
    epochs = int(sys.argv[5]) if len(sys.argv) > 5 else 8
    seed = int(sys.argv[6]) if len(sys.argv) > 6 else 0
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    t0 = time.time()
    items, ncls = build(market, msmt, work, seed)
    print('train images', len(items), 'classes', ncls, 'build %.0fs' % (time.time() - t0), flush=True)
    settings = load(DEFAULT_PATH)['reid']
    model = torchreid.models.build_model(name='osnet_x0_25', num_classes=ncls, pretrained=False)
    st = {k: v for k, v in load_reid_state(F.REPO / settings['small_weights']).items() if not k.startswith('classifier.')}
    print('load', model.load_state_dict(st, strict=False), flush=True)
    dev = 'cuda:0'; model.to(dev).train()
    opt = torch.optim.Adam(model.parameters(), lr=3e-4, weight_decay=5e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=3e-4, total_steps=epochs * (len(items) // 64))
    ce = torch.nn.CrossEntropyLoss(label_smoothing=0.1)
    rnd = random.Random(seed)
    for ep in range(epochs):
        rnd.shuffle(items); tot = n = 0
        for b in range(len(items) // 64):
            batch = items[b * 64:(b + 1) * 64]
            crops = []
            for p, _ in batch:
                im = cv2.imread(p)
                crops.append(np.ascontiguousarray(im[:, ::-1] if rnd.random() < 0.5 else im))
            x = torch.from_numpy(preprocess(crops, settings)).to(dev)
            y = torch.tensor([c for _, c in batch], device=dev)
            loss = ce(model(x), y); opt.zero_grad(); loss.backward(); opt.step(); sched.step()
            tot += float(loss); n += 1
        print('epoch %d loss %.3f t %.0fs' % (ep + 1, tot / n, time.time() - t0), flush=True)
    torch.save({'state_dict': model.state_dict()}, str(work / 'osnet_x0_25_emul_ft2.pth'))
    print('saved', flush=True)


if __name__ == '__main__':
    sys.path.insert(0, str(F.REPO))
    main()
