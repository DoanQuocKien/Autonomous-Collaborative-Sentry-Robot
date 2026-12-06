"""LIVE pursuit of one person with the JetBot (first version, 2026-11-05): robot video -> person detector + ByteTrack -> foot-point ground distance -> InterceptionController (PD pursuit at 1.2 m,
HOLD when the target stops) -> (v, w) over UDP, with the same safety interlock as tools.deploy_live. Supervised only.
Obstacles (2026-11-15 audit, NOT yet tried on the robot; one more YOLO pass per frame): the obstacle detector (no person class) runs on every frame. The nearest obstacle WITH a floor
distance goes to the controller's pursuit override (turn away below 0.5 m, no forward motion below 0.35 m); an obstacle WITHOUT a distance (glossy floor, cut-off box) low in the
image blocks forward motion (the Explorer's rule). On the glossy classroom floor most obstacles have no distance (--floor unknown makes them all unresolved), so expect stops, not detours.

  python -m tools.pursue_live --label home_1 --camera-pose calib/camera_pose_self_<today>.json --dry-run            # robot connected, video processed, NO commands sent
  python -m tools.pursue_live --label home_1 --camera-pose calib/camera_pose_self_<today>.json                      # drives: hold R1 (e-stop armed: hold Start 1.5 s first)
  python -m tools.pursue_live --label try --camera-pose calib/camera_pose_self_<today>.json --replay data/some_frames   # no robot: images in a folder, commands only printed and logged

SAFETY (all of them apply, none can be turned off):
  * the robot moves only while R1 is held with the e-stop armed (latch file polled over SSH every 0.2 s; two failed polls stop the run); `--no-estop` does not exist here;
  * every command is legal for the motors (controllers.py) and the sender repeats a command only while it is fresh (0.25 s), then sends a stop; the robot's own watchdog is 0.3 s;
  * no person tracked for 0.6 s, or no fresh frame for 0.5 s: stop. A lost target for --lost-end-s (5 s) ends the run (no switching to another person; with --search the robot spins to find one first);
  * feet cut off by the image bottom or no floor intersection: no translation, yaw centring only;
  * an obstacle without a distance low in the image: no forward motion; a resolved obstacle nearer than 0.35 m: no forward motion either (controller override);
  * a start battery below --min-battery (11.4 V) refuses to start; run `python -m tools.self_pose` on today's floor first and pass its file as --camera-pose (a stale pitch gives wrong distances).
The target is the largest person within --lock-range (3.5 m) at the first valid frame, kept by its ByteTrack id. One person in the scene is the first test.

OUTPUT data/pursuit/<label>_<n>/: log.csv (one row per processed frame), summary.json (the T2 numbers of plan 4.3: fraction of tracked frames with the distance within 1.2 +/- 0.2 m and the box centre within +/- 10 % of the frame width,
hold events, end reason, battery). Video frames are saved by default only when --out is under the gitignored data/ (--save-frames elsewhere is refused, --no-save-frames to skip; people are in them: local only, never committed).
"""
import argparse
import csv
import dataclasses
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

from sentry.nav.standoff import standoff_parked
from sentry.nav.explore import Explorer, ExploreSettings, fresh_command
from sentry.perception.body_range import iou, trunk_range
from sentry.perception.camera import GroundPoint

ESTOP_LATCH = "/home/jetbot/sentry/ESTOP"
from sentry.config import frames_allowed, load as _load_cfg
MIN_BATTERY_V = _load_cfg()["safety"]["min_battery_live_v"]       # config.toml [safety]
LINK_STALE_S = 0.5
OBS_STALE_S = 0.6
YAW_PULSE_S = 0.08                            # a yaw-only pulse is sent for at most this long (wall clock, enforced by the sender)
FRESH_S = 0.25                                # command freshness on the wire (sentry.nav.explore.fresh_command default)
DIST_MEDIAN_N = 5                             # frames in the median that decides the standoff dead band (the foot-row range jitters by 0.2 m when the robot starts or stops)
TRUNK_WINDOW = 10                             # causal median over the last frames of the trunk-based range (0.5 s at 20 fps)
TRUNK_IOU = 0.4                               # pose person matched to a tracked box by IoU
LAST_FRAME_S = 0.05                           # the last row stands for one frame period
TIME_CAP_S = 0.25                             # an interval between two processed frames counts at most this much in the time-based fractions
CENTRE_TOL_WIDTH = 0.10                       # plan: bbox centre within +/- 10 % of the FULL frame width
MAX_PROCESS_S = 0.5                           # longer than this for one frame: stop instead of driving on it
FEET_MARGIN_PX = 3
YAW_DEADBAND = 0.10                           # |yaw_err| inside the +/-10 % centre band: no yaw-only command (the smallest legal turn, 0.45, is about 125 deg/s)
SEARCH_AFTER_S = 0.6                          # --search: no target this long -> spin to find a person
YAW_PULSE_PERIOD = 3                          # yaw-only commands: one frame on, two frames off (about 6 deg per pulse instead of 14+ deg bursts)
REACQ_YAW_GATE = 0.6                          # re-lock gate: the only person in view within this yaw_err (normalised, 0.6 = about 48 deg) and 1.0 m of the last position
REACQ_DIST_GATE_M = 1.0
REACQ_MAX_LOST_S = 3.0


COLS = ["t", "track_id", "dist_m", "forward_m", "left_m", "yaw_err", "feet_cut", "range_src", "foot_forward_m", "v_req", "w_req", "v", "w", "suppressed", "mode", "event", "obstacle_m", "obstacle_blocked", "tracks"]


def obstacle_input(obs, size, unresolved_bottom=None):
    """ObstacleResult -> (nearest distance m or None, its bearing rad (+ = left), blocked). blocked: an obstacle WITHOUT a distance is near by the
    Explorer's rule (box bottom below 55 % of the image height, or cut off by the border); stop_m = 0 keeps resolved obstacles for the controller."""
    near = min(obs.ground_points, key=lambda g: g.distance_m, default=None)
    blocked = Explorer(ExploreSettings(stop_m=0.0, **({} if unresolved_bottom is None else {"unresolved_bottom": unresolved_bottom})), size).blocking(obs)[0]
    return (None, 0.0, blocked) if near is None else (near.distance_m, math.atan2(near.left_m, near.forward_m), blocked)


def command_to_send(cmd, now):
    """-> (v, w) the sender may transmit at `now`. Freshness as everywhere (0.25 s), and a yaw-only command (a pulse) expires YAW_PULSE_S after it was computed,
    whatever the video does: a stalled next frame must not turn a one-frame pulse into 0.25 s of rotation (HNHL review of PR #99)."""
    if cmd["v"] == 0.0 and cmd["w"] != 0.0 and now - cmd["t"] > YAW_PULSE_S:
        return 0.0, 0.0
    return fresh_command(cmd["v"], cmd["w"], cmd["t"], now)


def write_status(path, pursuit, state, ended=False):
    """Live numbers for tools.trial_ui (monitoring only; never raises: a failed status write must not touch the drive). One small JSON, replaced atomically each frame."""
    if not path:
        return
    try:
        rows = pursuit.rows
        last = rows[-1] if rows else {}
        s = pursuit.summary() if rows else {}
        doc = dict(wall=time.time(), ended=ended, state=state, t=last.get("t"), mode=last.get("mode"), dist_m=last.get("dist_m"), v=last.get("v"), w=last.get("w"),
                   frames=len(rows), tracked=s.get("coverage_tracked_fraction"), in_band=s.get("time_fraction_distance_in_band_of_run"),
                   centred=s.get("time_fraction_centred_of_run"), holds=s.get("hold_events"))
        tmp = str(path) + ".tmp"
        Path(tmp).parent.mkdir(parents=True, exist_ok=True)
        Path(tmp).write_text(json.dumps(doc, allow_nan=False))
        os.replace(tmp, str(path))
    except Exception:
        pass


def save_run(out, label, rows, summary, saved):
    """Write log.csv, summary.json and (optionally) the frames into a NEW run directory <out>/<label>_<n>; -> the directory."""
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    taken = [int(p.name[len(label) + 1:]) for p in out_dir.glob(label + "_*") if p.name[len(label) + 1:].isdigit()]
    n = 1 + max(taken, default=0)                                              # one past the HIGHEST existing number (a hole such as x_1, x_3 must not reuse 3)
    while True:
        run_dir = out_dir / ("%s_%d" % (label, n))
        try:
            run_dir.mkdir(exist_ok=False)                                      # atomic claim: two runs can never write into the same directory
            break
        except FileExistsError:
            n += 1
    with open(run_dir / "log.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=COLS)
        wr.writeheader()
        wr.writerows(rows)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1, allow_nan=False))
    if saved:
        (run_dir / "frames").mkdir(exist_ok=True)
        for t_, jpg in saved:
            (run_dir / "frames" / ("%.3f.jpg" % t_)).write_bytes(jpg)
    return run_dir


def validate_session_params(a, feet_row_offset_px, trunk_m, trunk_conf, target_m):
    """Refuse a bad session parameter (NaN, infinity, a physically impossible value) BEFORE any live resource starts (HNHL review of PR #99)."""
    def need(name, v, lo, hi):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
            raise SystemExit("ABORT: %s = %r is not a finite value in [%g, %g]" % (name, v, lo, hi))
    need("--feet-row-offset-px", feet_row_offset_px, 0.0, 15.0)
    need("--lock-range", a.lock_range, target_m + 0.3, 8.0)             # the lock range must exceed the standoff
    need("--lost-end-s", a.lost_end_s, 0.5, 60.0)
    need("--seconds", a.seconds, 0.1, 3600.0)
    need("--wait", a.wait, 1.0, 600.0)
    need("--min-battery", a.min_battery, 10.5, 13.0)                      # 10.5 V is the project's stop limit
    need("[pursuit] trunk_length_m", trunk_m, 0.30, 0.80)
    need("[pursuit] trunk_conf_min", trunk_conf, 0.5, 1.0)


def foot_point(ground_point, undistort_points, xyxy, size, feet_row_offset_px=0.0):
    """-> (GroundPoint or None, feet_cut, yaw_err). The feet are the bottom centre of the person box (raw pixels, undistorted for the floor ray). yaw_err = (image centre - box centre) / half width, + = the person is to the LEFT.
    feet_cut: the box touches the bottom image edge, so its lower edge is not the floor contact.
    feet_row_offset_px: the detector box bottom sits a few pixels below the real floor contact (2.5-6 px measured on 2026-11-07, bare feet); the floor ray is taken that many pixels higher."""
    w, h = size
    x1, y1, x2, y2 = xyxy
    feet_cut = y2 >= h - FEET_MARGIN_PX
    (uf, vf), (uc, _) = undistort_points([[(x1 + x2) / 2.0, y2 - feet_row_offset_px], [(x1 + x2) / 2.0, (y1 + y2) / 2.0]])
    yaw_err = (w / 2.0 - uc) / (w / 2.0)
    gp = None if feet_cut else ground_point(float(uf), float(vf))
    return gp, feet_cut, float(yaw_err)


class Pursuit(object):
    """The pure decision logic (no hardware): feed it the tracked boxes of each frame, get (v, w) and a log row. Testable with fakes."""

    def __init__(self, controller, model, ground_point, undistort_points, size, lock_range_m=3.5, lost_stop_s=OBS_STALE_S, lost_end_s=5.0, feet_row_offset_px=0.0, integrate=True, trunk_fn=None):
        self.trunk_fn = trunk_fn                   # callable(kxy, kconf) -> (forward_m, left_m) or None; None = foot-row range only
        self._trunk_hist = {}                      # track id -> recent (forward, left) from the trunk length
        self.integrate = integrate                 # False in dry-run and replay: no command reaches the robot, so the dead-reckoned pose must not move
        self.ctl, self.model, self.ground_point, self.undistort_points, self.size = controller, model, ground_point, undistort_points, size
        self.lock_range_m, self.lost_stop_s, self.lost_end_s = lock_range_m, lost_stop_s, lost_end_s
        self.feet_row_offset_px = feet_row_offset_px
        self.target_id = None
        self.pose = [0.0, 0.0, 0.0]               # dead reckoning from the commands: the hold detector needs the robot's own motion
        self.cmd, self.t_prev, self.t_seen = (0.0, 0.0), None, None
        self.end_reason = None
        self.rows = []
        self.hold_events = []
        self.last_seen = None                      # (yaw_err, distance or None) of the target when last seen
        self._lost_ref = None
        self.search_w, self._search_dir = 0.0, 1.0   # search_w > 0: spin to find the person again (--search)
        self._yaw_phase = 0
        self._dist_hist = []                       # recent ranges of the target (m), for the dead band
        self._parked = False                       # standoff hysteresis state (sentry.nav.standoff)

    def _advance(self, t):
        """Integrate the command the robot actually received since the last frame: it stays on the wire for its freshness window (FRESH_S, a yaw pulse only YAW_PULSE_S),
        whatever the frame gap, then the robot is stopped. Sub-stepped so a long interval stays accurate. Simulated pose (commands, not odometry)."""
        if self.t_prev is not None and self.integrate:
            v, w = self.cmd
            fresh = YAW_PULSE_S if (v == 0.0 and w != 0.0) else FRESH_S
            applied = max(0.0, min(t - self.t_prev, fresh))
            if applied > 0.0:
                n = max(1, int(math.ceil(applied / 0.02)))
                h = applied / n
                v_m, w_r = self.model.body_speeds(v, w)
                x, y, yaw = self.pose
                for _ in range(n):
                    x += v_m * math.cos(yaw) * h
                    y += v_m * math.sin(yaw) * h
                    yaw = math.atan2(math.sin(yaw + w_r * h), math.cos(yaw + w_r * h))
                self.pose = [x, y, yaw]
        self.t_prev = t

    def avoid_step(self, t, v, w, phase):
        """A tower manoeuvre (sentry.nav.tower_avoid) drives instead of the pursuit this frame: the pose follows what was sent, the log row says TOWER_<phase>."""
        self._advance(t)
        self.cmd = (v, w)
        self.rows.append(dict(t=round(t, 3), track_id=None, dist_m=None, forward_m=None, left_m=None, yaw_err=None, feet_cut=None, range_src=None, foot_forward_m=None, v_req=round(v, 3), w_req=round(w, 3),
                              v=round(v, 3), w=round(w, 3), suppressed=0, mode="TOWER_" + phase, event=None, obstacle_m=None, obstacle_blocked=0, tracks=""))

    def resume_after_avoid(self, t):
        """The manoeuvre is over (seconds of blind driving): forget the target and the controller state, so the largest person within the lock range is locked again (the tracker may have given the person a new id)."""
        self.target_id, self.t_seen, self.last_seen = None, None, None
        self._lost_ref = t                         # no person seen since the handover: --lost-end-s counts from here
        self._dist_hist, self._trunk_hist, self._yaw_phase = [], {}, 0
        self._parked = False
        self.ctl.reset()
        if self.rows:
            self.rows[-1]["event"] = "TOWER_RESUME"

    def override_command(self, v, w):
        """The caller did not send the command computed by update() (a slow frame): the pose and the log must describe what was really sent."""
        self.cmd = (v, w)
        if self.rows:
            self.rows[-1].update(v=round(v, 3), w=round(w, 3), suppressed=1)

    def update(self, t, tracks, people=None, obstacles=None):
        """tracks: [(track_id, (x1, y1, x2, y2))] of this frame in raw pixels; people: [(box, keypoints_xy, keypoints_conf)] from the pose model (only with trunk_fn);
        obstacles: obstacle_input(...) of this frame, or None (no obstacle detector). -> (v, w)."""
        self._advance(t)
        ob_m, ob_bearing, ob_blocked = obstacles if obstacles is not None else (None, 0.0, False)
        row = dict(t=round(t, 3), track_id=None, dist_m=None, forward_m=None, left_m=None, yaw_err=None, feet_cut=None, range_src=None, foot_forward_m=None, v_req=0.0, w_req=0.0, v=0.0, w=0.0, suppressed=0, mode="NO_TARGET", event=None,
                   obstacle_m=None if ob_m is None else round(ob_m, 3), obstacle_blocked=int(ob_blocked),
                   tracks=";".join("%d:%d,%d,%d,%d" % ((tid,) + tuple(int(q) for q in xyxy)) for tid, xyxy in tracks))
        valid, reacq = {}, False
        for tid, xyxy in tracks:
            gp, cut, ye = foot_point(self.ground_point, self.undistort_points, xyxy, self.size, self.feet_row_offset_px)
            valid[tid] = (xyxy, gp, cut, ye)
        src = {}
        if self.trunk_fn is not None:
            for tid, (xyxy, gp, cut, ye) in list(valid.items()):
                best = max(((iou(xyxy, pb), (kx, kc)) for pb, kx, kc in (people or [])), key=lambda m: m[0], default=None)
                est = self.trunk_fn(*best[1]) if best is not None and best[0] >= TRUNK_IOU else None
                if est is None:
                    src[tid] = "foot"
                    continue
                hist = (self._trunk_hist.get(tid, []) + [est])[-TRUNK_WINDOW:]
                self._trunk_hist[tid] = hist
                fwd, left = float(np.median([h[0] for h in hist])), float(np.median([h[1] for h in hist]))
                src[tid] = "trunk"
                valid[tid] = (xyxy, GroundPoint(fwd, left), cut, ye)                 # the trunk range replaces the foot-row range (the feet may even be cut off)
                src[tid] = ("trunk", gp.forward_m if gp is not None else None)
        if self.target_id is None:
            cands = [(max(0.0, (b[0][2] - b[0][0]) * (b[0][3] - b[0][1])), tid) for tid, b in valid.items() if b[1] is not None and b[1].distance_m <= self.lock_range_m]
            if cands:
                self.target_id = max(cands)[1]
        if self.target_id is not None and self.target_id not in valid and self.t_seen is not None and self.last_seen is not None and t - self.t_seen <= REACQ_MAX_LOST_S:
            # the tracker may have given the same person a new id after a blur: re-lock only on ONE person near the last position
            near = [tid for tid, b in valid.items() if abs(b[3] - self.last_seen[0]) <= REACQ_YAW_GATE
                    and (b[1] is None or self.last_seen[1] is None or abs(b[1].distance_m - self.last_seen[1]) <= REACQ_DIST_GATE_M)]
            if len(valid) == 1 and len(near) == 1:
                self.target_id = near[0]
                reacq = True
        if self.target_id is not None and self.target_id in valid:
            self.t_seen = t
            xyxy, gp, cut, ye = valid[self.target_id]
            row.update(track_id=self.target_id, yaw_err=round(ye, 4), feet_cut=int(cut))
            tr = src.get(self.target_id)
            if self.trunk_fn is not None:
                row.update(range_src=("trunk" if isinstance(tr, tuple) else "foot"), foot_forward_m=(round(tr[1], 3) if isinstance(tr, tuple) and tr[1] is not None else None))
            if gp is None:                                           # feet cut off / no floor intersection: no translation, yaw centring only
                v, w, _ = self.ctl.hold.compute(t, ye)
                row.update(mode="YAW_ONLY")
            else:
                out = self.ctl.step(t, tuple(self.pose), (gp.forward_m, gp.left_m), ye, obstacle_dist_m=ob_m, obstacle_bearing_rad=ob_bearing)
                v, w = out.v, out.w
                row.update(dist_m=round(gp.distance_m, 3), forward_m=round(gp.forward_m, 3), left_m=round(gp.left_m, 3), mode=out.mode, event=out.event)
                if out.event:
                    self.hold_events.append((round(t, 2), out.event))
            row.update(v_req=round(v, 3), w_req=round(w, 3))
            if gp is not None:
                self._dist_hist = (self._dist_hist + [gp.distance_m])[-DIST_MEDIAN_N:]
                self._parked = standoff_parked(self._parked, self._dist_hist, self.ctl.pursuit.cfg.target_distance_m)
                if v != 0.0 and self._parked:
                    v = 0.0                                          # inside the plan's standoff band: stand still (no creeping, no reversing); the hold detector can then see a still target
            if ob_blocked and v > 0.0:
                v = 0.0                                              # an obstacle without a distance is near: no forward motion (yaw and backing away stay allowed)
            self.last_seen = (ye, gp.distance_m if gp is not None else None)
            if abs(ye) > 0.05:
                self._search_dir = 1.0 if ye > 0 else -1.0           # + yaw_err = the person is on the left
            if abs(v) < 1e-9 and w != 0.0:                           # yaw-only: dead band, then short pulses
                self._yaw_phase = (self._yaw_phase + 1) % YAW_PULSE_PERIOD
                if abs(ye) <= YAW_DEADBAND or self._yaw_phase != 1:
                    w = 0.0
            else:
                self._yaw_phase = 0
        else:
            v = w = 0.0                                              # no target this frame: stop now (the sender also stops a stale command)
            if self.search_w and (self.t_seen is None or t - self.t_seen >= SEARCH_AFTER_S):
                self.target_id = None                                # lost for a while: any person within the lock range is the new target
                self._yaw_phase = (self._yaw_phase + 1) % YAW_PULSE_PERIOD
                if self._yaw_phase == 1:                             # spin on the spot in short pulses towards the side the person was last seen (left when unknown)
                    w = math.copysign(self.search_w, self._search_dir)
                row.update(mode="SEARCH")
            ref = self.t_seen if self.t_seen is not None else self._lost_ref
            if ref is not None and t - ref >= self.lost_end_s:
                self.end_reason = "target lost for %.1f s" % self.lost_end_s
        self.cmd = (v, w)
        row.update(v=round(v, 3), w=round(w, 3))
        if reacq:
            row["event"] = "REACQUIRE"
        self.rows.append(row)
        return v, w

    def _weights(self):
        """Seconds each row stands for: the gap to the next row, at most TIME_CAP_S (the last row counts 0.05 s). Longer gaps are unobserved time, not credit."""
        ts = [r["t"] for r in self.rows]
        return [min(b - a, TIME_CAP_S) for a, b in zip(ts, ts[1:])] + ([0.05] if ts else [])

    def summary(self, pursuit_band=0.2):
        rows, wts = self.rows, self._weights()
        target = self.ctl.pursuit.cfg.target_distance_m
        tracked = [(r, w) for r, w in zip(rows, wts) if r["yaw_err"] is not None]
        ranged = [(r, w) for r, w in tracked if r["dist_m"] is not None]
        pursue = [r for r, _ in ranged if r["mode"] != "HOLD"]
        near_f = [r for r in pursue if abs(r["dist_m"] - target) <= pursuit_band]
        centred_f = [r for r, _ in tracked if abs(r["yaw_err"]) / 2.0 <= CENTRE_TOL_WIDTH]
        observed_s = sum(wts)                                                   # time the processed frames stand for (gaps capped at TIME_CAP_S)
        span_s = (rows[-1]["t"] - rows[0]["t"] + LAST_FRAME_S) if rows else 0.0   # the real elapsed time of the run
        run_s = max(span_s, observed_s)
        tracked_s = sum(w for _, w in tracked)
        ranged_s = sum(w for _, w in ranged)
        in_band_s = sum(w for r, w in ranged if abs(r["dist_m"] - target) <= pursuit_band)
        centred_s = sum(w for r, w in tracked if abs(r["yaw_err"]) / 2.0 <= CENTRE_TOL_WIDTH)

        def frac(a, b):
            return round(a / b, 3) if b > 0 else None
        return {"frames": len(rows), "frames_with_distance": len(ranged), "pursue_frames": len(pursue),
                "run_span_s": round(run_s, 2), "observed_time_s": round(observed_s, 2), "unobserved_time_s": round(max(0.0, run_s - observed_s), 2),
                "tracked_time_s": round(tracked_s, 2), "coverage_tracked_fraction": frac(tracked_s, run_s),
                "time_fraction_distance_in_band_of_tracked": frac(in_band_s, ranged_s), "time_fraction_distance_in_band_of_run": frac(in_band_s, run_s),
                "time_fraction_centred_of_tracked": frac(centred_s, tracked_s), "time_fraction_centred_of_run": frac(centred_s, run_s),
                "diag_frame_fraction_distance_in_band": frac(len(near_f), len(pursue)), "diag_frame_fraction_centred": frac(len(centred_f), len(tracked)),
                "centre_unit": "|bbox centre - image centre| / full frame width <= %.2f (yaw_err in the log is relative to HALF the width: divided by 2 here)" % CENTRE_TOL_WIDTH,
                "frames_tower_avoid": sum(1 for r in rows if str(r["mode"]).startswith("TOWER_")),
                "frames_obstacle_blocked": sum(1 for r in rows if r["obstacle_blocked"]),
                "min_obstacle_m": min((r["obstacle_m"] for r in rows if r["obstacle_m"] is not None), default=None),
                "hold_events": self.hold_events, "reacquires": sum(1 for r in rows if r["event"] == "REACQUIRE"), "target_id": self.target_id,
                "acceptance": "NOT EVALUATED: first supervised trials; the 'of_run' fractions use the FULL elapsed span (no-target and unobserved time count against them), the 'of_tracked' fractions use observed tracked time only; diagnostics, not the plan's 80 % acceptance",
                "plan_thresholds": "distance 1.2 +/- 0.2 m and bbox centre within +/- 10 % of the frame width for 80 % of the time (plan 4.3 'Pursuit PD')"}


def make_pose(weights, cfg):
    """YOLOv8-pose -> callable(frame_bgr) -> [(box xyxy, keypoints (17, 2), confidences (17,))] (for the trunk-length range)."""
    from ultralytics import YOLO
    root = Path(__file__).resolve().parents[1]
    path = Path(weights) if weights else root / cfg["reid"].get("pose_weights", "data/models/yolov8n-pose.pt")
    if not path.exists():
        path = root / "yolov8n-pose.pt"
    if not path.exists():
        raise SystemExit("ABORT: no pose weights (%s): pass --pose-weights" % path)
    model, device = YOLO(str(path)), cfg["reid"].get("person_device", "0")

    def run(frame):
        r = model(frame, verbose=False, conf=0.3, device=device)[0]
        if r.keypoints is None or len(r.boxes) == 0:
            return []
        return [(tuple(float(v) for v in b), k, c) for b, k, c in zip(r.boxes.xyxy.cpu().numpy(), r.keypoints.xy.cpu().numpy(), r.keypoints.conf.cpu().numpy())]
    return run


def make_perception(device_cfg=None):
    """YOLO person detector + vendored ByteTrack; -> callable(frame_bgr) -> [(track_id, xyxy)]."""
    from sentry.config import load
    from sentry.perception.obstacle import YOLOPredictor
    from sentry.perception.tracker import VendoredByteTrackBackend
    cfg = load()
    rs, s = cfg["reid"], cfg["tracking"]
    root = Path(__file__).resolve().parents[1]
    detector = YOLOPredictor(root / rs["person_weights"], dict(cfg["obstacle"], class_ids=[0], confidence=s["track_low_thresh"], imgsz=rs["person_imgsz"], device=rs["person_device"]))
    backend = VendoredByteTrackBackend(s)

    def run(frame):
        h, w = frame.shape[:2]
        rows = [[max(0.0, d.xyxy[0]), max(0.0, d.xyxy[1]), min(float(w), d.xyxy[2]), min(float(h), d.xyxy[3]), d.confidence, 0] for d in detector(frame) if d.class_id == 0]
        out = backend.update(rows, frame.shape[:2])
        return [(int(r[4]), tuple(float(v) for v in r[:4])) for r in out]
    return run


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", required=True)
    ap.add_argument("--camera-pose", required=True, help="camera pose JSON of TODAY's mount (python -m tools.self_pose)")
    ap.add_argument("--camera", default="calib/camera.json")
    ap.add_argument("--motion-session", default=None, help="optional motion session JSON for the dead-reckoning model (the withdrawn 10-30 file is not usable)")
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--user", default="jetbot")
    ap.add_argument("--password", default=os.environ.get("JETBOT_PASSWORD"))
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--wait", type=float, default=60.0, help="seconds to arm the e-stop and hold R1 before the run is abandoned")
    ap.add_argument("--min-battery", type=float, default=MIN_BATTERY_V)
    ap.add_argument("--lock-range", type=float, default=3.5, help="lock the largest person within this ground distance (m)")
    ap.add_argument("--lost-end-s", type=float, default=5.0)
    ap.add_argument("--dry-run", action="store_true", help="robot connected and video processed, NO commands are sent")
    ap.add_argument("--replay", default=None, help="folder of images (no robot at all): commands are only logged")
    fr = ap.add_mutually_exclusive_group()
    fr.add_argument("--save-frames", dest="save_frames", action="store_true", help="save the video frames (people are in them): only allowed when --out is under the gitignored data/")
    fr.add_argument("--no-save-frames", dest="save_frames", action="store_false", help="do not save the video frames")
    ap.set_defaults(save_frames=None)                    # default: saved when --out is under data/ (rework/training data), never elsewhere
    ap.add_argument("--feet-row-offset-px", type=float, default=None, help="box bottom sits this many px below the floor contact (session calibration; default [pursuit] feet_row_offset_px, 0 = uncalibrated)")
    ap.add_argument("--range-source", choices=("foot", "trunk"), default="foot", help="foot: floor distance of the box bottom (default); trunk: range from the shoulder-to-hip length with a population prior, foot-row fallback when the keypoints are not confident (a lead, see sentry/perception/body_range.py)")
    ap.add_argument("--pose-weights", default=None, help="YOLOv8-pose weights for --range-source trunk (default [reid] pose_weights, else yolov8n-pose.pt in the repo root)")
    ap.add_argument("--floor", choices=("glossy", "matte", "unknown"), default="unknown", help="floor type for the obstacle detector; unknown -> every obstacle is unresolved (then low boxes only stop forward motion)")
    ap.add_argument("--search", action="store_true", help="target lost for 0.6 s: spin on the spot (pulses, towards the side it was last seen) until a person within the lock range is found; --lost-end-s then counts the whole search (set 30). It also spins from the start and after a tower avoid until a person is found")
    ap.add_argument("--evade", action="store_true", help="strike evasion override (sentry/nav/evasion.py): key e injects a STRIKE for the wheels-off T2 test (v, w and times from config.toml); the automatic strike detector is not wired yet, and the dead-reckoned pose does not include the 0.4 s pulse")
    ap.add_argument("--evade-only", action="store_true", help="implies --evade; the pursuit and hold commands are replaced by zero, so only the strike pulse (key e) moves the robot (floor/wheel strike measurements with people in view)")
    ap.add_argument("--no-obstacles", action="store_true", help="no obstacle detector at all (2026-11-18: unresolved on the glossy floor, it blocks forward motion for far chairs); keep the floor clear, R1 is the only stop")
    ap.add_argument("--unresolved-bottom", type=float, default=None, help="an obstacle without a floor distance blocks forward motion when its box reaches below this fraction of the image height (default 0.55 of the Explorer; with the camera pitched up the horizon is near 0.58, so far chairs block: 0.75 keeps only what is within about 1 m)")
    ap.add_argument("--tower-avoid", action="store_true", help="the ESP32 tower (50 mm ArUco ids 10-13 on its faces, [tower] in config.toml): inside trigger_m turn 90 deg away, 0.8 m sideways, turn back, straight on until clear, then re-lock the target (sentry/nav/tower_avoid.py; the manoeuvre is open loop and UNTESTED with a person)")
    ap.add_argument("--out", default="data/pursuit")
    ap.add_argument("--status", default="data/pursuit/live_status.json", help="live numbers for tools.trial_ui, rewritten every frame (empty string: off)")
    a = ap.parse_args()
    a.dry_run = a.dry_run or a.replay is not None
    try:
        a.save_frames = frames_allowed(a.out, a.save_frames)
    except ValueError as exc:
        ap.error(str(exc))

    import cv2
    from sentry.nav.controllers import HoldBehaviorConfig, InterceptionController, PursuitConfig
    from sentry.nav.hold_detector import HoldConfig
    from sentry.nav.wheel_model import WheelModel
    from sentry.config import load
    from sentry.perception.camera import CameraGeometry

    geom = CameraGeometry.from_files(a.camera, a.camera_pose)
    ground_point = geom.ground_point
    pcfg, hbcfg, hdcfg = PursuitConfig.from_toml(), HoldBehaviorConfig.from_toml(), HoldConfig.from_toml()
    ctl = InterceptionController(pcfg, hbcfg, hdcfg)
    effective_config = {"pursuit": dataclasses.asdict(pcfg), "hold_behavior": dataclasses.asdict(hbcfg), "hold_detector": dataclasses.asdict(hdcfg)}
    model = WheelModel.from_session(a.motion_session) if a.motion_session else WheelModel()
    pursuit = Pursuit(ctl, model, ground_point, geom.undistort_points, geom.size, a.lock_range, lost_end_s=a.lost_end_s, feet_row_offset_px=a.feet_row_offset_px if a.feet_row_offset_px is not None else float(load()["pursuit"].get("feet_row_offset_px", 0.0)),
                      integrate=not a.dry_run)
    pursuit.search_w = 0.5 if a.search else 0.0
    trunk_m = float(load()["pursuit"].get("trunk_length_m", 0.50))
    trunk_conf = float(load()["pursuit"].get("trunk_conf_min", 0.8))
    validate_session_params(a, a.feet_row_offset_px if a.feet_row_offset_px is not None else float(load()["pursuit"].get("feet_row_offset_px", 0.0)), trunk_m, trunk_conf, pcfg.target_distance_m)
    tower_ta = tower_obj = look = None
    tower_state = {"pending": False}
    if a.tower_avoid:
        from sentry.nav.tower_avoid import make_tower_avoid
        from tools.tower_marker_trial import look
        tower_ta = make_tower_avoid(model=model)
        tm = float(load()["tower"]["marker_m"]) / 2
        tower_obj = np.array([[-tm, tm, 0], [tm, tm, 0], [tm, -tm, 0], [-tm, -tm, 0]], np.float64)
        print("tower avoidance ON: %s" % (tower_ta.cfg,), flush=True)
    evasion, last_bearing = None, {"v": None}
    if a.evade or a.evade_only:
        from sentry.nav.evasion import EvasionOverride
        evasion = EvasionOverride.from_toml()
        print("strike evasion override ON (key e = inject a STRIKE): v=%s w=+-%s for %.2f s, cooldown %.1f s" % (evasion.v, evasion.w, evasion.duration_s, evasion.cooldown_s), flush=True)
    perceive = make_perception()
    from sentry.perception.obstacle import ObstacleDetector
    detect_obstacles = ObstacleDetector.from_config(camera_pose_path=a.camera_pose, camera_path=a.camera, floor_type=a.floor)
    pose_fn = None
    if a.range_source == "trunk":
        pose_fn = make_pose(a.pose_weights, load())
        pursuit.trunk_fn = lambda kxy, kconf: trunk_range(kxy, kconf, geom.undistort_points, geom.K, geom.pitch, trunk_m, trunk_conf)
    if a.no_obstacles:
        print("WARNING --no-obstacles: NO obstacle stop of any kind (pursuit override, forward lock, tower-avoid abort). R1 is the only stop: keep the floor clear.", flush=True)
    print("camera pose %s: pitch %.2f deg, lens %.3f m. Obstacle avoidance is UNTESTED on the robot (floor %s): keep the floor clear, hold R1, release at any problem." % (a.camera_pose, math.degrees(geom.pitch), geom.height_m, a.floor), flush=True)

    cmd, end, done = {"v": 0.0, "w": 0.0, "t": 0.0}, {"reason": None}, threading.Event()
    link = {"t": time.time()}
    saved, volts0, volts1 = [], None, None
    rx = ssh = None

    def process(frame, t):
        t0 = time.time()
        tracks = perceive(frame)
        obstacles = None if a.no_obstacles else obstacle_input(detect_obstacles(frame, t, mode="pursuit"), detect_obstacles.geometry.size, a.unresolved_bottom)
        last_bearing["v"] = obstacles[1] if obstacles is not None and obstacles[0] is not None else None
        if tower_ta is not None:
            tw = look(geom, tower_obj, frame)
            out = tower_ta.step(t, (tw[1], tw[2]) if tw else None, None if obstacles is None else obstacles[0])
            if out is not None:
                v, w = out[0], out[1]
                if time.time() - t0 > MAX_PROCESS_S:
                    v = w = 0.0
                    tower_ta.cmd = (0.0, 0.0)                                  # the manoeuvre must not count wire time of a command that was not sent
                pursuit.avoid_step(t, v, w, out[2])
                cmd.update(v=v, w=w, t=time.time())
                tower_state["pending"] = True
                return
            if tower_state["pending"]:                                         # the manoeuvre ended (done or aborted): pursue again from this frame
                tower_state["pending"] = False
                pursuit.resume_after_avoid(t)
        v, w = pursuit.update(t, tracks, pose_fn(frame) if pose_fn is not None else None, obstacles)
        if time.time() - t0 > MAX_PROCESS_S:                    # a slow frame is an old view of the world: never drive on it
            v, w = 0.0, 0.0
            pursuit.override_command(v, w)                      # the pose and the log say what was really sent
        cmd.update(v=v, w=w, t=time.time())
        if pursuit.end_reason and end["reason"] is None:
            end["reason"] = pursuit.end_reason
        write_status(a.status, pursuit, "RUN")

    t_wall = time.time()
    written = {"done": False}

    def write_outputs():
        """Called from the live loop's finally (also after an error or Ctrl+C), so the evidence of a stopped run is never lost."""
        if written["done"]:
            return
        written["done"] = True
        summary = dict(pursuit.summary(), label=a.label, dry_run=a.dry_run, replay=a.replay, end_reason=end["reason"], camera_pose_file=a.camera_pose, pitch_down_deg=round(math.degrees(geom.pitch), 2),
                       feet_row_offset_px=pursuit.feet_row_offset_px, range_source=a.range_source, trunk_length_m=trunk_m, trunk_conf_min=trunk_conf, trunk_frames=sum(1 for r in pursuit.rows if r.get("range_src") == "trunk"), config=effective_config, battery_v_start=volts0, battery_v_end=volts1, seconds=round(time.time() - t_wall, 1), date=time.strftime("%Y-%m-%d %H:%M"), obstacle_avoidance=not a.no_obstacles, floor=a.floor,
                       tower_avoid=None if tower_ta is None else dict(count=tower_ta.count, aborted=tower_ta.aborted, events=tower_ta.events, config=dataclasses.asdict(tower_ta.cfg)),
                       evasion=None if evasion is None else dict(count=evasion.count, rejected=evasion.rejected, v=evasion.v, w=evasion.w, duration_s=evasion.duration_s, cooldown_s=evasion.cooldown_s))
        run_dir = save_run(a.out, a.label, pursuit.rows, summary, saved)
        write_status(a.status, pursuit, "ENDED", ended=True)
        print("ENDED: %s | %s" % (end["reason"], json.dumps({k: summary[k] for k in ("frames", "run_span_s", "unobserved_time_s", "coverage_tracked_fraction", "time_fraction_distance_in_band_of_run", "time_fraction_centred_of_run", "hold_events")})), flush=True)
        print("saved", run_dir, flush=True)

    if a.replay is not None:
        files = sorted(p for p in Path(a.replay).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
        if not files:
            raise SystemExit("no images in %s" % a.replay)
        for i, p in enumerate(files):
            img = cv2.imread(str(p))
            if img is None or img.shape[1::-1] != tuple(geom.size):
                continue
            process(img, i / 10.0)
        end["reason"] = "replay finished"
    else:
        from sentry.config import load
        from sentry.net.discover import resolve
        from sentry.net.udp_tx import UDPSender
        from sentry.net.zmq_rx import ZMQReceiver
        from tools import jetbot_ssh
        from tools.calibrate_motion import _sh
        from tools.jetbot_status import ina219_bus_volts
        a.ip = resolve(a.ip)
        password = jetbot_ssh.password(a.password)
        ssh = jetbot_ssh.connect(a.ip, a.user, password)
        volts0 = ina219_bus_volts(jetbot_ssh.sudo(ssh, "i2cget -y 1 0x41 0x02 w", password))
        print("battery %.2f V" % volts0, flush=True)
        if volts0 < a.min_battery:
            raise SystemExit("ABORT: battery %.2f V < %.1f V: charge first" % (volts0, a.min_battery))
        control_port = load()["net"]["control_port"]
        rx = ZMQReceiver(ip=a.ip)
        rx.start()
        first = None
        for _ in range(40):
            first = rx.read(timeout=1.0)
            if first is not None:
                break
        if first is None:
            raise SystemExit("ABORT: no video frame from the robot")
        print("warming up the person detector (first frame is slow, done before R1 is needed)...", flush=True)
        for _ in range(3):
            perceive(first.frame_bgr)
            if not a.no_obstacles:
                detect_obstacles(first.frame_bgr, 0.0, mode="pursuit")
        print("start checks passed: battery, video", flush=True)
        r1 = {"held": True, "fail": 0}
        if not a.dry_run:
            print("ARM the e-stop (hold Start 1.5 s) and HOLD R1 within %.0f s. Release R1 at any problem." % a.wait, flush=True)
            t_end, since = time.time() + a.wait, None
            while True:
                held = _sh(ssh, "test -e %s && echo no || echo yes" % ESTOP_LATCH).strip() == "yes"
                now = time.time()
                since = (since or now) if held else None
                if since and now - since >= 0.5:
                    break
                if now > t_end:
                    raise SystemExit("ABORT: R1 was not held (and the e-stop armed) in time")
                time.sleep(0.2)
            print("R1 held: pursuing for up to %.0f s (q = stop)" % a.seconds, flush=True)

        def sender():
            s = UDPSender(a.ip, control_port, 30) if not a.dry_run else None
            try:
                while not done.is_set():
                    if s is not None:
                        now_s = time.time()
                        ov = evasion.step(now_s) if (evasion is not None and end["reason"] is None) else None   # the strike pulse outranks pursuit, hold and the obstacle override; the robot cap and the e-stop still apply
                        s.send(*(ov if ov is not None else ((0.0, 0.0) if a.evade_only else command_to_send(cmd, now_s))))
                    time.sleep(1 / 30.0)
            finally:
                if s is not None:
                    s.close(stop=True)

        def watcher():
            while not done.is_set() and not a.dry_run:
                try:
                    r1["held"] = _sh(ssh, "test -e %s && echo no || echo yes" % ESTOP_LATCH).strip() == "yes"
                    r1["fail"] = 0
                except Exception:
                    r1["fail"] += 1
                if not r1["held"] and end["reason"] is None:
                    end["reason"] = "R1 released (e-stop latch present)"
                if r1["fail"] >= 2 and end["reason"] is None:
                    end["reason"] = "lost the SSH link to the robot (cannot see R1)"
                time.sleep(0.2)

        threads = [threading.Thread(target=sender), threading.Thread(target=watcher)]
        for th in threads:
            th.daemon = True
            th.start()
        t_wall = time.time()
        try:
            while end["reason"] is None:
                f = rx.read(timeout=0.5)
                now = time.time()
                if f is None:
                    if now - link["t"] > LINK_STALE_S:
                        cmd.update(v=0.0, w=0.0, t=now)                  # no video: stop at once
                    if now - link["t"] > 3.0:
                        end["reason"] = "no robot frame for 3 s"
                    continue
                link["t"] = now
                process(f.frame_bgr, now - t_wall)
                if a.save_frames:
                    ok_, jpg = cv2.imencode(".jpg", f.frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok_:
                        saved.append((now - t_wall, jpg.tobytes()))
                if now - t_wall > a.seconds:
                    end["reason"] = "time limit"
                try:
                    import msvcrt
                    if msvcrt.kbhit():
                        key = msvcrt.getwch().lower()
                        if key == "q":
                            end["reason"] = "operator pressed q"
                        elif key == "e" and evasion is not None:
                            print("STRIKE injected: %s" % ("evading" if evasion.trigger(time.time(), last_bearing["v"]) else "ignored (pulse or cooldown)"), flush=True)
                except ImportError:
                    pass
        except BaseException as e:                                            # inference error, Ctrl+C, ...: keep the reason in the evidence
            if end["reason"] is None:
                end["reason"] = "error: %s: %s" % (type(e).__name__, e)
            raise
        finally:
            cmd.update(v=0.0, w=0.0, t=time.time())
            time.sleep(0.4)
            done.set()
            # Finish sender cleanup before returning/re-raising to the caller.
            # The sender's finally sends a stop and closes its socket.
            for th in threads:
                th.join(timeout=2.0)
            try:
                rx.close()
            except Exception:
                pass
            try:
                from tools import jetbot_ssh as _js
                volts1 = ina219_bus_volts(_js.sudo(ssh, "i2cget -y 1 0x41 0x02 w", password))
            except Exception:
                volts1 = None                                                 # end voltage unknown: written as null
            write_outputs()
        time.sleep(0.8)

    write_outputs()                                                           # replay (live runs wrote them in the finally above)


if __name__ == "__main__":
    main()
