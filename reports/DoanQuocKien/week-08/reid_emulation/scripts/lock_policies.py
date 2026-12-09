"""Offline comparison of target-lock policies on logged tracker output (log_tracks.py), same-session enrolment.
Reference = mean embedding of the gallery pass of one person; the pass/crossing that follows is the test.
 per_frame : current TargetLock rule (similarity >= thr and margin to the 2nd track; drop on any miss)
 sticky    : after a confirmed lock keep the same ByteTrack id until it disappears > lost_s or its similarity falls below thr_drop
Metrics on single-person query passes: locked fraction (all frames hold that person). On crossings: frames locked, id switches of the locked track,
and 'on_other' = locked box centre closer to the other person's per-frame best-match box (identity of the two boxes by gallery similarity, majority per track).
usage: python lock_policies.py <tracks.pkl> <out.json>"""
import json, pickle, sys
import numpy as np
D = pickle.load(open(sys.argv[1], 'rb'))
THR, MARGIN, CONFIRM, LOST_S, THR_DROP = 0.45, 0.05, 2, 1.0, 0.25   # knobs; THR/MARGIN/CONFIRM as config.toml lock_*
def unit(v): return v / np.linalg.norm(v)
def run(frames, ref, policy):
    key = pend = None; cnt = 0; last = -1e9; out = []
    for f in frames:
        trs = [t for t in f['tracks'] if t[3] is not None]
        sc = sorted(((float(ref @ t[3]), t) for t in trs), key=lambda x: x[0], reverse=True)
        sim = {t[0]: s for s, t in sc}
        if policy == 'sticky' and key is not None:
            if key in sim and sim[key] >= THR_DROP: last = f['t']; out.append(key); continue
            if f['t'] - last > LOST_S or (key in sim and sim[key] < THR_DROP): key = None
            else: out.append(None); continue          # track briefly unseen: keep the lock, no output
        good = bool(sc and sc[0][0] >= THR and (len(sc) < 2 or sc[0][0] - sc[1][0] >= MARGIN))
        if not good: key = pend = None; cnt = 0; out.append(None); continue
        cand = sc[0][1][0]
        if cand != key:
            cnt = cnt + 1 if cand == pend else 1; pend = cand
            if cnt < CONFIRM: out.append(None); continue
        key = cand; pend = None; cnt = 0; last = f['t']; out.append(key)
    return out
res = {}
for tag in ('s1b', 's2'):
    segs = {}
    for f in D:
        if f['tag'] == tag: segs.setdefault(f['seg'], []).append(f)
    for who in ('DQK', 'KR'):
        g = [f for s, fr in segs.items() if s == '%s %s gallery' % (who, 's1' if tag == 's1b' else 's2') for f in fr]
        embs = [t[3] for f in g for t in f['tracks'] if t[3] is not None and len(f['tracks']) == 1]
        if len(embs) < 20: continue
        ref = unit(np.mean(embs, 0))
        for seg, fr in segs.items():
            if 'query' not in seg and 'crossing' not in seg: continue
            if 'crossing' not in seg and not seg.startswith(who): continue
            for pol in ('per_frame', 'sticky'):
                o = run(fr, ref, pol)
                locked = [k is not None for k in o]
                ids = [k for k in o if k is not None]
                sw = sum(1 for a, b in zip(ids, ids[1:]) if a != b)
                r = dict(frames=len(fr), locked_frac=float(np.mean(locked)), id_switches=sw, distinct_ids=len(set(ids)))
                if 'crossing' in seg:        # wrong-target check: per track, which person is it (mean sim to both refs)
                    r['note'] = 'crossing: check lock_boxes in contact sheet'
                    r['lock_boxes'] = [(f['t'], [t[1] for t in f['tracks'] if t[0] == k][0]) for f, k in zip(fr, o) if k is not None][::10]
                res['%s|%s|%s|%s' % (tag, who, seg, pol)] = r
                print(tag, who, seg, pol, {k: v for k, v in r.items() if k != 'lock_boxes'})
json.dump(res, open(sys.argv[2], 'w'), default=float)
