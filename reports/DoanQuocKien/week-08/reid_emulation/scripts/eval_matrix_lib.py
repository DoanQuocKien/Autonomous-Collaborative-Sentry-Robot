"""Rank-1 matrix: encoders x (Market/MSMT17) x (clean / emulated / severe), full 100-id gallery and random 5-id galleries.
usage: python eval_matrix.py <repo_root> <work_dir>
"""
import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np

REPO = Path(sys.argv[1]); WORK = REPO / 'none'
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
    'x025_emul_ft': ('osnet_x0_25', Path(r'C:/Users/admin/AppData/Local/Temp/claude/7d42f4b8484190a4/4f2f325c-0570-4315-a36f-d2b20551fba5/scratchpad/reid_emul') / 'ft' / 'osnet_x0_25_emul_ft.pth'),
    'x025_emul_ft2': ('osnet_x0_25', Path(r'C:/Users/admin/AppData/Local/Temp/claude/7d42f4b8484190a4/4f2f325c-0570-4315-a36f-d2b20551fba5/scratchpad/reid_emul') / 'ft' / 'osnet_x0_25_emul_ft2.pth'),
    'x025_cloth_indep': ('osnet_x0_25', Path(r'C:/Users/admin/AppData/Local/Temp/claude/7d42f4b8484190a4/4f2f325c-0570-4315-a36f-d2b20551fba5/scratchpad/reid_emul/ft/osnet_x0_25_cloth_indep.pth')),
    'x10_msmt17': ('osnet_x1_0', next(EX.glob('osnet_x1_0_msmt17*.pth'))),
    'x10_ms_d_c': ('osnet_x1_0', EX / 'osnet_ms_d_c.pth.tar'),
}
SETS = {'market_clean': 'm100/clean', 'market_emul': 'm100/emul', 'market_severe': 'm100s/emul',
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




# ---- optional clothing masking (env MASK=1: clothes; MASK=2: clothes + shoes/bag/hat) ----
import os, hashlib
MASK = os.environ.get('MASK', '')
CLOTH = {'1': {4, 5, 6, 7, 8, 17}, '2': {1, 4, 5, 6, 7, 8, 9, 10, 16, 17}}
_seg, _cache = None, {}


def mask_crops(crops, classes):
    global _seg
    if _seg is None:
        from transformers import AutoModelForSemanticSegmentation
        _seg = AutoModelForSemanticSegmentation.from_pretrained('mattmdjaga/segformer_b2_clothes').to('cuda:0').eval()
    mean, std = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)
    out = [None] * len(crops)
    todo = []
    for i, c in enumerate(crops):
        k = (hashlib.md5(c.tobytes()).hexdigest(), MASK)
        if k in _cache:
            out[i] = _cache[k]
        else:
            todo.append((i, k))
    for b in range(0, len(todo), 32):
        part = todo[b:b + 32]
        x = np.stack([((cv2.cvtColor(cv2.resize(crops[i], (192, 384)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255 - mean) / std).transpose(2, 0, 1) for i, _ in part])
        with torch.inference_mode():
            lg = _seg(pixel_values=torch.from_numpy(x).to('cuda:0')).logits
            lab = torch.nn.functional.interpolate(lg, size=(384, 192), mode='bilinear').argmax(1).cpu().numpy()
        for (i, k), l in zip(part, lab):
            m = np.isin(l, list(classes))
            m = cv2.resize(m.astype(np.uint8), (crops[i].shape[1], crops[i].shape[0]), interpolation=cv2.INTER_NEAREST).astype(bool)
            im = crops[i].copy(); im[m] = 127
            _cache[k] = out[i] = im
    return out


_embed_raw = embed


def embed(arch, weights, crops):
    if MASK:
        crops = mask_crops(crops, CLOTH[MASK])
    return _embed_raw(arch, weights, crops)
