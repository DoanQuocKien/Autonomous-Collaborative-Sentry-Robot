"""Rank-1 matrix: encoders x (Market/MSMT17) x (clean / emulated / severe), full 100-id gallery and random 5-id galleries.
usage: python eval_matrix.py <repo_root> <work_dir>
"""
import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np

REPO, WORK = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(REPO))
import torch  # noqa: E402
import torchreid  # noqa: E402
from sentry.config import DEFAULT_PATH, load  # noqa: E402
from sentry.perception.reid import load_reid_state, normalize, preprocess  # noqa: E402
from tools.evaluate_reid import read_manifest, retrieval_scores  # noqa: E402

settings = load(DEFAULT_PATH)['reid']
EX = REPO / 'data' / 'public' / 'osnet_weights_extra'
ENC = {
    'ain_dg': ('osnet_ain_x1_0', REPO / settings['ain_weights']),
    'x025_market': ('osnet_x0_25', REPO / settings['small_weights']),
    'x025_emul_ft': ('osnet_x0_25', WORK / 'ft' / 'osnet_x0_25_emul_ft.pth'),
    'x025_emul_ft2': ('osnet_x0_25', WORK / 'ft' / 'osnet_x0_25_emul_ft2.pth'),
    'x025_cloth_indep': ('osnet_x0_25', Path(r'C:/Users/admin/AppData/Local/Temp/claude/7d42f4b8484190a4/4f2f325c-0570-4315-a36f-d2b20551fba5/scratchpad/reid_emul/ft/osnet_x0_25_cloth_indep.pth')),
    'x10_msmt17': ('osnet_x1_0', next(EX.glob('osnet_x1_0_msmt17*.pth'))),
    'x10_ms_d_c': ('osnet_x1_0', EX / 'osnet_ms_d_c.pth.tar'),
}
SETS = {'xview_market': 'm100/clean|m100/emul', 'xview_market_sev': 'm100/clean|m100s/emul',
        'xview_msmt': 'ms100/clean|ms100/emul', 'xview_msmt_sev': 'ms100/clean|ms100s/emul',
        'market_emul_k1': 'm100k1/emul', 'market_severe_k1': 'm100sk1/emul', 'msmt_emul_k1': 'ms100k1/emul', 'msmt_severe_k1': 'ms100sk1/emul',
        'market_emul_k2': 'm100k2/emul', 'market_severe_k2': 'm100sk2/emul', 'msmt_emul_k2': 'ms100k2/emul', 'msmt_severe_k2': 'ms100sk2/emul',
        'market_clean': 'm100/clean', 'market_emul': 'm100/emul', 'market_severe': 'm100s/emul',
        'msmt_clean': 'ms100/clean', 'msmt_emul': 'ms100/emul', 'msmt_severe': 'ms100s/emul'}


def embed(arch, weights, crops):
    m = torchreid.models.build_model(name=arch, num_classes=1000, pretrained=False)
    have = m.state_dict()
    st = {k: v for k, v in load_reid_state(weights).items() if k in have and not k.startswith('classifier.') and v.shape == have[k].shape}
    miss = [k for k in have if not k.startswith('classifier.') and not k.endswith('num_batches_tracked') and k not in st]
    if miss:
        raise ValueError('%s: %d backbone keys missing %s' % (weights.name, len(miss), miss[:3]))
    m.load_state_dict(st, strict=False)
    m.to('cuda:0').eval()
    out = []
    with torch.inference_mode():
        for i in range(0, len(crops), 32):
            x = torch.from_numpy(preprocess(crops[i:i + 32], settings)).to('cuda:0')
            out.append(m(x).float().cpu().numpy())
    return np.stack([normalize(v) for v in np.concatenate(out)])


def small_gallery(rows, vecs, k=5, draws=300, seed=0):
    rng = random.Random(seed)
    ids = sorted({r['identity'] for r in rows if r['partition'] == 'test'})
    vals = []
    for _ in range(draws):
        pick = set(rng.sample(ids, k))
        idx = [i for i, r in enumerate(rows) if r['partition'] == 'test' and r['identity'] in pick]
        sub = [dict(rows[i]) for i in idx]
        try:
            vals.append(retrieval_scores(sub + [], vecs[idx], 'test')['rank1'])
        except ValueError:
            continue
    return float(np.mean(vals)), len(vals)


import os
sys.path.insert(0, str(Path(__file__).parent))
import eval_matrix_lib as _L
embed = _L.embed
ONLY = os.environ.get('ONLY')
SETSEL = os.environ.get('SETS')
if SETSEL:
    SETS = {k: v for k, v in SETS.items() if k in SETSEL.split(',')}
OUT = WORK / ('matrix%s%s%s.json' % ('_' + ONLY if ONLY else '', '_mask' + os.environ['MASK'] if os.environ.get('MASK') else '', '_' + os.environ['TAG'] if os.environ.get('TAG') else ''))
res = {}
for sname, rel in SETS.items():
    if '|' in rel:          # cross-view: gallery rows from the first dir (door-style clean), query rows from the second (robot view)
        ga, qa = rel.split('|')
        rows = read_manifest(WORK / qa / 'manifest.csv')
        crops = [cv2.imread(str((WORK / (ga if r['role'] == 'gallery' else qa) / r['image']))) for r in rows]
    else:
        rows = read_manifest(WORK / rel / 'manifest.csv')
        crops = [cv2.imread(str(r['_path'])) for r in rows]
    for ename, (arch, w) in ENC.items():
        if ONLY and ename != ONLY:
            continue
        try:
            vecs = embed(arch, w, crops)
        except Exception as e:
            res.setdefault(ename, {})[sname] = 'ERR ' + str(e)[:80]
            continue
        full = retrieval_scores(rows, vecs, 'test')
        r5, n = small_gallery(rows, vecs)
        res.setdefault(ename, {})[sname] = dict(rank1_100=round(full['rank1'], 3), rank1_5ids=round(r5, 3))
        print(sname, ename, res[ename][sname], flush=True)
OUT.write_text(json.dumps(res, indent=1))
