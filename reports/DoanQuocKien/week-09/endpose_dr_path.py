import sys, math, numpy as np, cv2
from pathlib import Path
from sentry.nav.localization import LocalizationTracker, wrap_angle
run = Path(sys.argv[1]); anchors = sys.argv[2]
tr = LocalizationTracker(camera_calib="calib/camera.json"); tr.load_anchors_csv(anchors)
fr = sorted((run/"frames").glob("*.jpg"), key=lambda p: float(p.stem.split("_")[1]))
rows = []
for p in fr:
    for d in tr.detect_markers(cv2.imread(str(p))):
        if d.marker_id not in tr.anchors: continue
        a = tr.anchors[d.marker_id]
        R, _ = cv2.Rodrigues(d.rvec); P = -R.T @ d.tvec
        xr, zr = float(P[0][0]), float(P[2][0]); th = a.yaw_rad
        x = a.x + zr*math.cos(th) - xr*math.sin(th); y = a.y + zr*math.sin(th) + xr*math.cos(th)
        yaw = wrap_angle(a.yaw_rad + math.atan2(R[0,2], R[2,2]))
        rows.append((float(p.stem.split("_")[1]), d.distance_m, x, y, math.degrees(yaw)))
print(len(fr), "frames,", len(rows), "with marker 0")
for r in rows[:2] + rows[-6:]: print("t %.2f dist %.2f -> x %.3f y %.3f yaw %.1f" % r)
last = np.array(rows[-8:]); print("last 8 median: x %.3f y %.3f yaw %.1f | std x %.3f y %.3f" % (*np.median(last[:,2:],axis=0), last[:,2].std(), last[:,3].std()))
d = np.array([r[1] for r in rows]); t = np.array([r[0] for r in rows])
print("dists:", " ".join("%.2f" % v for v in d))
print("first 4 median %.2f, last 6 median %.2f -> travelled %.2f m (spread first %.2f last %.2f)" % (np.median(d[:4]), np.median(d[-6:]), np.median(d[:4]) - np.median(d[-6:]), d[:4].std(), d[-6:].std()))
print("time span of marker frames %.1f s" % (t[-1]-t[0]))
tt = t - t[0]; A = np.polyfit(tt, d, 1); res = d - np.polyval(A, tt)
print("fit: speed %.3f m/s (range falls), residual std %.3f; drive lasted 4.3 s, frames cover %.1f s" % (-A[0], res.std(), tt[-1]))
sl = []
for k in range(200):                                   # bootstrap the slope
    i = np.random.RandomState(k).choice(len(tt), len(tt)); sl.append(-np.polyfit(tt[i], d[i], 1)[0])
print("slope 5-95%%: %.3f .. %.3f m/s -> over 4.3 s: %.2f .. %.2f m (model: 1.20 m = 0.279 m/s)" % (np.percentile(sl,5), np.percentile(sl,95), 4.3*np.percentile(sl,5), 4.3*np.percentile(sl,95)))
