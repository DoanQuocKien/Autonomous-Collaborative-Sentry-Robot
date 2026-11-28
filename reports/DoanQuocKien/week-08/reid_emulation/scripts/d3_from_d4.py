"""D3 stand-in from D4 (2026-11-27, new robot camera, HNHL + DQK): tracker at 10 Hz on D4 segment 1 (HNHL alone -> reference embedding), 2 (HNHL toward robot) and 4 (two people crossing, 3 min),
then the real TargetLock (config thresholds) with and without hold_similarity, target = HNHL. Reports locked fraction, id switches per minute, lost episodes.
usage: python d3_from_d4.py <repo_root> <out.json>   (deterministic: no randomness)"""
import json, sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO))
from sentry.perception.tracker import PersonTracker, PersonTrack, TargetLock  # noqa: E402
from sentry.config import load  # noqa: E402
rec = REPO / 'data/D4'
meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8')]
seg = {}
for l in open(rec / 'segments.csv', encoding='utf-8'):
    t, k, lab = l.strip().split(',', 2)
    if k == 'start': seg[lab.split()[0]] = [float(t), None]
    elif k == 'end' and lab.split()[0] in seg and seg[lab.split()[0]][1] is None: seg[lab.split()[0]][1] = float(t)
tr = PersonTracker.from_config(REPO / 'config.toml'); log = {}
for s in ('1', '2', '4'):
    a, b = seg[s]; tr.reset(); log[s] = []
    for m in [m for m in meta if a <= m['t_local'] < b][::2]:
        r = tr(cv2.imread(str(rec / 'jetbot' / m['file'])), m['t_local'])
        log[s].append((m['t_local'], [PersonTrack(p.track_id, 0, tuple(p.xyxy), p.confidence, None if p.embedding is None else p.embedding.copy()) for p in r.tracks]))
    print('segment', s, len(log[s]), flush=True)
u = lambda v: v / np.linalg.norm(v)
e = [t.embedding for _, trs in log['1'] if len(trs) == 1 for t in trs if t.embedding is not None]
ref = u(np.mean(e, 0)); print('reference from', len(e), 'single-person embeddings', flush=True)
base = load(REPO / 'config.toml')['tracking']; res = {}
for s in ('2', '4'):
    fr = log[s]; span_min = (fr[-1][0] - fr[0][0]) / 60.0
    for name, hold in (('per_frame', None), ('hold', base.get('hold_similarity'))):
        cfg = dict(base); cfg.pop('hold_similarity', None)
        if hold is not None: cfg['hold_similarity'] = hold
        lock = TargetLock('m', cfg); lock.set_target(ref, 'm'); keys = []; states = {}
        for t, trs in fr:
            tg, st = lock.update(trs, t); states[st] = states.get(st, 0) + 1; keys.append(None if tg is None else tg.track_id)
        ids = [k for k in keys if k is not None]
        lost = sum(1 for a, b in zip(keys, keys[1:]) if a is not None and b is None)
        two = sum(1 for _, trs in fr if len(trs) >= 2) / len(fr)
        r = dict(minutes=round(span_min, 2), frames=len(fr), frames_two_or_more_tracks=round(two, 3), locked_frac=round(len(ids) / len(fr), 3),
                 id_switches=sum(a != b for a, b in zip(ids, ids[1:])), id_switches_per_min=round(sum(a != b for a, b in zip(ids, ids[1:])) / span_min, 2), lost_episodes=lost, states=states)
        res['seg%s|%s' % (s, name)] = r; print(s, name, r, flush=True)
json.dump(res, open(sys.argv[2], 'w'), indent=1)
