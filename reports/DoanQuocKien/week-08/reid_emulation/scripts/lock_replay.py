"""Replay the real TargetLock (config thresholds) over log_tracks.py output, with and without hold_similarity.
usage: python lock_replay.py <repo_root> <tracks.pkl> <out.json>"""
import json, pickle, sys
from pathlib import Path
import numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO))
from sentry.config import load  # noqa: E402
from sentry.perception.tracker import PersonTrack, TargetLock  # noqa: E402
D = pickle.load(open(sys.argv[2], 'rb')); u = lambda v: v / np.linalg.norm(v)
import os; base = load(REPO / 'config.toml')['tracking']; res = {}
if os.environ.get('MARGIN'): base['lock_margin'] = float(os.environ['MARGIN']); base['confirm_frames'] = int(os.environ.get('CONFIRM', base['confirm_frames']))
for tag, ses in (('s1b', 's1'), ('s2', 's2')):
    for who in ('DQK', 'KR'):
        e = [t[3] for f in D if f['tag'] == tag and f['seg'] == '%s %s gallery' % (who, ses) for t in f['tracks'] if t[3] is not None and len(f['tracks']) == 1]
        if len(e) < 20: continue
        ref = u(np.mean(e, 0))
        for seg in sorted({f['seg'] for f in D if f['tag'] == tag and ('crossing' in f['seg'] or f['seg'].startswith(who + ' ') and 'query' in f['seg'])}):
            fr = [f for f in D if f['tag'] == tag and f['seg'] == seg]
            for name, hold in (('per_frame', None), ('hold', base['hold_similarity'])):
                s = dict(base); s.pop('hold_similarity', None)
                if hold is not None: s['hold_similarity'] = hold
                lock = TargetLock('m', s); lock.set_target(ref, 'm'); keys = []; states = {}
                for f in fr:
                    trs = [PersonTrack(t[0], 0, tuple(t[1]), t[2], t[3]) for t in f['tracks']]
                    tg, st = lock.update(trs, f['t']); states[st] = states.get(st, 0) + 1
                    keys.append(None if tg is None else tg.track_id)
                ids = [k for k in keys if k is not None]
                r = dict(frames=len(fr), locked_frac=len(ids) / len(fr), id_switches=sum(a != b for a, b in zip(ids, ids[1:])), states=states)
                res['%s|%s|%s|%s' % (tag, who, seg, name)] = r; print(tag, who, seg, name, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()})
json.dump(res, open(sys.argv[3], 'w'), indent=1)
