from pathlib import Path
import csv
import hashlib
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
        f = rec / 'jetbot' / ('%06d.jpg' % i)
        cv2.imwrite(str(f), np.full((480, 640, 3), i * 10, np.uint8))
        meta.append({'seq': i, 't_cap': 5.0 + i, 't_local': 100.0 + i, 'file': f.name})
        # frame 3: two people, frame 5: box touches the border
        pl.append({'t': 100.0 + i, 't_cap': 5.0 + i, 'seq': i, 'epoch': 0, 'image_sha256': hashlib.sha256(f.read_bytes()).hexdigest(),
                   'frame_size': [640, 480], 'people_count': 2 if i == 3 else 1,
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


def test_seq_reset_binds_exact_frame_and_rejects_mismatch(tmp_path):
    # camera restart: two distinct frames both with seq 0; the pose row of the SECOND must export the second image
    rec, pose = tmp_path / 'rec', tmp_path / 'pose'
    (rec / 'jetbot').mkdir(parents=True)
    pose.mkdir()
    meta, pl = [], []
    for i, (seq, val) in enumerate([(0, 40), (0, 200)]):
        f = rec / 'jetbot' / ('%06d.jpg' % i)
        cv2.imwrite(str(f), np.full((480, 640, 3), val, np.uint8))
        meta.append({'seq': seq, 't_cap': 1.0, 't_local': 100.0 + i, 'file': f.name})
        pl.append({'t': 100.0 + i, 't_cap': 1.0, 'seq': seq, 'epoch': i, 'image_sha256': hashlib.sha256(f.read_bytes()).hexdigest(),
                   'frame_size': [640, 480], 'people_count': 1, 'bbox': [200, 50, 300, 300]})
    (rec / 'jetbot_meta.jsonl').write_text('\n'.join(json.dumps(m) for m in meta))
    (pose / 'strikes.jsonl').write_text(json.dumps(pl[1]))
    lab = tmp_path / 'labels.csv'
    lab.write_text('t_start,t_end,identity,session,entry_id,camera,partition,role\n101,102,B,s1,e2,jetbot,test,query\n')
    rows = export(rec, pose, read_labels(lab), tmp_path / 'out', every=1)
    crop = cv2.imread(str(tmp_path / 'out' / rows[0]['image']))
    assert len(rows) == 1 and abs(int(crop.mean()) - 200) < 5
    pl[1]['image_sha256'] = '0' * 64                   # image replaced after the pose pass
    (pose / 'strikes.jsonl').write_text(json.dumps(pl[1]))
    with pytest.raises(ValueError):
        export(rec, pose, read_labels(lab), tmp_path / 'out2', every=1)
    pl[1]['t_cap'] = 2.0                               # pose row from another recording
    (pose / 'strikes.jsonl').write_text(json.dumps(pl[1]))
    with pytest.raises(ValueError):
        export(rec, pose, read_labels(lab), tmp_path / 'out3', every=1)


def test_bad_partition_rejected(tmp_path):
    p = tmp_path / 'l.csv'
    p.write_text('t_start,t_end,identity,session,entry_id,camera,partition,role\n1,2,A,s,e,c,train,query\n')
    with pytest.raises(ValueError):
        read_labels(p)


def test_export_rejects_a_trackable_destination_without_creating_it():
    import pytest
    from tools import reid_export
    out = Path(reid_export.__file__).resolve().parent.parent / 'reports' / 'tmp_reid_export_must_not_exist'
    with pytest.raises(ValueError, match='git-ignored'):
        reid_export.export('nowhere', 'nowhere', [], out)
    assert not out.exists()
