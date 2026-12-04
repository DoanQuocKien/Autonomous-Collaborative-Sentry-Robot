"""ESP32 exit replay/evaluation. Raw images, references and predictions stay in data/."""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path

import cv2
import numpy as np

from sentry.config import DEFAULT_PATH
from sentry.perception.exit import DoorGate, ExitDetector, ExitSettings
from sentry.perception.reid import normalize
from sentry.perception.tracker import PersonTracker

ROOT = DEFAULT_PATH.parent


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(value, indent=2, allow_nan=False)+'\n')


def private(path, data_root=None):
    p = Path(path).resolve()
    if not p.is_relative_to(Path(data_root or ROOT/'data').resolve()):
        raise ValueError('private recordings/references/predictions must stay under data/')
    return p


def replay(recording, target, target_id, gate, out, tracker=None, data_root=None):
    recording, target, out = (private(p, data_root) for p in (recording, target, out))
    if out.exists():
        raise FileExistsError('choose a fresh private output directory')
    gate = Path(gate)
    g = json.loads(gate.read_text(encoding='utf-8'))
    detector = ExitDetector(DoorGate(**g['gate']), ExitSettings(**g.get('settings', {})))
    with np.load(target, allow_pickle=False) as values:
        vector, model_id = normalize(values['vector']), str(values['model_id'].item())
    detector.set_target(target_id, vector, model_id)
    tracker = tracker or PersonTracker.from_config(architecture=model_id.split(':')[0])
    metadata = recording/'esp32_meta.jsonl'
    hashes = dict(metadata=digest(metadata), target=digest(target), gate=digest(gate))
    rows = [json.loads(line) for line in metadata.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
    if not rows:
        raise ValueError('nonempty ESP32 recording required')
    seen, previous_t = set(), None
    for row in rows:
        name, t, seq = row['file'], row['t_local'], row['seq']
        if (not isinstance(name, str) or Path(name).name != name or name in seen
                or isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t)
                or previous_t is not None and t <= previous_t or type(seq) is not int or seq < 0):
            raise ValueError('unique leaf image names, increasing wall time and integer seq required')
        path = (recording/'esp32'/name).resolve()
        if not path.is_relative_to(recording/'esp32') or not path.is_file():
            raise ValueError('missing/private image path escapes recording')
        row['image_sha256'] = digest(path)
        seen.add(name)
        previous_t = t
    out.mkdir(parents=True)
    count, previous_seq, times = 0, None, []
    reasons = Counter()
    with (out/'events.jsonl').open('x', encoding='utf-8') as events, (out/'frames.jsonl').open('x', encoding='utf-8') as frames:
        for row in rows:
            content = (recording/'esp32'/row['file']).read_bytes()
            if hashlib.sha256(content).hexdigest() != row['image_sha256']:
                raise ValueError('image changed after audit')
            image = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise ValueError('unreadable image')
            if previous_seq is not None and row['seq'] <= previous_seq:
                tracker.reset()
            result = tracker(image, row['t_local'])
            event = detector.update(result, (image.shape[1], image.shape[0]), row['seq'])
            reasons[detector.reason] += 1
            if event is not None:
                events.write(json.dumps(asdict(event), allow_nan=False)+'\n')
                count += 1
            frames.write(json.dumps(dict(t=row['t_local'], seq=row['seq'], epoch=result.epoch,
                event=event is not None, reason=detector.reason, image_sha256=row['image_sha256']), allow_nan=False)+'\n')
            times.append(row['t_local'])
            previous_seq = row['seq']
    if hashes != dict(metadata=digest(metadata), target=digest(target), gate=digest(gate)):
        raise ValueError('recording/reference/gate changed during replay')
    summary = dict(complete=True, source='esp32', frames=len(rows), events=count, model_id=model_id,
        hashes=hashes, first_t=times[0], last_t=times[-1], target_id=target_id,
        anchor=detector.s.anchor, frame_reasons=dict(sorted(reasons.items())),
        events_sha256=digest(out/'events.jsonl'), frames_sha256=digest(out/'frames.jsonl'),
        threshold_status='provisional until independently evaluated on recorded exits',
        motor_commands_sent=0, t1_passed=None)
    dump(out/'summary.json', summary)
    return summary


def evaluate(truth_path, predictions, out):
    truth = json.loads(Path(truth_path).read_text(encoding='utf-8'))
    predictions = Path(predictions)
    summary = json.loads((predictions/'summary.json').read_text(encoding='utf-8'))
    if (truth.get('kind') != 'ESP32_EXIT' or truth.get('reviewed') is not True
            or truth.get('metadata_sha256') != summary['hashes']['metadata']
            or summary.get('complete') is not True or summary.get('source') != 'esp32'):
        raise ValueError('reviewed ESP32 truth for the exact completed recording required')
    if digest(predictions/'events.jsonl') != summary['events_sha256'] or digest(predictions/'frames.jsonl') != summary['frames_sha256']:
        raise ValueError('prediction output hashes differ')
    rows = [json.loads(line) for line in (predictions/'frames.jsonl').read_text().splitlines() if line]
    if len(rows) != summary['frames'] or not rows:
        raise ValueError('missing prediction frames')
    times = [r['t'] for r in rows]
    if any(not math.isfinite(t) for t in times) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError('invalid prediction timeline')
    if truth.get('reviewed_interval') != [times[0], times[-1]]:
        raise ValueError('truth must review the entire prediction interval')
    actual = truth['events']
    predicted = [json.loads(line) for line in (predictions/'events.jsonl').read_text().splitlines() if line]
    for event in actual+predicted:
        if (not isinstance(event.get('target_id'), str) or not event['target_id']
                or not math.isfinite(event['t']) or not times[0] <= event['t'] <= times[-1]):
            raise ValueError('invalid event identity/time')
    if len({(e['t'], e['target_id']) for e in actual}) != len(actual):
        raise ValueError('duplicate truth event')
    if any(e['t'] not in times for e in predicted):
        raise ValueError('predicted event is not linked to a processed frame')
    used, delays = set(), []
    for event in sorted(actual, key=lambda e: e['t']):
        matches = [(i, p) for i, p in enumerate(predicted) if i not in used
                   and p['target_id'] == event['target_id'] and -.15 <= p['t']-event['t'] <= 1.0]
        if matches:
            i, p = min(matches, key=lambda pair: abs(pair[1]['t']-event['t']))
            used.add(i)
            delays.append(1000*(p['t']-event['t']))
    tp = len(used)
    report = dict(kind='ESP32_EXIT_EVALUATION', truth_events=len(actual), predicted_events=len(predicted),
        true_positive=tp, false_positive=len(predicted)-tp, false_negative=len(actual)-tp,
        precision=tp/len(predicted) if predicted else None, recall=tp/len(actual) if actual else None,
        median_onset_delay_ms=float(np.median(delays)) if delays else None,
        p95_onset_delay_ms=float(np.percentile(delays, 95)) if delays else None,
        metadata_sha256=summary['hashes']['metadata'], truth_sha256=digest(truth_path),
        prediction_summary_sha256=digest(predictions/'summary.json'), model_id=summary['model_id'],
        evaluation_complete=bool(actual), t1_passed=None, motor_commands_sent=0,
        policy='metrics only: the plan defines no numeric exit acceptance threshold',
        latency_scope='annotation to observed image crossing, not capture-to-command or physical departure time')
    dump(out, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    replay_parser = commands.add_parser('replay')
    for name in ('recording', 'target', 'target-id', 'gate', 'out'):
        replay_parser.add_argument('--'+name, required=True)
    evaluation = commands.add_parser('evaluate')
    for name in ('truth-path', 'predictions', 'out'):
        evaluation.add_argument('--'+name, required=True)
    args = vars(parser.parse_args())
    command = args.pop('command')
    result = replay(**args) if command == 'replay' else evaluate(**args)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
