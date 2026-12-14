"""Candidate (a), the floor/wall vanishing line, against the per-frame ArUco reference (2026-12-11). Writes ../data/vp_horizon_eval_1211.json.

  PYTHONPATH=. python reports/DoanQuocKien/week-10/scripts/vp_horizon_eval.py "D:/CS532/Autonomous Collaborative Sentry Robot"

Reference per frame: the position-based pitch (sentry/perception/camera_pose.pose_from_corners, H 0.100, roll 0) of every board (ids 0-2, 150 mm, square 0.132 m
above the floor) or tower face (ids 10-13, tower_markers heights) within 2.5 m, reprojection < 2 px; median over the markers of the frame.
Estimate: LSD segments of the rectified frame (not near-vertical, not near-horizontal, >= 25 px), pairwise intersections beyond both segments; with roll 0 every
horizontal vanishing point lies on the horizon row v = cy - fy tan(pitch); the row with the largest noise-weighted vote wins."""
import glob
import json
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from sentry.perception import tower_markers as tm
from sentry.perception.camera import CameraGeometry
from sentry.perception.camera_pose import detect_corners, pose_from_corners

R = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parents[1] / "data" / "vp_horizon_eval_1211.json"
SETS = ["motion_check/class_1", "motion_check/class_1116_1", "motion_check/class_1123c", "deploy/t2_1114_7", "deploy/t2_1116_1", "deploy/finddoor_dry2_1", "deploy/tower_rehearsal_1"]


def reference(geom, img):
    p = []
    for i, c in detect_corners(img):
        if i in (0, 1, 2):
            m, bh = 0.15, 0.132
        elif i in tm.TOWER:
            m, bh, c = tm.MARKER_M, tm.bottom_h(i), tm.upright(i, c)
        else:
            continue
        e = pose_from_corners(geom.undistort_points(c), geom.K, m, bh, geom.height_m, roll_deg=0.0)
        if e and e["distance_m"] < 2.5 and e["reproj_px"] < 2.0:
            p.append(e["pitch_deg"])
    return float(np.median(p)) if p else None


def vp_horizon_row(gray, K, valid, min_len=25.0, tilt_deg=(8.0, 80.0), band=160, kernel_px=2.0):
    s = cv2.createLineSegmentDetector().detect(gray)[0]
    if s is None:
        return None
    s = s.reshape(-1, 4).astype(float)
    h, w = valid.shape
    ends = np.clip(np.round(s), 0, [w - 1, h - 1, w - 1, h - 1]).astype(int)
    s = s[valid[ends[:, 1], ends[:, 0]] & valid[ends[:, 3], ends[:, 2]]]
    L = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
    ang = np.degrees(np.arctan2(np.abs(s[:, 3] - s[:, 1]), np.abs(s[:, 2] - s[:, 0])))
    keep = (L >= min_len) & (ang >= tilt_deg[0]) & (ang <= tilt_deg[1])
    s, L = s[keep], L[keep]
    top = np.argsort(-L)[:120]
    s, L = s[top], L[top]
    if len(s) < 2:
        return None
    ln = np.cross(np.c_[s[:, :2], np.ones(len(s))], np.c_[s[:, 2:], np.ones(len(s))])
    i, j = np.triu_indices(len(s), 1)
    X = np.cross(ln[i], ln[j])
    ok = np.abs(X[:, 2]) > 1e-9
    i, j, X = i[ok], j[ok], X[ok]
    u, v = X[:, 0] / X[:, 2], X[:, 1] / X[:, 2]
    mid = (s[:, :2] + s[:, 2:]) / 2
    di, dj = np.hypot(u - mid[i, 0], v - mid[i, 1]), np.hypot(u - mid[j, 0], v - mid[j, 1])
    sel = (np.abs(v - K[1, 2]) < band) & (np.abs(u - K[0, 2]) < 4 * K[0, 0]) & (di > L[i] / 2) & (dj > L[j] / 2)
    if not sel.any():
        return None
    sig = np.sqrt(kernel_px ** 2 + (0.7 * di / L[i]) ** 2 + (0.7 * dj / L[j]) ** 2)[sel]
    wts = np.sqrt(L[i] * L[j])[sel]
    rows = np.arange(K[1, 2] - band, K[1, 2] + band, 0.5)
    acc = (wts / sig * np.exp(-0.5 * ((rows[:, None] - v[sel][None]) / sig[None]) ** 2)).sum(1)
    return float(rows[int(np.argmax(acc))])


geom = CameraGeometry.from_files(R / "calib/camera.json", R / "calib/camera_pose_tower_1210_1.json")      # only K, D and H are used
out = {}
for s in SETS:
    files = sorted(glob.glob(str(R / "data" / s / "frames/*.jpg")))
    refs = [(f, reference(geom, cv2.imread(f))) for f in files[::max(1, len(files) // 120)]]
    refs = [(f, r) for f, r in refs if r is not None][:60]
    rows, ts = [], []
    for f, ref in refs:
        t0 = time.perf_counter()
        v = vp_horizon_row(cv2.cvtColor(geom.undistort(cv2.imread(f)), cv2.COLOR_BGR2GRAY), geom.K, geom.valid)
        ts.append(1000 * (time.perf_counter() - t0))
        est = None if v is None else math.degrees(math.atan2(geom.K[1, 2] - v, geom.K[1, 1]))
        rows.append([Path(f).name, round(ref, 3), None if est is None else round(est, 3)])
    e = np.array([r[2] - r[1] for r in rows if r[2] is not None])
    out[s] = dict(frames=len(rows), with_estimate=int(e.size), ref_median=round(float(np.median([r[1] for r in rows])), 2) if rows else None,
                  err_median=round(float(np.median(e)), 2) if e.size else None, abs_err_median=round(float(np.median(np.abs(e))), 2) if e.size else None,
                  within_0p5=round(float(np.mean(np.abs(e) < 0.5)), 2) if e.size else None, within_1=round(float(np.mean(np.abs(e) < 1)), 2) if e.size else None,
                  ms_median=round(float(np.median(ts)), 1) if ts else None, rows=rows)
    print(s, {k: v for k, v in out[s].items() if k != "rows"}, flush=True)
OUT.write_text(json.dumps(out, indent=1, allow_nan=False))
print("wrote", OUT)
