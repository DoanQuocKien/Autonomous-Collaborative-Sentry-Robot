"""Harmony4D sword2 3D joints -> synthetic robot-camera pose records (same schema as D4 strikes.jsonl).
Camera = the person being attacked (0.3 m in front of their hips, 0.10 m above floor), 160deg fisheye from calib/camera.json,
yaw fixed per 4 s window (random +-25 deg around the direction to the attacker). Lunge label heuristic: peak of the attacker's hip
speed toward the target (5-frame mean) above V_LUNGE. FPS 20 is an ASSUMPTION (matches D4 pose rate)."""
import sys, glob, json, numpy as np, cv2
from pathlib import Path
R = Path('D:/CS532/Autonomous Collaborative Sentry Robot'); OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
V_LUNGE = float(sys.argv[2]) if len(sys.argv) > 2 else 1.5
FPS = 20.0; WIN = 80; SEED = 0
cam = json.load(open(R / 'calib/camera.json')); K = np.array(cam['K'], np.float64); D = np.array(cam['D'], np.float64).reshape(-1)[:4].reshape(4, 1)
rng = np.random.default_rng(SEED)
events = {}
for seq in ('009_sword2', '010_sword2'):
    fs = sorted(glob.glob(str(R / 'data/public/harmony4d_sword2_test/extracted/05_sword2' / seq / 'processed_data/poses3d/*.npy')))
    P = [np.load(f, allow_pickle=True).item() for f in fs]
    P = [p for p in P if 'aria01' in p and 'aria02' in p]
    J = {k: np.stack([p[k][:, :3] for p in P]) for k in ('aria01', 'aria02')}
    floor = min(J['aria01'][:, 15:17, 2].min(), J['aria02'][:, 15:17, 2].min()) - 0.07
    for att, tgt in (('aria01', 'aria02'), ('aria02', 'aria01')):
        A, B = J[att], J[tgt]; n = len(A)
        hipA = A[:, 11:13].mean(1); hipB = B[:, 11:13].mean(1)
        u = hipB[:, :2] - hipA[:, :2]; u /= np.linalg.norm(u, axis=1, keepdims=True)
        vel = np.zeros(n); vel[2:-2] = [((hipA[i + 2, :2] - hipA[i - 2, :2]) / (4 / FPS) * u[i]).sum() for i in range(2, n - 2)]
        pk = [i for i in range(3, n - 3) if vel[i] > V_LUNGE and vel[i] == vel[max(0, i - 10):i + 11].max()]
        name = '%s_%s' % (seq, att); events[name] = [float(i / FPS) for i in pk]
        recs = []
        for w0 in range(0, n - WIN + 1, WIN):
            d0 = -u[w0]; ang0 = np.arctan2(-d0[1], -d0[0])      # direction to the attacker, seen from the target
            yaw = np.arctan2(u[w0][1] * -1, u[w0][0] * -1) + np.deg2rad(rng.uniform(-25, 25))
            f = np.array([np.cos(yaw), np.sin(yaw), 0.0]); rt = np.array([f[1], -f[0], 0.0])
            for i in range(w0, w0 + WIN):
                c = np.array([hipB[i, 0], hipB[i, 1], floor + 0.10]) + 0.3 * np.array([np.cos(yaw), np.sin(yaw), 0])
                rel = A[i] - c
                pc = np.stack([rel @ rt, -rel[:, 2], rel @ f], 1)
                ok = pc[:, 2] > 0.15
                xy = np.zeros((17, 2))
                if ok.any():
                    pr, _ = cv2.fisheye.projectPoints(pc[ok].reshape(-1, 1, 3), np.zeros(3), np.zeros(3), K, D)
                    xy[ok] = pr.reshape(-1, 2)
                xy += rng.normal(0, 1.5, xy.shape)
                conf = np.where(ok & (xy[:, 0] > 2) & (xy[:, 0] < 637) & (xy[:, 1] > 2) & (xy[:, 1] < 477), 0.9, 0.1)
                v = conf > 0.5
                if v.sum() < 8: bb = [0, 0, 1, 1]
                else:
                    x0, y0 = xy[v].min(0); x1, y1 = xy[v].max(0); pd = 0.05 * max(x1 - x0, y1 - y0); bb = [x0 - pd, y0 - pd, x1 + pd, y1 + pd]
                t = i / FPS
                recs.append(dict(t=t, t_cap=t, epoch=w0 // WIN, seq=i, people_count=1 if v.sum() >= 8 else 0, bbox=bb,
                                 keypoints_xy=xy.tolist() if v.sum() >= 8 else [], keypoints_conf=conf.tolist() if v.sum() >= 8 else [], strike=False))
        d = OUT / name; d.mkdir(exist_ok=True)
        (d / 'strikes.jsonl').write_text('\n'.join(json.dumps(r) for r in recs) + '\n')
        print(name, n, 'frames', len(recs), 'events', len(pk), 'peak vel pctl', np.percentile(vel, [50, 90, 99]).round(2), flush=True)
json.dump(events, open(OUT / 'events.json', 'w'))
