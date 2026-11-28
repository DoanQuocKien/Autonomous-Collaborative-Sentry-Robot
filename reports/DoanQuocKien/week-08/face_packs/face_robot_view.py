"""Face recognition on the ROBOT camera (D6_reid_1128_*): enrol on session-1 passes, test on session-2 (clothes changed). Face is clothes independent.
Every 4th frame of each labelled single-person segment; largest face; reports detection rate, face width, and cross-session rank-1/AUC/TAR at the FAR of 1 % set within session 1.
usage: python face_robot_view.py <repo_root> <out.json> [pack=buffalo_l]"""
import json, sys
from pathlib import Path
import cv2, numpy as np
from insightface.app import FaceAnalysis
R = Path(sys.argv[1]); pack = sys.argv[3] if len(sys.argv) > 3 else 'buffalo_l'
app = FaceAnalysis(name=pack, root=str(Path.home() / '.insightface'), providers=['CUDAExecutionProvider', 'CPUExecutionProvider'], allowed_modules=['detection', 'recognition'])
app.prepare(ctx_id=0, det_size=(640, 640))
rows = []
for tag, ses in (('s1', 's1'), ('s1b', 's1'), ('s2', 's2')):
    rec = R / 'data' / ('D6_reid_1128_' + tag); segs, cur = [], None
    for l in open(rec / 'segments.csv', encoding='utf-8'):
        t, k, lab = l.strip().split(',', 2)
        if k == 'start': cur = (float(t), lab)
        elif k == 'end' and cur and cur[1] == lab: segs.append((cur[0], float(t), lab)); cur = None
        else: cur = None
    meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8')]
    for a, b, lab in segs:
        if 'crossing' in lab: continue
        who, _, role = lab.split()
        for m in [m for m in meta if a <= m['t_local'] < b][::4]:
            fs = app.get(cv2.imread(str(rec / 'jetbot' / m['file'])))
            r = dict(who=who, ses=ses, role=role, found=bool(fs))
            if fs:
                f = max(fs, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))
                r.update(w=float(f.bbox[2] - f.bbox[0]), det=float(f.det_score), emb=f.normed_embedding)
            rows.append(r)
res = {'pack': pack, 'frames': len(rows)}
for who in ('DQK', 'KR'):
    for ses in ('s1', 's2'):
        x = [r for r in rows if r['who'] == who and r['ses'] == ses]
        w = [r['w'] for r in x if r['found']]
        res['det_%s_%s' % (who, ses)] = dict(frames=len(x), found=float(np.mean([r['found'] for r in x])), width_px_median=float(np.median(w)) if w else None)
E = [r for r in rows if r['found'] and r['det'] >= 0.5]
def sims(A, B):
    pos, neg = [], []
    for a in A:
        for b in B:
            (pos if a['who'] == b['who'] else neg).append(float(a['emb'] @ b['emb']))
    return np.array(pos), np.array(neg)
g1 = [r for r in E if r['ses'] == 's1' and r['role'] == 'gallery']; q1 = [r for r in E if r['ses'] == 's1' and r['role'] == 'query']; q2 = [r for r in E if r['ses'] == 's2']
p1, n1 = sims(q1, g1); thr = float(np.percentile(n1, 99))
p2, n2 = sims(q2, g1)
auc = float((p2[:, None] > n2[None, ::7]).mean()) if len(p2) and len(n2) else None
gm = {w: np.mean([r['emb'] for r in g1 if r['who'] == w], 0) for w in ('DQK', 'KR')}
r1 = float(np.mean([max(gm, key=lambda w: gm[w] @ r['emb']) == r['who'] for r in q2]))
res.update(thr_far1_on_s1=thr, TAR_s1_same=float((p1 > thr).mean()), TAR_s2_clothes_change=float((p2 > thr).mean()), FAR_s2=float((n2 > thr).mean()),
           auc_s2=auc, rank1_s2_vs_s1_gallery=r1, n_gallery=len(g1), n_q2=len(q2))
def fuse(rs, K):       # mean of K consecutive found frames of one segment (rows are in time order)
    out, buf = [], []
    for r in rs:
        buf.append(r)
        if len(buf) == K:
            e = np.mean([b['emb'] for b in buf], 0); out.append(dict(who=r['who'], emb=e / np.linalg.norm(e))); buf = []
    return out
for K in (5, 10):
    G, Qa = fuse(g1, K), fuse(q2, K); Q1 = fuse(q1, K)
    pp1, nn1 = sims(Q1, G); th = float(np.percentile(nn1, 99)); pp2, nn2 = sims(Qa, G)
    res['fused_K%d' % K] = dict(n_query=len(Qa), thr=th, TAR_s1_same=float((pp1 > th).mean()), TAR_s2_clothes_change=float((pp2 > th).mean()), FAR_s2=float((nn2 > th).mean()))
for lo, hi in ((0, 14), (14, 18), (18, 99)):
    x = [r for r in q2 if lo <= r['w'] < hi]
    if x: res['s2_width_%d_%d' % (lo, hi)] = dict(n=len(x), TAR=float(np.mean([max(r['emb'] @ g['emb'] for g in g1 if g['who'] == r['who']) > thr for r in x])))
print(json.dumps(res, indent=1)); json.dump(res, open(sys.argv[2], 'w'), indent=1)
