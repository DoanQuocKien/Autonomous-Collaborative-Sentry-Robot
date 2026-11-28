"""Cut labelled person crops from a recording + its pose pass into a manifest for tools.evaluate_reid.

labels CSV (header): t_start,t_end,identity,session,entry_id,camera,partition,role   (t_local seconds, as in segments.csv)
Only frames with exactly one person and a box clear of the image border are exported (a cut-off body is a different
distribution). Crops are the raw bbox (evaluate_reid pads/resizes itself). Output stays under data/ (faces: never commit).
python -m tools.reid_export --recording data/D4 --pose data/D4/pose-neg --labels labels.csv --out data/reid_1128 --every 4
"""
import argparse
import csv
import json
from pathlib import Path

import cv2

FIELDS = ['sample_id', 'identity', 'image', 'session', 'entry_id', 'camera', 'partition', 'role']


def read_labels(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r['t_start'], r['t_end'] = float(r['t_start']), float(r['t_end'])
        if r['partition'] not in ('calibration', 'test') or r['role'] not in ('query', 'gallery'):
            raise ValueError('partition calibration/test and role query/gallery required: %r' % r)
    return rows


def border_clear(bb, size, margin=4):
    w, h = size
    return bb[0] > margin and bb[1] > margin and bb[2] < w - margin and bb[3] < h - margin


def export(recording, pose, labels, out, every=4):
    recording, out = Path(recording), Path(out)
    meta = {}
    for line in open(recording / 'jetbot_meta.jsonl', encoding='utf-8'):
        r = json.loads(line)
        meta[r['seq']] = r['file']
    out.mkdir(parents=True, exist_ok=False)          # never overwrite a previous export
    rows, counts = [], {}
    for line in open(Path(pose) / 'strikes.jsonl', encoding='utf-8'):
        r = json.loads(line)
        if r['people_count'] != 1 or not border_clear(r['bbox'], r['frame_size']):
            continue
        for lab in labels:
            if lab['t_start'] <= r['t'] < lab['t_end']:
                key = (lab['identity'], lab['entry_id'])
                counts[key] = counts.get(key, 0) + 1
                if counts[key] % every:
                    break
                img = cv2.imread(str(recording / 'jetbot' / meta[r['seq']]))
                x0, y0, x1, y1 = [int(round(v)) for v in r['bbox']]
                name = '%s_%s_%06d.jpg' % (lab['identity'], lab['entry_id'], r['seq'])
                cv2.imwrite(str(out / name), img[y0:y1, x0:x1])
                rows.append({'sample_id': name[:-4], 'identity': lab['identity'], 'image': name, 'session': lab['session'],
                             'entry_id': lab['entry_id'], 'camera': lab['camera'], 'partition': lab['partition'], 'role': lab['role']})
                break
    with open(out / 'manifest.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    return rows


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--recording', required=True)
    ap.add_argument('--pose', required=True)
    ap.add_argument('--labels', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--every', type=int, default=4)
    a = ap.parse_args()
    rows = export(a.recording, a.pose, read_labels(a.labels), a.out, a.every)
    ids = sorted({r['identity'] for r in rows})
    print('%d crops, identities %s -> %s' % (len(rows), ids, Path(a.out) / 'manifest.csv'))
