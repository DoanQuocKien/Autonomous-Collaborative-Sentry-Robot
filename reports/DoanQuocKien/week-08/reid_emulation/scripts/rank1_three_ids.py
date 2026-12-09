"""Same-day rank-1 over 3 identities with the tracker's OSNet embeddings (default encoder), single-person frames only:
KR (D6 s1b: gallery -> query), DQK (D6 s2 outfit 2: gallery -> query), HNHL (D4 2026-11-27: segment 1 gallery -> segment 2 query).
Per frame and with track pooling (mean of K consecutive embeddings). Caveat: the three identities come from three sessions (camera pose, light), so a session cue can help.
usage: python rank1_three_ids.py <repo_root> <tracks.pkl> <out.json>"""
import json, pickle, sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO))
from sentry.perception.tracker import PersonTracker  # noqa: E402
u = lambda v: v / np.linalg.norm(v)
D = pickle.load(open(sys.argv[2], 'rb'))
def pick(tag, seg): return np.array([u(f['tracks'][0][3]) for f in D if f['tag'] == tag and f['seg'] == seg and len(f['tracks']) == 1 and f['tracks'][0][3] is not None])
E = {'KR': (pick('s1b', 'KR s1 gallery'), pick('s1b', 'KR s1 query')), 'DQK': (pick('s2', 'DQK s2 gallery'), pick('s2', 'DQK s2 query'))}
rec = REPO / 'data/D4'; meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8')]; seg = {}
for l in open(rec / 'segments.csv', encoding='utf-8'):
    t, k, lab = l.strip().split(',', 2)
    if k == 'start': seg[lab.split()[0]] = [float(t), None]
    elif k == 'end' and lab.split()[0] in seg and seg[lab.split()[0]][1] is None: seg[lab.split()[0]][1] = float(t)
tr = PersonTracker.from_config(REPO / 'config.toml'); out = []
for s in ('1', '2'):
    a, b = seg[s]; tr.reset(); v = []
    for m in [m for m in meta if a <= m['t_local'] < b][::2]:
        r = tr(cv2.imread(str(rec / 'jetbot' / m['file'])), m['t_local'])
        if len(r.tracks) == 1 and r.tracks[0].embedding is not None: v.append(u(r.tracks[0].embedding))
    out.append(np.array(v)); print('D4 segment', s, len(v), flush=True)
E['HNHL'] = (out[0][:200], out[1])       # 200 single-person frames (20 s at 10 Hz) as gallery, like the others
names = sorted(E); res = {}
def pool(V, K): return np.array([u(V[i:i + K].mean(0)) for i in range(0, len(V) - K + 1, K)])
for K in (1, 4, 8, 16):
    G = {n: pool(E[n][0], K) for n in names}; hit = tot = 0; per = {}
    for n in names:
        Q = pool(E[n][1], K); S = np.stack([(Q @ G[m].T).max(1) for m in names], 1)
        ok = (np.array(names)[S.argmax(1)] == n); per[n] = round(float(ok.mean()), 3); hit += ok.sum(); tot += len(ok)
    res['K%d' % K] = dict(rank1=round(hit / tot, 3), per_identity=per, queries=int(tot), gallery_sizes={n: len(G[n]) for n in names})
    print('K', K, res['K%d' % K], flush=True)
json.dump(res, open(sys.argv[3], 'w'), indent=1)
