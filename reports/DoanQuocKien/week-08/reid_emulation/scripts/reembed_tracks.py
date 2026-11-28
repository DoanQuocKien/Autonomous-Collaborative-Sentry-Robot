"""Replace the embeddings in log_tracks.py output with those of another OSNet x0.25 checkpoint (same boxes, same ByteTrack ids).
usage: python reembed_tracks.py <repo_root> <tracks.pkl> <weights.pth> <out.pkl>"""
import json, pickle, sys
from pathlib import Path
import cv2
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
from sentry.config import DEFAULT_PATH, load  # noqa: E402
from sentry.perception.reid import crop_person  # noqa: E402
import eval_matrix_lib as L  # noqa: E402
rs = load(DEFAULT_PATH)['reid']; D = pickle.load(open(sys.argv[2], 'rb'))
cache = {}
crops, where = [], []
for i, f in enumerate(D):
    rec = REPO / 'data' / ('D6_reid_1128_' + f['tag'])
    img = cv2.imread(str(rec / 'jetbot' / f['file']))
    for j, t in enumerate(f['tracks']):
        c = crop_person(img, t[1], rs['min_crop_height'], rs['min_crop_width'])
        if c is not None: crops.append(c); where.append((i, j))
print(len(crops), 'crops', flush=True)
V = L.embed('osnet_x0_25', Path(sys.argv[3]), crops)
for f in D: f['tracks'] = [(t[0], t[1], t[2], None) for t in f['tracks']]
for (i, j), v in zip(where, V):
    t = D[i]['tracks'][j]; D[i]['tracks'][j] = (t[0], t[1], t[2], v)
pickle.dump(D, open(sys.argv[4], 'wb')); print('saved', sys.argv[4])
