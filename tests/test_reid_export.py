import csv
import json

import cv2
import numpy as np
import pytest

from tools.reid_export import export, read_labels


def _make(tmp_path):
    rec = tmp_path / 'rec'
    (rec / 'jetbot').mkdir(parents=True)
    pose = tmp_path / 'pose'
    pose.mkdir()
    meta, pl = [], []
    for i in range(12):
        cv2.imwrite(str(rec / 'jetbot' / ('%06d.jpg' % i)), np.full((480, 640, 3), i * 10, np.uint8))
        meta.append({'seq': i, 'file': '%06d.jpg' % i})
        # frame 3: two people, frame 5: box touches the border
        pl.append({'t': 100.0 + i, 'seq': i, 'frame_size': [640, 480], 'people_count': 2 if i == 3 else 1,
                   'bbox': [0, 50, 100, 300] if i == 5 else [200, 50, 300, 300]})
    (rec / 'jetbot_meta.jsonl').write_text('\n'.join(json.dumps(m) for m in meta))
    (pose / 'strikes.jsonl').write_text('\n'.join(json.dumps(p) for p in pl))
    lab = tmp_path / 'labels.csv'
    lab.write_text('t_start,t_end,identity,session,entry_id,camera,partition,role\n'
                   '100,112,DQK,s1,e1,jetbot,test,query\n')
    return rec, pose, lab


def test_export_filters_and_manifest(tmp_path):
    rec, pose, lab = _make(tmp_path)
    rows = export(rec, pose, read_labels(lab), tmp_path / 'out', every=1)
    assert len(rows) == 10                              # 12 minus the two-person and the border frame
    got = list(csv.DictReader(open(tmp_path / 'out' / 'manifest.csv')))
    assert got[0]['identity'] == 'DQK' and (tmp_path / 'out' / got[0]['image']).exists()
    with pytest.raises(FileExistsError):
        export(rec, pose, read_labels(lab), tmp_path / 'out')   # never overwrites


def test_bad_partition_rejected(tmp_path):
    p = tmp_path / 'l.csv'
    p.write_text('t_start,t_end,identity,session,entry_id,camera,partition,role\n1,2,A,s,e,c,train,query\n')
    with pytest.raises(ValueError):
        read_labels(p)
