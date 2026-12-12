"""Live camera pitch (and roll) from a standing person: no marker page, no new hardware (week-10 prototype, DQK; evidence in
reports/DoanQuocKien/week-10/live_tilt_1211.md). Wired into tools/pursue_live.py behind --auto-pitch log|apply (AutoPitch, 2026-12-12; default off); not in explore_live.

A standing person gives one floor contact (the box bottom, `feet_row_offset_px` higher) and two lengths with a population prior: the shoulder-to-hip
trunk (0.50 m, as in body_range.py) and the box height (stature 1.70 m). For every candidate pitch the floor contact gives the person's distance, which
turns each angular length into metres; the pitch at which the metres equal the prior is the estimate. The two priors are independent: a frame is used
only when both give a pitch and they agree (a seated or bending person, or one with the head or feet cut off, fails that).
On 2026-11-11 (pitch -4.11 deg from an ArUco page, 3 people, 1.2-2.4 m) the per-set error was 0.3 deg RMS. 1 px of feet-row offset = about 0.19 deg.

Convention as camera.py: pitch positive = looking DOWN; roll undone about the principal point exactly like CameraGeometry.ground_point. Camera height fixed.
"""
import copy
import math
from collections import deque

import numpy as np

SHOULDER_L, SHOULDER_R, HIP_L, HIP_R = 5, 6, 11, 12          # COCO keypoint indices
P_GRID = np.radians(np.arange(-30.0, 20.0, 0.05))          # linear interpolation between grid points: error < 0.01 deg


def _rays(geom, raw_pts, roll_deg):
    """raw fisheye pixels -> (right, down) normalised rays with the roll undone (same as CameraGeometry.ground_point)."""
    p = np.asarray(geom.undistort_points(np.asarray(raw_pts, float)), float).reshape(-1, 2)
    du, dv = p[:, 0] - geom.K[0, 2], p[:, 1] - geom.K[1, 2]
    cr, sr = math.cos(math.radians(roll_deg)), math.sin(math.radians(roll_deg))
    return (cr * du + sr * dv) / geom.K[0, 0], (-sr * du + cr * dv) / geom.K[1, 1]


def _crossing(g):
    """pitch (deg) where g (over P_GRID) changes sign, linearly interpolated; None without exactly one crossing."""
    ok = np.isfinite(g[:-1]) & np.isfinite(g[1:])
    idx = np.where(ok & (np.sign(g[:-1]) != np.sign(g[1:])))[0]
    if len(idx) != 1:
        return None
    i = idx[0]
    t = g[i] / (g[i] - g[i + 1])
    return math.degrees(P_GRID[i] + t * (P_GRID[i + 1] - P_GRID[i]))


def _solve(geom, foot, points, roll_deg):
    """-> (floor distance of the feet, [height above the floor of each point standing over the feet]) for every pitch in P_GRID."""
    x, y = _rays(geom, [foot] + list(points), roll_deg)
    cp, sp = np.cos(P_GRID)[:, None], np.sin(P_GRID)[:, None]
    fwd, down = cp - sp * y[None], sp + cp * y[None]          # (pitch, point)
    horiz = np.hypot(fwd, x[None])
    with np.errstate(divide="ignore", invalid="ignore"):
        dist = np.where(down[:, 0] > 1e-6, geom.height_m / down[:, 0], np.nan) * horiz[:, 0]
        heights = geom.height_m - dist[:, None] * down[:, 1:] / horiz[:, 1:]
    return dist, heights


def person_pitch(geom, box, kxy, kconf, roll_deg=0.0, feet_row_offset_px=3.5, stature_m=1.70, trunk_m=0.50, conf_min=0.8,
                 max_disagree_deg=0.8, edge_px=3):
    """box: (x1, y1, x2, y2) raw pixels of one person; kxy (17, 2) raw keypoints, kconf (17,). -> dict(pitch_deg, trunk_deg, stature_deg, distance_m, x)
    or None. Needs the whole body in the frame (feet and head not on the image edge) and confident shoulders and hips."""
    x1, y1, x2, y2 = (float(v) for v in box)
    w, h = geom.size
    if y1 <= edge_px or y2 >= h - 1 - edge_px or len(kxy) < 13 or min(float(kconf[i]) for i in (SHOULDER_L, SHOULDER_R, HIP_L, HIP_R)) < conf_min:
        return None
    kxy = np.asarray(kxy, float)
    uc = (x1 + x2) / 2.0
    foot = (uc, y2 - feet_row_offset_px)
    dist, hgt = _solve(geom, foot, [(uc, y1), (kxy[SHOULDER_L] + kxy[SHOULDER_R]) / 2, (kxy[HIP_L] + kxy[HIP_R]) / 2], roll_deg)
    st, tr = _crossing(hgt[:, 0] - stature_m), _crossing(hgt[:, 1] - hgt[:, 2] - trunk_m)
    if st is None or tr is None or abs(st - tr) > max_disagree_deg:
        return None
    p = (st + tr) / 2.0
    i = int(np.argmin(np.abs(P_GRID - math.radians(p))))
    return dict(pitch_deg=p, trunk_deg=tr, stature_deg=st, distance_m=float(dist[i]),
                x=float((geom.undistort_points([foot])[0][0] - geom.K[0, 2]) / geom.K[0, 0]))


class PersonTilt:
    """Median of the last `n` accepted person estimates sets geometry pitch (and roll when the person was seen across `min_x_spread` of normalised image
    width: the roll is the one that makes all bearings agree). Once `min_samples` are in, an estimate more than `max_jump_deg` from the median is rejected.
    The pose file's pitch is only the value until then (it may be stale: -2.02 deg on 12-11 when the person says -10). Without a person the last value stays."""

    def __init__(self, geometry, n=30, min_samples=5, max_jump_deg=3.0, fit_roll=True, min_x_spread=0.5, roll_range_deg=5.0, **person_kw):
        self.geometry, self.min_samples, self.max_jump, self.fit_roll, self.min_x_spread = geometry, min_samples, max_jump_deg, fit_roll, min_x_spread
        self.roll_range = roll_range_deg
        self.person_kw = person_kw
        self.pitch_deg, self.roll_deg = math.degrees(geometry.pitch), math.degrees(geometry.roll)
        self.obs, self.hist = deque(maxlen=n), deque(maxlen=n)
        self.rejected = self.accepted = 0

    def update(self, box, kxy, kconf):
        """One tracked person of one frame. -> the accepted estimate dict, or None."""
        est = person_pitch(self.geometry, box, kxy, kconf, roll_deg=self.roll_deg, **self.person_kw)
        if est is None:
            return None
        if len(self.hist) >= self.min_samples and abs(est["pitch_deg"] - self.pitch_deg) > self.max_jump:
            self.rejected += 1
            return None
        self.obs.append((tuple(box), np.asarray(kxy, float), np.asarray(kconf, float)))
        self.hist.append(est)
        self.accepted += 1
        if len(self.hist) < self.min_samples:
            return est
        xs = [e["x"] for e in self.hist]
        if self.fit_roll and max(xs) - min(xs) >= self.min_x_spread and self.accepted % 5 == 0:
            self.roll_deg = self._fit_roll()
            self.hist = deque((e for e in (person_pitch(self.geometry, *o, roll_deg=self.roll_deg, **self.person_kw) for o in self.obs) if e),
                              maxlen=self.hist.maxlen)
        self.pitch_deg = float(np.median([e["pitch_deg"] for e in self.hist]))
        self.geometry.set_pitch_deg(self.pitch_deg)
        self.geometry.roll = math.radians(self.roll_deg)
        return est

    def _fit_roll(self):
        """A roll error r tilts the per-person pitch with the normalised column x: d(pitch)/dx = -r (deg per unit x, checked in
        tests/test_person_tilt.py). Fit the slope of the window's estimates and take it out; clipped to +/- roll_range_deg."""
        x, p = np.array([e["x"] for e in self.hist]), np.array([e["pitch_deg"] for e in self.hist])
        slope = float(np.polyfit(x, p, 1)[0])
        return float(np.clip(self.roll_deg - slope, -self.roll_range, self.roll_range))


class AutoPitch:
    """tools/pursue_live --auto-pitch: PersonTilt on a PRIVATE copy of the geometry (the live one is untouched unless `apply`), plus the audit values for log.csv.
    A frame's estimate counts as confident when (1) the two person priors agreed (person_pitch accepted it), (2) `n_consecutive` frames in a row were accepted,
    (3) the median-filtered pitch is within `band_deg` of the REGISTERED pitch (the pose file's). With `apply`, only then the live pitch moves, by `alpha` of the
    gap per confident frame (EMA); roll is estimated and logged, never applied (unverified, see live_tilt_1211.md). Never claims accuracy: no ground truth yet."""

    def __init__(self, geometry, apply=False, band_deg=6.0, n_consecutive=8, alpha=0.05, **tilt_kw):
        self.live, self.apply, self.band, self.n, self.alpha = geometry, apply, band_deg, n_consecutive, alpha
        self.registered = math.degrees(geometry.pitch)
        self.tilt = PersonTilt(copy.copy(geometry), **tilt_kw)
        self.used, self.run = self.registered, 0

    def update(self, box, kxy, kconf):
        """box/kxy/kconf of the tracked target's pose person, or None. -> dict of log columns (rounded)."""
        e = None if box is None else self.tilt.update(box, kxy, kconf)
        self.run = self.run + 1 if e is not None else 0
        est = self.tilt.pitch_deg if len(self.tilt.hist) >= self.tilt.min_samples else None
        confident = e is not None and est is not None and self.run >= self.n and abs(est - self.registered) <= self.band
        if confident and self.apply:
            self.used += self.alpha * (est - self.used)
            self.live.set_pitch_deg(self.used)
        r = lambda v: None if v is None else round(float(v), 3)
        return dict(pitch_reg_deg=r(self.registered), pitch_est_deg=r(est), pitch_frame_deg=r(e and e["pitch_deg"]), pitch_disagree_deg=r(e and abs(e["trunk_deg"] - e["stature_deg"])),
                    pitch_run=self.run, roll_est_deg=r(self.tilt.roll_deg), pitch_used_deg=r(math.degrees(self.live.pitch)), pitch_conf=int(confident))
