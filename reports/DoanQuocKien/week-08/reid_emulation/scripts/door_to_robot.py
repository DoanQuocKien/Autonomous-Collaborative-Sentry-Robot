"""LOWER BOUND for the door -> pursuit handoff: gallery = ESP32 door body crops (D2/door_1114, 11-14, 3 identities), query = robot-camera crops from other days/outfits
(DQK and KR 11-28, outfit 1 and outfit 2; HNHL D4 11-27). Outfit and day differ, so this mixes the camera gap with a clothes change: a floor, not the design case.
Per encoder: rank-1 over 3 identities and AUC, per frame and with track pooling (K = 8 consecutive embeddings). usage: python door_to_robot.py <repo_root> <out.json>"""
import csv, json, sys
from pathlib import Path
import cv2, numpy as np
REPO = Path(sys.argv[1]); sys.path.insert(0, str(REPO)); sys.path.insert(0, str(Path(__file__).parent))
from sentry.config import DEFAULT_PATH, load  # noqa: E402
from sentry.perception.reid import crop_person  # noqa: E402
from sentry.perception.tracker import PersonTracker  # noqa: E402
import eval_matrix_lib as L  # noqa: E402
st = load(DEFAULT_PATH)['reid']; R = REPO / 'reports/DoanQuocKien/week-08/reid_emulation/results'
ENC = {'ain_default': ('osnet_ain_x1_0', REPO / st['ain_weights']), 'x025_market': ('osnet_x0_25', REPO / st['small_weights']), 'pursuit_ft2': ('osnet_x0_25', R / 'osnet_x0_25_emul_ft2.pth'),
       'cloth_indep': ('osnet_x0_25', R / 'osnet_x0_25_cloth_indep.pth'), 'prcc_ft': ('osnet_x0_25', R / 'osnet_x0_25_prcc_ft.pth')}
d = REPO / 'data/reid_existing_1127'
door = [(r['identity'], cv2.imread(str(d / r['image']))) for r in csv.DictReader(open(d / 'manifest.csv', encoding='utf-8'))]
rob = []                                   # (identity, group, crop); group = outfit label of the query
for t, grp in (('s1', 'outfit1'), ('s1b', 'outfit1'), ('s2', 'outfit2')):
    dd = REPO / 'data' / ('reid_1128_' + t)
    for r in csv.DictReader(open(dd / 'manifest.csv', encoding='utf-8')):
        rob.append((r['identity'], grp, cv2.imread(str(dd / r['image']))))
rec = REPO / 'data/D4'; meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8')]; seg = {}
for l in open(rec / 'segments.csv', encoding='utf-8'):
    t, k, lab = l.strip().split(',', 2)
    if k == 'start': seg[lab.split()[0]] = [float(t), None]
    elif k == 'end' and lab.split()[0] in seg and seg[lab.split()[0]][1] is None: seg[lab.split()[0]][1] = float(t)
tr = PersonTracker.from_config(REPO / 'config.toml')
for s in ('1', '2'):
    a, b = seg[s]; tr.reset()
    for m in [m for m in meta if a <= m['t_local'] < b][::6]:
        img = cv2.imread(str(rec / 'jetbot' / m['file'])); r = tr(img, m['t_local'])
        if len(r.tracks) == 1:
            c = crop_person(img, r.tracks[0].xyxy, st['min_crop_height'], st['min_crop_width'])
            if c is not None: rob.append(('HNHL', 'D4', c))
print('door', len(door), 'robot', len(rob), flush=True)
ids = sorted({i for i, _ in door}); u = lambda v: v / np.linalg.norm(v, axis=-1, keepdims=True); res = {}
for name, (arch, w) in ENC.items():
    Vd = u(L.embed(arch, w, [c for _, c in door])); Vr = u(L.embed(arch, w, [c for _, _, c in rob]))
    di = np.array([i for i, _ in door]); ri = np.array([i for i, _, _ in rob]); rg = np.array([g for _, g, _ in rob]); res[name] = {}
    for K in (1, 8):
        out = {}
        for grp in ('outfit1', 'outfit2', 'D4', 'all'):
            sel = np.arange(len(rob)) if grp == 'all' else np.flatnonzero(rg == grp)
            hit = []; pos = []; neg = []
            for who in ids:
                q = [j for j in sel if ri[j] == who]
                for b in range(0, len(q) - K + 1, K):
                    v = u(Vr[q[b:b + K]].mean(0)); s = {m: float((Vd[di == m] @ v).max()) for m in ids}
                    hit.append(max(s, key=s.get) == who); pos.append(s[who]); neg += [s[m] for m in ids if m != who]
            if hit: out[grp] = dict(n=len(hit), rank1=round(float(np.mean(hit)), 3), auc=round(float((np.array(pos)[:, None] > np.array(neg)[None]).mean()), 3), ids=sorted({ri[j] for j in sel}))
        res[name]['K%d' % K] = out; print(name, 'K', K, out, flush=True)
json.dump(res, open(sys.argv[2], 'w'), indent=1)
