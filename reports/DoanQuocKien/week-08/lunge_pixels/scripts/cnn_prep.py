# Build 10-frame grey crop stacks (48x48, box = 1.4*bbox of the target frame) for D4 pose-ok frames; stride 2 (positives stride 1).
import sys, json, numpy as np, cv2
from collections import deque
sys.argv = ['x']; exec(open('cv_all.py').read().split('tot_hit=0')[0])
N = 10; S = 48
def stacks(jdir, pose_dir, want):
    recs = [json.loads(l) for l in open(pose_dir / 'strikes.jsonl', 'rb').read().split(b'\n')[:-1]]
    files = sorted(jdir.glob('*.jpg')); assert len(files) == len(recs), (len(files), len(recs))
    dq = deque(maxlen=N); out = {}
    for i, (f, r) in enumerate(zip(files, recs)):
        dq.append(cv2.imread(str(f), cv2.IMREAD_GRAYSCALE))
        if i in want and len(dq) == N and r['people_count'] == 1:
            x0, y0, x1, y1 = r['bbox']; side = 1.4 * max(x1 - x0, y1 - y0, 20); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            sc = S / side; M = np.array([[sc, 0, S / 2 - sc * cx], [0, sc, S / 2 - sc * cy]], np.float32)
            out[i] = np.stack([cv2.warpAffine(g, M, (S, S), flags=cv2.INTER_AREA, borderValue=127) for g in dq])
    return out
D = L.DATA
wl = {i for i in range(len(tl)) if okl[i] and (pos[i] or i % 2 == 0)}
wn = {i for i in range(len(tn)) if okn[i] and inn[i] and i % 2 == 0}
sl = stacks(D / 'D4_lunges/jetbot', D / 'D4_lunges/pose-final', wl); print('lunge stacks', len(sl), flush=True)
sn = stacks(D / 'D4/jetbot', D / 'D4/pose-neg', wn); print('neg stacks', len(sn), flush=True)
np.savez_compressed('cnn_stacks.npz', li=np.array(list(sl)), lx=np.stack(list(sl.values())), ni=np.array(list(sn)), nx=np.stack(list(sn.values())))
