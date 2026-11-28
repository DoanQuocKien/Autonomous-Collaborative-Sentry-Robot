"""Clothes-changing evaluation on Real28 (28 real people, several outfits; never used for training): cloth-changing protocol
(gallery images with the query's identity AND outfit are removed), query = robot-view emulation (fisheye warp, lower crop, 60 px), gallery clean.
Reports rank-1 / mAP over all 28 ids and the mean rank-1 over random 5-id galleries (seeded).
usage: python eval_real28.py <repo_root> <real28_root> <out.json> [name=weights.pth ...]"""
import json, random, sys
from pathlib import Path
import cv2, numpy as np
REPO, R28, OUT = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.argv = [sys.argv[0], '', str(REPO)] + sys.argv[4:]          # finetune.py reads argv[2] as the repo root
sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
import finetune as F  # noqa: E402
import eval_matrix_lib as L  # noqa: E402
from sentry.config import DEFAULT_PATH, load  # noqa: E402
st = load(DEFAULT_PATH)['reid']
RES = REPO / 'reports/DoanQuocKien/week-08/reid_emulation/results'
ENC = {'ain_dg_default': ('osnet_ain_x1_0', REPO / st['ain_weights']), 'x025_market': ('osnet_x0_25', REPO / st['small_weights']),
       'pursuit_ft2': ('osnet_x0_25', RES / 'osnet_x0_25_emul_ft2.pth'), 'cloth_indep': ('osnet_x0_25', RES / 'osnet_x0_25_cloth_indep.pth'),
       'prcc_ft': ('osnet_x0_25', RES / 'osnet_x0_25_prcc_ft.pth')}
for a in sys.argv[3:]:
    n, w = a.split('='); ENC[n] = ('osnet_x0_25', Path(w))
def items(d):
    out = []
    for f in sorted((R28 / d).glob('*.jp*g')):
        i, cam, cl, _ = f.stem.split('_'); out.append((i, cl, f))
    return out
G, Q = items('gallery'), items('query')
rng = random.Random(0)
gal = [cv2.imread(str(f)) for _, _, f in G]
qry = [F.emulate(cv2.imread(str(f)), random.Random(k), 0.4, 60, False) for k, (_, _, f) in enumerate(Q)]
keep = [k for k, q in enumerate(qry) if q is not None]
res = {'gallery': len(G), 'queries': len(keep), 'ids': len({i for i, _, _ in G})}
gid, gcl = np.array([i for i, _, _ in G]), np.array([c for _, c, _ in G])
def score(sim, qs, mask_ids):
    r1, ap = [], []
    for row, k in zip(sim, qs):
        qi, qc = Q[k][0], Q[k][1]
        ok = np.isin(gid, mask_ids) & ~((gid == qi) & (gcl == qc))
        s, ids = row[ok], gid[ok]
        pos = ids == qi
        if not pos.any(): continue
        order = np.argsort(-s); hit = pos[order]
        r1.append(hit[0]); ap.append(float(np.mean([hit[:j + 1].sum() / (j + 1) for j in np.flatnonzero(hit)])))
    return float(np.mean(r1)), float(np.mean(ap)), len(r1)
allids = sorted(set(gid))
for name, (arch, w) in ENC.items():
    Vg, Vq = L.embed(arch, w, gal), L.embed(arch, w, [qry[k] for k in keep])
    sim = Vq @ Vg.T
    r1, mp, n = score(sim, keep, allids)
    draws = []
    for _ in range(100):
        pick = rng.sample(allids, 5); draws.append(score(sim, keep, pick)[0])
    res[name] = dict(rank1_28ids=r1, mAP_28ids=mp, rank1_random5=float(np.mean(draws)), n_queries=n)
    print(name, res[name], flush=True)
json.dump(res, open(OUT, 'w'), indent=1)
