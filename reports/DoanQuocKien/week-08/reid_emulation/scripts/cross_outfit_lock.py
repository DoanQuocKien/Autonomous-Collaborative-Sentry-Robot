"""Lock enrolled in outfit 1 (s1 gallery, as at the door), replayed on outfit 2 (s2) with the real TargetLock (config thresholds), with and without hold_similarity.
Truth per frame (oracle): the track closest to the SAME-outfit (s2 gallery) reference of the target. Reports locked fraction, wrong-person fraction (locked track != oracle track), id switches.
usage: python cross_outfit_lock.py <repo_root> <tracks.pkl> <tracks_s1.pkl> <out.json>"""
import json, pickle, sys
from pathlib import Path
import numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO))
from sentry.config import load  # noqa: E402
from sentry.perception.tracker import PersonTrack, TargetLock  # noqa: E402
D = pickle.load(open(sys.argv[2], 'rb')); S1 = pickle.load(open(sys.argv[3], 'rb')); u = lambda v: v / np.linalg.norm(v)
def single(L, tag, seg): return np.array([u(f['tracks'][0][3]) for f in L if f['tag'] == tag and f['seg'] == seg and len(f['tracks']) == 1 and f['tracks'][0][3] is not None])
ref1 = {'DQK': u(single(S1, 's1', 'DQK s1 gallery').mean(0)), 'KR': u(single(D, 's1b', 'KR s1 gallery').mean(0))}
ref2 = {w: u(single(D, 's2', '%s s2 gallery' % w).mean(0)) for w in ('DQK', 'KR')}
base = load(REPO / 'config.toml')['tracking']; res = {}
for who in ('DQK', 'KR'):
    other = 'KR' if who == 'DQK' else 'DQK'
    for seg in sorted({f['seg'] for f in D if f['tag'] == 's2' and ('crossing' in f['seg'] or f['seg'] == who + ' s2 query')}):
        fr = [f for f in D if f['tag'] == 's2' and f['seg'] == seg]
        for name, hold in (('per_frame', None), ('hold', base.get('hold_similarity'))):
            cfg = dict(base); cfg.pop('hold_similarity', None)
            if hold is not None: cfg['hold_similarity'] = hold
            lock = TargetLock('m', cfg); lock.set_target(ref1[who], 'm'); keys = []; wrong = 0; judged = 0
            for f in fr:
                trs = [PersonTrack(t[0], 0, tuple(t[1]), t[2], t[3]) for t in f['tracks']]
                tg, st = lock.update(trs, f['t']); keys.append(None if tg is None else tg.track_id)
                emb = [(float(t[3] @ ref2[who]) - float(t[3] @ ref2[other]), t[0]) for t in f['tracks'] if t[3] is not None]
                if tg is not None and emb:
                    judged += 1; wrong += (max(emb)[1] != tg.track_id)
            ids = [k for k in keys if k is not None]
            r = dict(frames=len(fr), locked_frac=round(len(ids) / len(fr), 3), wrong_person_frac_of_locked=round(wrong / max(judged, 1), 3), id_switches=sum(a != b for a, b in zip(ids, ids[1:])))
            res['%s|%s|%s' % (who, seg, name)] = r; print(who, seg, name, r, flush=True)
json.dump(res, open(sys.argv[4], 'w'), indent=1)
