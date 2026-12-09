"""Calibrate lunge thresholds on calibration sessions, freeze, then evaluate held-out D4.

No motor commands or automatic config edits. Phone footage is exploratory only.
Raw/pose/labels and their hashes are private; aggregate reports may be shared.
"""
import argparse
from dataclasses import asdict, replace
import json
import math
from pathlib import Path

import numpy as np

from sentry.perception.pose import LungeDetector, LungeSettings
from sentry.app.strike_eval import StrikeEvalConfig, evaluate_false_triggers, evaluate_onsets
from tools.exit_replay import digest, dump, private
from tools.label_events import extract_intervals, load_events


def command_latencies(path, rows, data_root=None):
    path = private(path, data_root)
    trace = json.loads(path.read_text(encoding='utf-8'))
    if (trace.get('kind') != 'CAPTURE_TO_ACTUAL_COMMAND_SEND' or trace.get('reviewed') is not True
            or trace.get('clock_basis') != 'laptop_wall'):
        raise ValueError('reviewed capture-to-actual-send trace in one clock domain required')
    sync_path = private(path.parent/trace['clock_sync'], data_root)
    sync = json.loads(sync_path.read_text(encoding='utf-8'))
    if digest(sync_path) != trace['clock_sync_sha256']:
        raise ValueError('clock sync evidence hash differs')
    by_key = {(r['epoch'], r['seq']): r for r in rows}
    values = {}
    for command in trace['samples']:
        key = (command['epoch'], command['seq'])
        if key not in by_key or key in values:
            raise ValueError('duplicate or unmatched command frame')
        calibration = sync['epochs'][str(command['epoch'])]
        offset, bound, sent = (calibration['offset_jetson_minus_laptop_s'], calibration['uncertainty_s'], command['sent_local'])
        if (calibration.get('valid_echoes', 0) < 20 or not all(math.isfinite(v) for v in (offset, bound, sent)) or bound < 0):
            raise ValueError('finite clock offset/uncertainty and >=20 valid echoes required')
        capture = by_key[key]['t_cap']-offset
        if sent < capture-bound or capture > by_key[key]['t']+bound:
            raise ValueError('send/capture timeline inconsistent with sync uncertainty')
        values[key] = max(0.0, (sent-capture+bound)*1000)
    return values, {str(path): digest(path), str(sync_path): digest(sync_path)}


def _labels_on_recording(events, first_t, last_t):
    if any(event.valid and not math.isfinite(event.effective_t()) for event in events):
        raise ValueError('finite label timestamps required')
    onsets = [e for e in events if e.label == 'lunge' and e.valid]
    if any(not first_t-1e-6 <= e.effective_t() <= last_t+1e-6 for e in onsets):
        raise ValueError('event outside prediction timeline; align the clocks first')

    intervals, clipped_s = [], 0.0
    for start, end in (('neg_start', 'neg_end'), ('hard_neg_start', 'hard_neg_end')):
        pairs = extract_intervals(events, start, end)
        endpoints = sum(e.valid and e.label in (start, end) for e in events)
        if endpoints != 2*len(pairs):
            raise ValueError('negative start/end labels must form complete pairs')
        for a, b in pairs:
            left, right = max(a, first_t), min(b, last_t)
            if right <= left:
                raise ValueError('negative interval has no recording overlap; align the clocks first')
            intervals.append((left, right))
            clipped_s += (b-a)-(right-left)
    if not intervals and not onsets:
        raise ValueError('session needs a positive onset or a complete negative interval')
    return intervals, clipped_s, onsets


def load_sessions(manifest_path, data_root=None):
    manifest_path = private(manifest_path, data_root)
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('kind') != 'D4' or manifest.get('reviewed') is not True:
        raise ValueError('reviewed D4 manifest required')
    sessions, ids, seen = [], set(), {}
    for item in manifest['sessions']:
        sid, split, source = item['id'], item['split'], item['source']
        if sid in ids or split not in ('calibration', 'evaluation') or source not in ('jetbot', 'phone'):
            raise ValueError('unique session IDs and explicit split/camera source required')
        if item.get('labels_reviewed') is not True:
            raise ValueError('review session labels before evaluation')
        prediction = private(manifest_path.parent/item['predictions'], data_root)
        labels = private(manifest_path.parent/item['events'], data_root)
        recording = private(manifest_path.parent/item['recording'], data_root)
        summary_path = prediction.parent/'summary.json'
        summary = json.loads(summary_path.read_text(encoding='utf-8'))
        metadata = recording/'jetbot_meta.jsonl'
        if (summary.get('complete') is not True or digest(metadata) != summary['metadata_sha256']
                or summary['outputs'].get(prediction.name) != digest(prediction)):
            raise ValueError('complete, hashed pose output and matching source recording required')
        rows = [json.loads(line) for line in prediction.read_text().splitlines() if line]
        raw = [json.loads(line) for line in metadata.read_text().splitlines() if line]
        if len(rows) != summary['frames'] or len(raw) != len(rows) or len(rows) < 2:
            raise ValueError('missing prediction/source frames')
        for row, original in zip(rows, raw):
            if (row['t'] != original['t_local'] or row['seq'] != original['seq'] or row['t_cap'] != original['t_cap']
                    or source == 'jetbot' and original.get('source') == 'phone'):
                raise ValueError('pose alignment or camera-source mismatch')
            image = (recording/'jetbot'/original['file']).resolve()
            if not image.is_relative_to(recording/'jetbot') or digest(image) != row['image_sha256']:
                raise ValueError('image provenance differs')
            old_split = seen.get(row['image_sha256'])
            if old_split is not None and old_split != split:
                raise ValueError('calibration/evaluation image leakage')
            seen[row['image_sha256']] = split
        events = load_events(labels)
        if not events:
            raise ValueError('reviewed nonempty labels required')
        intervals, clipped_s, onsets = _labels_on_recording(events, rows[0]['t'], rows[-1]['t'])
        commands, command_hashes = {}, {}
        if item.get('commands'):
            if source != 'jetbot':
                raise ValueError('phone timestamps cannot certify JetBot frame-to-command latency')
            commands, command_hashes = command_latencies(manifest_path.parent/item['commands'], rows, data_root)
        sessions.append(dict(id=sid, split=split, source=source, rows=rows, intervals=intervals, commands=commands,
            onsets=[e.effective_t() for e in onsets], clipped_negative_label_s=clipped_s,
            onset_reference=('raw_keypress' if any(e.refined_t_local is None for e in onsets) else 'refined') if onsets else None,
            hashes={**{str(p): digest(p) for p in (prediction, labels, metadata, summary_path)}, **command_hashes}))
        ids.add(sid)
    if not sessions:
        raise ValueError('no D4 sessions')
    return sessions


def score(sessions, settings):
    total, matched, false, duration = 0, 0, 0, 0.0
    cadence, disagreements, sources, delays = True, 0, set(), []
    latencies = []
    clipped_s = over_window_s = person_s = 0.0
    person_triggers = 0
    for session in sessions:
        detector = LungeDetector(settings)
        cfg = replace(StrikeEvalConfig.from_toml(), strike_area_growth=settings.area_growth,
                      strike_window_s=settings.window_s)
        neg = evaluate_false_triggers(session['rows'], detector=detector, cfg=cfg,
                                      negative_intervals=session['intervals'])
        pos = evaluate_onsets(session['rows'], session['onsets'], detector=detector, cfg=cfg)
        total += pos['total_onsets']
        matched += pos['matched_onsets']
        false += neg['evade_entries']
        duration += neg['duration_s']
        if session['intervals']:
            cadence &= neg['cadence_supports_strike_window']
        clipped_s += session.get('clipped_negative_label_s', 0.0)
        over_window_s += neg['negative_s_over_capture_window']
        person_s += neg['person_detected_negative_s']
        person_triggers += neg['person_detected_false_triggers']
        disagreements += neg['gating_disagreements']
        sources.add(session['source'])
        delays.extend(pos['delays_ms'])
        by_time = {row['t']: (row['epoch'], row['seq']) for row in session['rows']}
        latencies.extend(session['commands'][by_time[t]] for t in pos.get('matched_trigger_times', [])
                         if by_time[t] in session['commands'])
    rate = 300*false/duration if duration > 0 else None
    return dict(positive_onsets=total, matched_onsets=matched, recall=matched/total if total else None,
        false_triggers=false, observed_negative_s=duration, false_triggers_per_5min=rate,
        clipped_negative_label_s=round(clipped_s, 6), negative_s_over_capture_window=over_window_s,
        person_detected_negative_s=round(person_s, 6), person_detected_false_triggers=person_triggers,
        person_detected_false_triggers_per_5min=300*person_triggers/person_s if person_s else None,
        cadence_ok=bool(cadence), gating_disagreements=disagreements, camera_sources=sorted(sources),
        onset_reference=sorted({s['onset_reference'] for s in sessions if s['onset_reference'] is not None}),
        median_onset_delay_ms=float(np.median(delays)) if delays else None,
        p95_onset_delay_ms=float(np.percentile(delays, 95)) if delays else None,
        command_latency_samples=len(latencies), command_latency_complete=bool(matched and len(latencies) == matched),
        frame_to_command_p95_upper_ms=float(np.percentile(latencies, 95)) if latencies else None,
        frame_to_command_max_upper_ms=max(latencies) if latencies else None,
        evidence_complete=bool(total >= 20 and duration >= 600-1e-6 and cadence and not disagreements))


def run(manifest, out, area_growth=(.40,), data_root=None):
    if Path(out).exists():
        raise FileExistsError('choose a fresh report path')
    values = tuple(area_growth)
    if not values or any(not math.isfinite(v) or v <= 0 for v in values) or len(set(values)) != len(values):
        raise ValueError('unique positive finite candidate thresholds required')
    sessions = load_sessions(manifest, data_root)
    calibration = [s for s in sessions if s['split'] == 'calibration']
    evaluation = [s for s in sessions if s['split'] == 'evaluation']
    base = LungeSettings.from_config()
    candidates = [dict(area_growth=v, metrics=score(calibration, replace(base, area_growth=v))) for v in values]
    eligible = [c for c in candidates if c['metrics']['positive_onsets'] > 0 and c['metrics']['observed_negative_s'] >= 600-1e-6
                and c['metrics']['cadence_ok'] and not c['metrics']['gating_disagreements']
                and c['metrics']['false_triggers_per_5min'] is not None and c['metrics']['false_triggers_per_5min'] <= 1]
    selected = max(eligible, key=lambda c: (c['metrics']['recall'], -c['metrics']['false_triggers_per_5min'],
                                            -abs(c['area_growth']-base.area_growth))) if eligible else None
    heldout = score(evaluation, replace(base, area_growth=selected['area_growth'])) if selected and evaluation else None
    for session in sessions:
        if any(digest(path) != h for path, h in session['hashes'].items()):
            raise ValueError('inputs changed during evaluation')
    perception_met = bool(heldout and heldout['evidence_complete'] and heldout['recall'] >= .9
        and heldout['false_triggers_per_5min'] <= 1 and heldout['camera_sources'] == ['jetbot'])
    report = dict(kind='D4_CALIBRATION_AND_HELDOUT', manifest_sha256=digest(manifest),
        candidates=candidates, selected_settings=asdict(replace(base, area_growth=selected['area_growth'])) if selected else None,
        heldout=heldout, calibration_sessions=len(calibration), evaluation_sessions=len(evaluation),
        selection_policy='calibration only: best recall among cadence-valid >=600s negatives at <=1 FP/5min; ties prefer default',
        heldout_recall_and_false_trigger_limits_met=perception_met,
        t1_passed=bool(perception_met and heldout['command_latency_complete'] and heldout['frame_to_command_max_upper_ms'] <= 150),
        motor_commands_sent=0,
        latency_scope='onset delay is offline detection only; synchronized capture-to-actual-send evidence remains required',
        configuration_changed=False, limitations=['phone footage never replaces robot-view T1',
            'raw keypress onset has human timing bias; delay is not physical reaction time'])
    dump(out, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--area-growth', type=float, nargs='+', default=[.40])
    args = vars(parser.parse_args())
    result = run(**args)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result['t1_passed'] else 1)


if __name__ == '__main__':
    main()
