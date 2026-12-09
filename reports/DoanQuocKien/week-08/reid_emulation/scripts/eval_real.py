"""Real robot-view crops (2 identities, s1 -> s2 clothes change): rank-1, AUC, TAR at s1-calibrated threshold.
usage: python eval_real.py <repo_root> <out.json>   (manifests data/reid_1128_{s1,s1b,s2}; faces stay in data/)"""
import csv, json, sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
from sentry.config import DEFAULT_PATH, load  # noqa: E402
import eval_matrix_lib as L  # noqa: E402
st = load(DEFAULT_PATH)['reid']
EX = REPO / 'data' / 'public' / 'osnet_weights_extra'
R = REPO / 'reports/DoanQuocKien/week-08/reid_emulation/results'
ENC = {'ain_dg_default': ('osnet_ain_x1_0', REPO / st['ain_weights']), 'x025_market': ('osnet_x0_25', REPO / st['small_weights']),
       'pursuit_ft2': ('osnet_x0_25', R / 'osnet_x0_25_emul_ft2.pth'), 'cloth_indep': ('osnet_x0_25', R / 'osnet_x0_25_cloth_indep.pth'), 'prcc_ft': ('osnet_x0_25', R / 'osnet_x0_25_prcc_ft.pth')}
rows = []
for t in ('s1', 's1b', 's2'):
    d = REPO / 'data' / ('reid_1128_' + t)
    for r in csv.DictReader(open(d / 'manifest.csv', encoding='utf-8')):
        r['path'] = d / r['image']; rows.append(r)
crops = [cv2.imread(str(r['path'])) for r in rows]
def sel(ses, role): return [i for i, r in enumerate(rows) if r['session'] == ses and r['role'] == role]
def rank1(V, g, q):
    ids = np.array([rows[i]['identity'] for i in g]); out = []
    for i in q:
        s = V[g] @ V[i]
        out.append(ids[int(np.argmax(s))] == rows[i]['identity'])
    return float(np.mean(out))
def pairs(V, a, b):
    pos, neg = [], []
    for i in a:
        s = V[b] @ V[i]
        for j, v in zip(b, s):
            (pos if rows[i]['identity'] == rows[j]['identity'] else neg).append(float(v))
    return np.array(pos), np.array(neg)
def auc(p, n): return float((p[:, None] > n[None, :]).mean()) if len(p) and len(n) else None
res = {'n_crops': len(rows), 'per_role': {'%s_%s' % k: len(sel(*k)) for k in [('s1','gallery'),('s1','query'),('s2','gallery'),('s2','query')]}}
for name, (arch, w) in ENC.items():
    V = L.embed(arch, w, crops)
    g1, q1, g2, q2 = sel('s1','gallery'), sel('s1','query'), sel('s2','gallery'), sel('s2','query')
    p1, n1 = pairs(V, q1, g1)                       # same clothes: calibration
    thr = float(np.percentile(n1, 99))              # FAR 1 % on s1
    p2, n2 = pairs(V, q2, g1)                       # clothes change: s2 query vs s1 gallery
    p3, n3 = pairs(V, q2, g2)                       # new clothes both sides
    res[name] = dict(rank1_s1_same=rank1(V, g1, q1), rank1_s1gal_s2query=rank1(V, g1, q2), rank1_s2_same=rank1(V, g2, q2),
                     auc_s1_same=auc(p1, n1), auc_s1gal_s2query=auc(p2, n2), auc_s2_same=auc(p3, n3), thr_far1_on_s1=thr,
                     TAR_at_thr_s1_same=float((p1 > thr).mean()), TAR_at_thr_clothes_change=float((p2 > thr).mean()),
                     FAR_at_thr_clothes_change=float((n2 > thr).mean()))
    print(name, json.dumps(res[name]), flush=True)
json.dump(res, open(sys.argv[2], 'w'), indent=1)
