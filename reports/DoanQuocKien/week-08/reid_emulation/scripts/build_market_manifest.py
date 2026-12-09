"""Build clean + robot-view-emulated Market-1501 manifests for tools.evaluate_reid (scratchpad experiment).

session = camera (c1-c3 -> calibration, c4-c6 -> test: whole sessions held out); entry = (id, camera, sequence);
per id and partition the first entry is the gallery, the others queries. Emulation: person pasted into a pinhole canvas at
an off-axis angle, re-projected through the calibrated equidistant fisheye (calib/camera.json), lower 60 % kept
(camera at 0.10 m sees legs/torso), downscaled to ~60 px height, JPEG q60. No upward tilt (documented limitation).
usage: python build_market_manifest.py <market_root> <repo_root> <out_dir> [n_ids] [seed]
"""
import csv
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

market, repo, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
n_ids = int(sys.argv[4]) if len(sys.argv) > 4 else 100
seed = int(sys.argv[5]) if len(sys.argv) > 5 else 0
PER_ENTRY = 6
import os
SEV = os.environ.get('SEVERE') == '1'      # keep lower 40 %, 40 px tall, horizontal motion blur
LOWER, HGT = (0.6, 40) if SEV else (0.4, 60)
MODE = os.environ.get('MODE', 'full')
MASKSRC = int(os.environ.get('MASKSRC', '0'))     # 1/2: grey out clothing (SegFormer) before emulating
if MASKSRC:
    sys.path.insert(0, str(Path(__file__).parent))
    import seg_mask as SM   # full | lower | down | fish
cam = json.loads((repo / 'calib' / 'camera.json').read_text())
K, D = np.array(cam['K']), np.array(cam['D'])[:4].reshape(4, 1)
W, H = cam['image_size']
FP = 309.0   # pinhole focal on the canvas, same scale as the fisheye centre

# map: fisheye pixel -> pinhole canvas pixel (valid inside ~75 deg)
uu, vv = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
pts = np.stack([uu.ravel(), vv.ravel()], 1).reshape(-1, 1, 2).astype(np.float64)
nrm = cv2.fisheye.undistortPoints(pts, K, D).reshape(H, W, 2)
CW, CH = 2560, 1920
MAPX = (nrm[..., 0] * FP + CW / 2).astype(np.float32)
MAPY = (nrm[..., 1] * FP + CH / 2).astype(np.float32)


def emulate(img, rng):
    if MODE in ('lower', 'down'):
        p = img[int(0.4 * img.shape[0]):] if MODE == 'lower' else img
        if MODE == 'down':
            p = cv2.resize(p, (max(8, int(p.shape[1] * 60 / p.shape[0])), 60), interpolation=cv2.INTER_AREA)
            p = cv2.imdecode(cv2.imencode('.jpg', p, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], 1)
        return p
    h, w = img.shape[:2]
    ph = int(rng.uniform(330, 520))                  # person height on the canvas (px) ~ 1.5-3 m
    pw = max(8, int(w * ph / h))
    person = cv2.resize(img, (pw, ph), interpolation=cv2.INTER_AREA)
    canvas = np.full((CH, CW, 3), 127, np.uint8)
    ang = np.deg2rad(rng.uniform(-45, 45))           # bearing off the optical axis
    cx = int(CW / 2 + FP * np.tan(ang)); cy = int(CH / 2 - 150)
    x0, y0 = cx - pw // 2, cy - ph // 2
    canvas[y0:y0 + ph, x0:x0 + pw] = person
    fish = cv2.remap(canvas, MAPX, MAPY, cv2.INTER_LINEAR, borderValue=(127, 127, 127))
    c = np.array([[[x0, y0]], [[x0 + pw, y0]], [[x0, y0 + ph]], [[x0 + pw, y0 + ph]]], np.float64)
    n = (c.reshape(-1, 2) - [CW / 2, CH / 2]) / FP
    f = cv2.fisheye.distortPoints(n.reshape(-1, 1, 2), K, D).reshape(-1, 2)
    fx0, fx1 = int(max(0, f[:, 0].min())), int(min(W, f[:, 0].max()))
    fy0, fy1 = int(max(0, f[:, 1].min())), int(min(H, f[:, 1].max()))
    if fx1 - fx0 < 10 or fy1 - fy0 < 10:
        return None
    patch = fish[fy0 + (0 if MODE == 'fish' else int(LOWER * (fy1 - fy0))):fy1, fx0:fx1]          # lower 60 %
    if patch.shape[0] < 8:
        return None
    if MODE == 'fish':
        return cv2.resize(patch, (max(8, int(patch.shape[1] * 128 / patch.shape[0])), 128))
    s = float(HGT) / patch.shape[0]
    patch = cv2.resize(patch, (max(8, int(patch.shape[1] * s)), HGT), interpolation=cv2.INTER_AREA)
    if SEV:
        patch = cv2.blur(patch, (5, 1))
    ok, buf = cv2.imencode('.jpg', patch, [cv2.IMWRITE_JPEG_QUALITY, 60])
    return cv2.imdecode(buf, 1)


rx = re.compile(r'^(\d{4})_c(\d)s(\d)_(\d+)_(\d+)\.jpg$')
by = defaultdict(lambda: defaultdict(list))        # id -> (cam,seq) -> files
DATASET = os.environ.get('DATASET', 'market')
CAMSPLIT = 3 if DATASET == 'market' else 7     # msmt17: 15 cameras, c1-c7 calibration, c8-c15 test
if DATASET == 'market':
    for p in sorted((market / 'bounding_box_test').glob('*.jpg')):
        m = rx.match(p.name)
        if m and m.group(1) != '0000':
            by[m.group(1)][(int(m.group(2)), m.group(3))].append(p)
else:
    for p in sorted((market / 'test').glob('*/*.jpg')):
        q = p.name.split('_')            # pid_idx_cam_dateperiod_..._.jpg
        by[q[0]][(int(q[2]), q[3])].append(p)
rng = random.Random(seed)
ids = sorted(by)
rng.shuffle(ids)
rows_clean, rows_emul, used, seen = [], [], 0, set()
for d in (out / 'clean', out / 'emul'):
    d.mkdir(parents=True, exist_ok=False)
for pid in ids:
    if used >= n_ids:
        break
    ents = {'calibration': [], 'test': []}
    for (c, s), files in by[pid].items():
        ents['calibration' if c <= CAMSPLIT else 'test'].append(((c, s), files))
    if any(len(v) < 2 for v in ents.values()):
        continue
    used += 1
    for part, lst in ents.items():
        lst.sort(key=lambda e: e[0])
        for k, ((c, s), files) in enumerate(lst):
            role = 'gallery' if k == 0 else 'query'
            sel = rng.sample(files, min(PER_ENTRY, len(files)))
            for p in sel:
                raw = p.read_bytes()
                if raw in seen:
                    continue          # MSMT17 holds byte-identical files
                seen.add(raw)
                img = cv2.imdecode(np.frombuffer(raw, np.uint8), 1)
                if MASKSRC:
                    img = SM.mask_gray(img, SM.parse([img])[0], MASKSRC)
                e = emulate(img, rng)
                if e is None:
                    continue
                sid = p.stem
                base = dict(sample_id=sid, identity=pid, image=sid + '.jpg', session='c%d' % c,
                            entry_id='%s_c%ds%s' % (pid, c, s), camera='c%d' % c, partition=part, role=role)
                shutil = cv2.imwrite(str(out / 'clean' / (sid + '.jpg')), img)
                cv2.imwrite(str(out / 'emul' / (sid + '.jpg')), e)
                rows_clean.append(base); rows_emul.append(base)
for name, rows in (('clean', rows_clean), ('emul', rows_emul)):
    with open(out / name / 'manifest.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, list(rows[0])); w.writeheader(); w.writerows(rows)
print('ids', used, 'samples', len(rows_clean))
