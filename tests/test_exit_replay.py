from dataclasses import replace
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from sentry.perception.tracker import PersonTrack, TrackingResult
from tools.exit_replay import replay, evaluate, digest


def test_private_esp32_replay_and_reviewed_truth_evaluation(tmp_path):
    data = tmp_path/'data'
    recording = data/'session'
    (recording/'esp32').mkdir(parents=True)
    vector = np.eye(1, 512, dtype=np.float32)[0]
    np.savez(data/'target.npz', vector=vector, model_id='test:weights-hash')
    gate = data/'gate.json'
    gate.write_text(json.dumps(dict(gate=dict(start=[.5, .1], end=[.5, .9], inside=[.2, .5]))))
    rows = []
    for i in range(3):
        name = '%06d.jpg' % i
        cv2.imwrite(str(recording/'esp32'/name), np.full((480, 640, 3), i, np.uint8))
        rows.append(dict(seq=i, file=name, t_local=1000+i*.2))
    metadata = recording/'esp32_meta.jsonl'
    metadata.write_text('\n'.join(map(json.dumps, rows))+'\n')

    class Tracker:
        index = 0
        def __call__(self, image, t):
            x = (.2, .35, .6)[self.index]*640
            self.index += 1
            person = PersonTrack(1, 0, (x-20, 100, x+20, 300), .9, vector)
            return TrackingResult(t, (person,), None, 'UNSET', 'test:weights-hash', 0)

    output = data/'predictions'
    summary = replay(recording, data/'target.npz', 'T1', gate, output, Tracker(), data)
    assert summary['complete'] and summary['events'] == 1
    truth = data/'truth.json'
    truth.write_text(json.dumps(dict(kind='ESP32_EXIT', reviewed=True, metadata_sha256=digest(metadata),
        reviewed_interval=[1000, 1000.4], events=[dict(t=1000.4, target_id='T1')])) )
    result = evaluate(truth, output, tmp_path/'metrics.json')
    assert result['recall'] == result['precision'] == 1 and result['t1_passed'] is None
    wrong = json.loads(truth.read_text())
    wrong['events'][0]['target_id'] = 'T2'
    truth.write_text(json.dumps(wrong))
    result = evaluate(truth, output, tmp_path/'wrong.json')
    assert result['false_positive'] == result['false_negative'] == 1
    with pytest.raises(FileExistsError):
        replay(recording, data/'target.npz', 'T1', gate, output, Tracker(), data)
    with pytest.raises(ValueError, match='data/'):
        replay(recording, data/'target.npz', 'T1', gate, tmp_path/'public', Tracker(), data)
    (output/'events.jsonl').write_text('')
    with pytest.raises(ValueError, match='hash'):
        evaluate(truth, output, tmp_path/'corrupt.json')
