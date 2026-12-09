"""Track-level scoring on real robot-view crops: mean of K consecutive crops (one pass = one track) vs the same-pass-type gallery.
Threshold = 99th percentile of impostor scores on s1 (same clothes); reports TAR/FAR after the clothes change (s2 vs s1 gallery) for K = 1, 4, 8, 16.
usage: python eval_track_pool.py <repo_root> <out.json>"""
import csv, json, sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
from sentry.config import DEFAULT_PATH, load  # noqa: E402
import eval_matrix_lib as L  # noqa: E402
st = load(DEFAULT_PATH)['reid']; R = REPO / 'reports/DoanQuocKien/week-08/reid_emulation/results'
ENC = {'ain_dg_default': ('osnet_ain_x1_0', REPO / st['ain_weights']), 'x025_market': ('osnet_x0_25', REPO / st['small_weights']),
       'pursuit_ft2': ('osnet_x0_25', R / 'osnet_x0_25_emul_ft2.pth'), 'prcc_ft': ('osnet_x0_25', R / 'osnet_x0_25_prcc_ft.pth')}
rows = []
for t in ('s1', 's1b', 's2'):
    d = REPO / 'data' / ('reid_1128_' + t)
    for r in csv.DictReader(open(d / 'manifest.csv', encoding='utf-8')):
        r['path'] = d / r['image']; rows.append(r)
crops = [cv2.imread(str(r['path'])) for r in rows]
u = lambda v: v / np.linalg.norm(v)
def pool(V, idx, K):
    out = []
    for b in range(0, len(idx) - K + 1, K):
        out.append(u(V[idx[b:b + K]].mean(0)))
    return np.array(out)
def sel(ses, role, who): return sorted([i for i, r in enumerate(rows) if r['session'] == ses and r['role'] == role and r['identity'] == who], key=lambda i: rows[i]['image'])
res = {}
for name, (arch, w) in ENC.items():
    V = L.embed(arch, w, crops); res[name] = {}
    for K in (1, 4, 8, 16):
        gal = {w_: pool(V, sel('s1', 'gallery', w_), K) for w_ in ('DQK', 'KR')}
        def scores(ses, role):
            pos, neg = [], []
            for who in ('DQK', 'KR'):
                q = pool(V, sel(ses, role, who), K)
                if not len(q): continue
                for other in ('DQK', 'KR'):
                    s = (q @ gal[other].T).max(1) if len(gal[other]) else np.array([])
                    (pos if other == who else neg).extend(s.tolist())
            return np.array(pos), np.array(neg)
        p1, n1 = scores('s1', 'query'); thr = float(np.percentile(n1, 99)) if len(n1) > 5 else float(n1.max())
        p2, n2 = scores('s2', 'query')
        res[name]['K%d' % K] = dict(thr=thr, n_pos=len(p2), n_neg=len(n2), TAR_s1=float((p1 > thr).mean()), TAR_s2=float((p2 > thr).mean()), FAR_s2=float((n2 > thr).mean()),
                                   AUC_s2=float((p2[:, None] > n2[None, :]).mean()) if len(p2) and len(n2) else None)
        print(name, 'K', K, {k: round(v, 3) if isinstance(v, float) else v for k, v in res[name]['K%d' % K].items()}, flush=True)
json.dump(res, open(sys.argv[2], 'w'), indent=1)
