import json

import pytest

from sentry.perception.pose import LungeSettings
from tools import tune_d4


def session(split, growth=.5):
    onsets = [1+2*i for i in range(20)]
    rows = []
    for i in range(6501):
        t = i/10
        width = 100*(1+growth) if t in onsets else 100
        rows.append(dict(t=t, t_cap=t, seq=i, epoch=0, frame_size=[640, 480], bbox=[100, 80, 100+width, 280]))
    return dict(id=split, split=split, source='jetbot', rows=rows, intervals=[(50, 650)], onsets=onsets,
                commands={}, onset_reference='refined', hashes={})


def test_tuning_freezes_calibration_choice_before_heldout_and_requires_command_evidence(tmp_path, monkeypatch):
    calibration, heldout = session('calibration'), session('evaluation')
    manifest = tmp_path/'manifest.json'
    manifest.write_text('{}')
    monkeypatch.setattr(tune_d4, 'load_sessions', lambda *a: [calibration, heldout])
    report = tune_d4.run(manifest, tmp_path/'one.json', area_growth=[.4, .6])
    assert report['selected_settings']['area_growth'] == .4
    assert report['heldout']['recall'] == 1
    assert report['heldout_recall_and_false_trigger_limits_met']
    assert not report['t1_passed'] and report['heldout']['command_latency_samples'] == 0
    heldout['rows'] = session('evaluation', growth=0)['rows']
    second = tune_d4.run(manifest, tmp_path/'two.json', area_growth=[.4, .6])
    assert second['selected_settings'] == report['selected_settings']
    assert second['heldout']['recall'] == 0
    heldout['rows'] = session('evaluation')['rows']
    heldout['commands'] = {(0, int(t*10)): 55.0 for t in heldout['onsets']}
    third = tune_d4.run(manifest, tmp_path/'three.json', area_growth=[.4, .6])
    assert third['heldout']['command_latency_samples'] == 20
    assert third['heldout']['frame_to_command_max_upper_ms'] == 55
    assert third['t1_passed']  # Synthetic unit fixture only; no artifact is retained as T1 evidence.


def test_reviewed_sync_trace_joins_actual_frame_and_accounts_for_uncertainty(tmp_path):
    sync = tmp_path/'sync.json'
    sync.write_text(json.dumps(dict(epochs={'0':dict(offset_jetson_minus_laptop_s=-900., uncertainty_s=.005, valid_echoes=20)})))
    trace = tmp_path/'trace.json'
    trace.write_text(json.dumps(dict(kind='CAPTURE_TO_ACTUAL_COMMAND_SEND', reviewed=True, clock_basis='laptop_wall',
        clock_sync='sync.json', clock_sync_sha256=tune_d4.digest(sync), samples=[dict(epoch=0, seq=1, sent_local=1000.05)])))
    values, hashes = tune_d4.command_latencies(trace, [dict(epoch=0, seq=1, t_cap=100., t=1000.01)], tmp_path)
    assert values[(0, 1)] == pytest.approx(55)
    assert len(hashes) == 2
    sync.write_text('{}')
    with pytest.raises(ValueError, match='hash'):
        tune_d4.command_latencies(trace, [], tmp_path)


def test_unreviewed_or_empty_d4_does_not_pass(tmp_path):
    manifest = tmp_path/'d4.json'
    manifest.write_text(json.dumps(dict(kind='D4', reviewed=False, sessions=[])))
    with pytest.raises(ValueError, match='reviewed'):
        tune_d4.load_sessions(manifest, tmp_path)


def test_loader_validates_real_files_and_allows_csv_microsecond_rounding(tmp_path):
    import cv2
    import numpy as np
    from tools.label_events import EventRow, save_events
    recording = tmp_path/'recording'
    (recording/'jetbot').mkdir(parents=True)
    prediction = recording/'pose.jsonl'
    original, rows = [], []
    for i, t in enumerate((1000., 1000+59/30)):
        image = recording/'jetbot'/('%d.jpg' % i)
        cv2.imwrite(str(image), np.full((32, 32, 3), i*100, np.uint8))
        original.append(dict(seq=i, t_local=t, t_cap=t-1000, file=image.name, source='phone'))
        rows.append(dict(seq=i, t=t, t_cap=t-1000, epoch=0, image_sha256=tune_d4.digest(image)))
    metadata = recording/'jetbot_meta.jsonl'
    metadata.write_text('\n'.join(map(json.dumps, original))+'\n')
    prediction.write_text('\n'.join(map(json.dumps, rows))+'\n')
    (recording/'summary.json').write_text(json.dumps(dict(complete=True, frames=2,
        metadata_sha256=tune_d4.digest(metadata), outputs={'pose.jsonl': tune_d4.digest(prediction)})))
    save_events(recording/'events.csv', [EventRow(1, 'neg_start', '', 999.75, '', 0),
                                        EventRow(2, 'neg_end', '', rows[-1]['t']+.25, '', 1)])
    manifest = tmp_path/'manifest.json'
    manifest.write_text(json.dumps(dict(kind='D4', reviewed=True, sessions=[dict(id='p1', split='calibration', source='phone',
        labels_reviewed=True, recording='recording', predictions='recording/pose.jsonl', events='recording/events.csv')])))
    (loaded,) = tune_d4.load_sessions(manifest, tmp_path)
    assert loaded['intervals'] == [(1000, rows[-1]['t'])]
    assert loaded['clipped_negative_label_s'] == pytest.approx(.5, abs=1e-6)
    (recording/'jetbot/0.jpg').write_bytes(b'changed')
    with pytest.raises(ValueError, match='provenance'):
        tune_d4.load_sessions(manifest, tmp_path)


def test_negative_only_and_positive_only_labels_and_bad_clock():
    from tools.label_events import EventRow
    onset = EventRow(1, 'lunge', 'A', 10, '', 0)
    assert tune_d4._labels_on_recording([onset], 9, 11) == ([], 0.0, [onset])
    with pytest.raises(ValueError, match='outside'):
        tune_d4._labels_on_recording([onset], 11, 12)
    start = EventRow(1, 'neg_start', '', 10, '', 0)
    end = EventRow(2, 'neg_end', '', 20, '', 0)
    with pytest.raises(ValueError, match='no recording overlap'):
        tune_d4._labels_on_recording([start, end], 25, 30)
    with pytest.raises(ValueError, match='complete pairs'):
        tune_d4._labels_on_recording([start], 9, 11)
