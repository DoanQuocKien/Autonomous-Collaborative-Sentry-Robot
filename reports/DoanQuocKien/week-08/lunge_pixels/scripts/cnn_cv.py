# Leave-two-sets-out (15 folds) with a small temporal-stack CNN on grey crops. Reports per-fold scores; pooled oracle threshold in cnn_report.py.
import sys, json, itertools, numpy as np, torch, torch.nn as nn
seed = int(sys.argv[1]) if len(sys.argv) > 1 else 0
sys.argv = ['x']; exec(open('cv_all.py').read().split('tot_hit=0')[0])
Z = np.load('cnn_stacks.npz'); li, lx, ni, nx = Z['li'], Z['lx'], Z['ni'], Z['nx']
def net():
    def blk(i, o): return nn.Sequential(nn.Conv2d(i, o, 3, padding=1), nn.BatchNorm2d(o), nn.ReLU(), nn.MaxPool2d(2))
    return nn.Sequential(blk(19, 32), blk(32, 64), blk(64, 96), nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(96, 1))
def prep(x, train):          # x uint8 (B,10,48,48) -> (B,19,44,44)
    x = torch.from_numpy(x).float().cuda() / 255.0
    if train:
        dy, dx = np.random.randint(0, 5, 2); x = x[:, :, dy:dy + 44, dx:dx + 44]
        if np.random.rand() < 0.5: x = x.flip(3)
        x = x * (0.8 + 0.4 * torch.rand(len(x), 1, 1, 1, device='cuda'))
    else: x = x[:, :, 2:46, 2:46]
    return torch.cat([x - 0.5, (x[:, 1:] - x[:, :-1]) * 4], 1)
def train(X, y, epochs=12):
    torch.manual_seed(seed); np.random.seed(seed)
    m = net().cuda(); opt = torch.optim.Adam(m.parameters(), 1e-3, weight_decay=1e-4)
    P = np.where(y == 1)[0]; Nn = np.where(y == 0)[0]
    for ep in range(epochs):
        m.train(); idx = np.concatenate([np.repeat(P, 6), np.random.choice(Nn, min(len(Nn), 6 * len(P) * 3), replace=False)]); np.random.shuffle(idx)
        for b in range(0, len(idx), 128):
            j = idx[b:b + 128]; out = m(prep(X[j], True)).squeeze(1)
            loss = nn.functional.binary_cross_entropy_with_logits(out, torch.from_numpy(y[j]).float().cuda())
            opt.zero_grad(); loss.backward(); opt.step()
    return m
def score(m, X):
    m.eval(); o = []
    with torch.no_grad():
        for b in range(0, len(X), 512): o.append(torch.sigmoid(m(prep(X[b:b + 512], False)).squeeze(1)).cpu().numpy())
    return np.concatenate(o) if o else np.zeros(0)
res = []
for pair in itertools.combinations(range(6), 2):
    te_l = np.isin(fold_l, pair); te_n = np.isin(fold_n, pair)
    trL = [k for k, i in enumerate(li) if not te_l[i] and (pos[i] or neg_l[i])]
    trN = [k for k, i in enumerate(ni) if not te_n[i]]
    X = np.concatenate([lx[trL], nx[trN]]); y = np.concatenate([pos[li[trL]], np.zeros(len(trN), bool)]).astype(np.int64)
    m = train(X, y)
    tel = [k for k, i in enumerate(li) if te_l[i]]; ten = [k for k, i in enumerate(ni) if te_n[i]]
    res.append(dict(pair=[int(p) for p in pair], l_idx=li[tel].tolist(), l_sc=score(m, lx[tel]).tolist(), n_idx=ni[ten].tolist(), n_sc=score(m, nx[ten]).tolist()))
    print(pair, 'train pos', int(y.sum()), 'neg', int((y == 0).sum()), flush=True)
json.dump(res, open('cnn_res_s%d.json' % seed, 'w'))
