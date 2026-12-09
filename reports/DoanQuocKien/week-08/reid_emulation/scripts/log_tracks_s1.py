"""Run PersonTracker (ByteTrack + OSNet, no target) on labelled/crossing segments of D6_reid_1128_* at 10 Hz and log tracks + embeddings.
usage: python log_tracks.py <repo_root> <out.npz>"""
import json, pickle, sys
from pathlib import Path
import cv2
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO))
from sentry.perception.tracker import PersonTracker  # noqa: E402
tr = PersonTracker.from_config(REPO / 'config.toml')
out = []
for tag in ('s1',):
    rec = REPO / 'data' / ('D6_reid_1128_' + tag)
    segs, cur = [], None
    for l in open(rec / 'segments.csv', encoding='utf-8'):
        t, k, lab = l.strip().split(',', 2)
        if k == 'start': cur = (float(t), lab)
        elif k == 'end' and cur and cur[1] == lab: segs.append((cur[0], float(t), lab)); cur = None
        else: cur = None
    meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8')]
    for a, b, lab in [x for x in segs if 'gallery' in x[2]]:
        tr.reset(); n = 0
        for m in [m for m in meta if a <= m['t_local'] < b][::2]:
            r = tr(cv2.imread(str(rec / 'jetbot' / m['file'])), m['t_local'])
            out.append(dict(tag=tag, seg=lab, t=m['t_local'], file=m['file'], target_state=r.lock_state,
                            tracks=[(p.track_id, p.xyxy, p.confidence, None if p.embedding is None else p.embedding.copy()) for p in r.tracks]))
            n += 1
        print(tag, lab, n, flush=True)
pickle.dump(out, open(sys.argv[2], 'wb'))
