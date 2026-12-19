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


COLS = ["t", "track_id", "dist_m", "forward_m", "left_m", "yaw_err", "feet_cut", "range_src", "foot_forward_m", "v_req", "w_req", "v", "w", "suppressed", "mode", "event", "obstacle_m", "obstacle_blocked", "tracks", "reid_cos", "probe_frac", "reid_abs", "reid_rel", "reid_rel_ema", "reid_gate", "lock_state",
        "pitch_reg_deg", "pitch_est_deg", "pitch_frame_deg", "pitch_disagree_deg", "pitch_run", "roll_est_deg", "pitch_used_deg", "pitch_conf", "dist_reg_m", "pose_x_m", "pose_y_m", "door_limit"]


def obstacle_input(obs, size, unresolved_bottom=None):
    """ObstacleResult -> (nearest distance m or None, its bearing rad (+ = left), blocked). blocked: an obstacle WITHOUT a distance is near by the
    Explorer's rule (box bottom below 55 % of the image height, or cut off by the border); stop_m = 0 keeps resolved obstacles for the controller."""
    near = min(obs.ground_points, key=lambda g: g.distance_m, default=None)
    blocked = Explorer(ExploreSettings(stop_m=0.0, **({} if unresolved_bottom is None else {"unresolved_bottom": unresolved_bottom})), size).blocking(obs)[0]
    return (None, 0.0, blocked) if near is None else (near.distance_m, math.atan2(near.left_m, near.forward_m), blocked)


def door_limit_clamp(progress_m, v, limit_m):
    """Forward speed allowed: 0 once the dead-reckoned forward progress reached `limit_m` (None = no limit). Reversing and turning stay allowed."""
    if limit_m is not None and v > 0.0 and progress_m >= limit_m:
        return 0.0
    return v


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


def frame_stamps(files):
    """Run times from --save-frames names ('12.345.jpg'), or None when any name is not such a number ('000001.jpg' is a frame index: replayed at --replay-fps in name order)."""
    try:
        return [float(p.stem) for p in files] if all("." in p.stem for p in files) else None
    except ValueError:
        return None


def save_run(out, label, rows, summary, saved, strikes=None):
    """Write log.csv, summary.json, (optionally) strikes.json and frames into a NEW run directory <out>/<label>_<n>; -> the directory."""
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
    if strikes is not None:
        (run_dir / "strikes.json").write_text(json.dumps(strikes, indent=1, allow_nan=False))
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
    if getattr(a, "replay_fps", None) is not None:
        need("--replay-fps", a.replay_fps, 1.0, 240.0)
    if getattr(a, "unresolved_bottom", None) is not None:
        need("--unresolved-bottom", a.unresolved_bottom, 0.0, 1.0)


def _unpack_pose_person(p):
    """Support both make_pose 3-tuples (xyxy, keypoints_xy, keypoints_conf) and YOLOPoseEstimator PosePerson objects."""
    if hasattr(p, "xyxy"):
        return p.xyxy, p.keypoints_xy, p.keypoints_conf
    return p[0], p[1], p[2]


def _clock_for(rec, clock_est):
    """The startup clock sync is only valid for capture epoch 0: after a Jetson reboot (epoch > 0) the offset is wrong, so no capture-to-command figure is published."""
    return clock_est if rec.get("epoch", 0) == 0 else None


def _stamp_wire_send(rec, t_sent_wall, t_sent_perf, clock_est=None):
    """Populate wire-transmission timestamps and derived frame/detector-to-command latencies (ms) on a strike record."""
    rec["t_cmd_sent_wall"] = round(float(t_sent_wall), 6)
    rec["t_cmd_sent_perf"] = round(float(t_sent_perf), 6)
    rec["sent_wire"] = True
    if rec.get("t_det_in_perf") is not None:
        rec["det_in_to_cmd_ms"] = round((t_sent_perf - rec["t_det_in_perf"]) * 1000.0, 3)
    if rec.get("t_perceive_in_perf") is not None:
        rec["perceive_to_cmd_ms"] = round((t_sent_perf - rec["t_perceive_in_perf"]) * 1000.0, 3)
    if rec.get("t_rx_perf") is not None:
        rec["rx_to_cmd_ms"] = round((t_sent_perf - rec["t_rx_perf"]) * 1000.0, 3)
    if clock_est is not None and rec.get("t_cap") is not None:
        t_cap_local = clock_est.to_local(rec["t_cap"])
        cap_ms = (t_sent_perf - t_cap_local) * 1000.0
        rec["capture_to_cmd_ms"] = round(cap_ms, 3)
        rec["capture_to_cmd_upper_ms"] = round(cap_ms + (clock_est.rtt_s / 2.0) * 1000.0, 3)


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

    def __init__(self, controller, model, ground_point, undistort_points, size, lock_range_m=3.5, lost_stop_s=OBS_STALE_S, lost_end_s=5.0, feet_row_offset_px=0.0, integrate=True, trunk_fn=None,
                 lunge_detector=None, state_machine=None, evasion=None, strike_lock=None, reid_gate=None, jump_gate=None, recipe=None):
        self.reid_gate = reid_gate                 # None = lock changes by geometry only (default); dict(similarity, margin, enrol_frames): see _appearance_ok
        self.jump_gate = jump_gate                 # None = off; dict(distance_m, max_dt_s, hold_s, range_m): see _jump_check
        self.recipe = recipe                       # None = off; dict(scorer=RelativeScorer|None, relative, rel_min, rel_margin, probe_frac): the 12-14 robot-view recipe, see sentry/perception/lock_recipe.py
        self._rs, self._gate_note = {}, None       # per-track scores of this frame, and why the gate said no/yes on this frame
        self._jump_prev, self._no_lock_until, self.target_box = None, -1e9, None
        self._ref_vecs, self._ref = [], None       # OSNet vectors of the first locked person while no other box touches it -> fixed reference
        if self._scorer() is not None and self._scorer().target is not None:
            self._ref = self._gallery_ref()
        self.trunk_fn = trunk_fn                  # callable(kxy, kconf) -> (forward_m, left_m) or None; None = foot-row range only
        self._trunk_hist = {}                      # track id -> recent (forward, left) from the trunk length
        self.integrate = integrate                 # False in dry-run and replay: no command reaches the robot, so the dead-reckoned pose must not move
        self.ctl, self.model, self.ground_point, self.undistort_points, self.size = controller, model, ground_point, undistort_points, size
        self.lock_range_m, self.lost_stop_s, self.lost_end_s = lock_range_m, lost_stop_s, lost_end_s
        self.feet_row_offset_px = feet_row_offset_px
        self.lunge_detector = lunge_detector
        self.sm = state_machine
        self.evasion = evasion
        self._strike_lock = strike_lock if strike_lock is not None else threading.RLock()
        self._sm_evade_w = self.sm.cfg.evade_w if self.sm is not None else 0.8
        self.target_id = None
        self.pose = [0.0, 0.0, 0.0]               # dead reckoning from the commands: the hold detector needs the robot's own motion
        self.cmd, self.t_prev, self.t_seen = (0.0, 0.0), None, None
        self.end_reason = None
        self.rows = []
        self.hold_events = []
        self.strike_events = []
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
        if self.lunge_detector is not None:
            self.lunge_detector.reset()
        self.cmd = (v, w)
        self.rows.append(dict(t=round(t, 3), track_id=None, dist_m=None, forward_m=None, left_m=None, yaw_err=None, feet_cut=None, range_src=None, foot_forward_m=None, v_req=round(v, 3), w_req=round(w, 3),
                              v=round(v, 3), w=round(w, 3), suppressed=0, mode="TOWER_" + phase, event=None, obstacle_m=None, obstacle_blocked=0, tracks=""))

    def resume_after_avoid(self, t):
        """The manoeuvre is over (seconds of blind driving): forget the target and the controller state, so the largest person within the lock range is locked again (the tracker may have given the person a new id)."""
        self.target_id, self.t_seen, self.last_seen = None, None, None
        self._lost_ref = t                         # no person seen since the handover: --lost-end-s counts from here
        self._dist_hist, self._trunk_hist, self._yaw_phase, self._jump_prev = [], {}, 0, None
        self._parked = False
        self.ctl.reset()
        if self.lunge_detector is not None:
            self.lunge_detector.reset()
        if self.rows:
            self.rows[-1]["event"] = "TOWER_RESUME"

    def _appearance_ok(self, tid, appearance):
        """Re-ID gate on a lock CHANGE (first lock after enrolment, re-acquire, search re-lock): the candidate's OSNet cosine to the reference must reach
        `similarity` and beat every other visible person by `margin`. Gate off or no reference yet: allowed (the geometric rules alone, as before)."""
        if self.reid_gate is None or self._ref is None:
            return True
        v = appearance.get(tid)
        if v is None:
            self._gate_note = "no_probe"                          # no vector: box too small, or (probe_top) the head is cut off
            return False
        if self._scorer() is not None:
            return self._recipe_ok(tid)
        s = float(self._ref @ v)
        return s >= self.reid_gate["similarity"] and all(s - float(self._ref @ u) >= self.reid_gate["margin"] for k, u in appearance.items() if k != tid)

    def _scorer(self):
        return None if self.recipe is None else self.recipe.get("scorer")

    def _gallery_ref(self):
        m = self._scorer().g[self._scorer().target].mean(axis=0)
        return m / np.linalg.norm(m)

    def _recipe_ok(self, tid):
        """Recipe gate (2026-12-14): cosine to the target gallery >= similarity AND the pooled relative score (target gallery minus the best other enrolled gallery) >= rel_min and
        beats every other visible box by rel_margin. No other gallery (or --relative-score off): the absolute scores take its place with the margin of the plain gate."""
        sc, me, rg = self._rs, self._rs.get(tid), self.reid_gate
        if me is None:
            self._gate_note = "no_probe"
            return False
        if me["abs"] < rg["similarity"]:
            self._gate_note = "abs_low"
            return False
        use_rel = self.recipe["relative"] and me["rel_ema"] is not None
        key, floor, margin = ("rel_ema", self.recipe["rel_min"], self.recipe["rel_margin"]) if use_rel else ("abs", -1.0, rg["margin"])
        if me[key] < floor:
            self._gate_note = "rel_low"
            return False
        if any(me[key] - o[key] < margin for k, o in sc.items() if k != tid and o[key] is not None):
            self._gate_note = "margin"
            return False
        self._gate_note = "ok_rel" if use_rel else "ok_abs"
        return True

    def _jump_check(self, t, valid):
        """Motion-consistency gate (2026-12-12, d3_1211 39.2 s): the HELD id's floor position moved more than `distance_m` since the previous frame (no walking person or
        robot does that in `max_dt_s`), so the tracker moved the id onto another person's legs. Drop the target and lock nobody for `hold_s` (the id is not re-trusted).
        Needs a floor point in both frames (with the feet cut off, YAW_ONLY, nothing can be checked) and a SECOND person in view (an id transfer needs one; a lone person's box-bottom jitter reads
        as 1 m jumps at 1.5 m range with this low, upward-looking camera: 3 false drops in d3_1211 without this condition). -> True when it fired."""
        prev, cur = self._jump_prev, valid.get(self.target_id)
        gp = cur[1] if cur is not None else None
        self._jump_prev = None if gp is None else (self.target_id, gp.forward_m, gp.left_m, t)
        if self.jump_gate is None or prev is None or gp is None or prev[0] != self.target_id or t - prev[3] > self.jump_gate["max_dt_s"] or len(valid) < 2:
            return False
        if math.hypot(gp.forward_m - prev[1], gp.left_m - prev[2]) <= self.jump_gate["distance_m"] or min(gp.distance_m, math.hypot(prev[1], prev[2])) > self.jump_gate["range_m"]:
            return False                              # beyond range_m the foot-row range itself jitters by more than distance_m (0.09 m per px at 1.6 m): D4 9.9 s, a far person, 1 false drop
        self.target_id, self._no_lock_until, self._jump_prev = None, t + self.jump_gate["hold_s"], None
        return True

    def _enrol(self, valid, appearance):
        """Reference = mean of the first `enrol_frames` vectors of the locked person taken while no other box overlaps it (no merge, no occluder). Fixed after that."""
        tid = self.target_id
        if self.reid_gate is None or self._ref is not None or tid not in appearance or any(iou(valid[tid][0], b[0]) > 0.0 for k, b in valid.items() if k != tid):
            return
        self._ref_vecs.append(appearance[tid])
        if len(self._ref_vecs) >= self.reid_gate["enrol_frames"]:
            m = np.mean(self._ref_vecs, axis=0)
            self._ref = m / np.linalg.norm(m)
            if self._scorer() is not None and self._scorer().target is None:
                print("recipe: enrolled target = %s (best match of %d probes)" % (self._scorer().pick_target(self._ref_vecs), len(self._ref_vecs)), flush=True)
                self._ref = self._gallery_ref()

    def override_command(self, v, w):
        """The caller did not send the command computed by update() (a slow frame): the pose and the log must describe what was really sent."""
        self.cmd = (v, w)
        if self.rows:
            self.rows[-1].update(v=round(v, 3), w=round(w, 3), suppressed=1)

    def update(self, t, tracks, people=None, obstacles=None, *, t_cap=None, epoch=0, seq=None, frame_meta=None, ev_clock=None, on_strike_accepted=None, fresh=None, appearance=None):
        """tracks: [(track_id, (x1, y1, x2, y2))] of this frame in raw pixels; people: [(box, keypoints_xy, keypoints_conf)] from the pose model;
        obstacles: obstacle_input(...) of this frame, or None (no obstacle detector); appearance: {track_id: unit OSNet vector} for the re-ID gate, or None. -> (v, w)."""
        appearance = appearance or {}
        self._gate_note = None
        self._rs = {tid: self._scorer().score(tid, v) for tid, v in appearance.items()} if self._scorer() is not None and self._scorer().target is not None else {}
        self._advance(t)
        ev_now = float(ev_clock) if ev_clock is not None else time.perf_counter()
        sm_t = max(self.sm.t, float(t)) if self.sm is not None else float(t)
        if self.sm is not None:
            self.sm.tick(sm_t)
            if self.evasion is not None and not self.evasion.active(ev_now) and self.sm.state.value == "EVADE":
                self.sm.handle_event("EVADE_COMPLETE", t=sm_t)
        ob_m, ob_bearing, ob_blocked = obstacles if obstacles is not None else (None, 0.0, False)
        row = dict(t=round(t, 3), track_id=None, dist_m=None, forward_m=None, left_m=None, yaw_err=None, feet_cut=None, range_src=None, foot_forward_m=None, v_req=0.0, w_req=0.0, v=0.0, w=0.0, suppressed=0, mode="NO_TARGET", event=None,
                   obstacle_m=None if ob_m is None else round(ob_m, 3), obstacle_blocked=int(ob_blocked),
                   tracks=";".join("%d:%d,%d,%d,%d" % ((tid,) + tuple(int(q) for q in xyxy)) for tid, xyxy in tracks))
        valid, reacq = {}, False
        for tid, xyxy in tracks:
            gp, cut, ye = foot_point(self.ground_point, self.undistort_points, xyxy, self.size, self.feet_row_offset_px)
            valid[tid] = (xyxy, gp, cut, ye)
        src = {}
        pose_items = [_unpack_pose_person(p) for p in (people or [])]
        if self.trunk_fn is not None:
            for tid, (xyxy, gp, cut, ye) in list(valid.items()):
                best = max(((iou(xyxy, pb), (kx, kc)) for pb, kx, kc in pose_items), key=lambda m: m[0], default=None)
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
        rejected = jumped = self._jump_check(t, valid)
        locking = t >= self._no_lock_until
        if self.target_id is None and locking:
            cands = [(max(0.0, (b[0][2] - b[0][0]) * (b[0][3] - b[0][1])), tid) for tid, b in valid.items() if b[1] is not None and b[1].distance_m <= self.lock_range_m]
            ok = [c for c in cands if self._appearance_ok(c[1], appearance)]
            rejected = len(ok) < len(cands)
            if ok:
                self.target_id = max(ok)[1]
        if locking and self.target_id is not None and self.target_id not in valid and self.t_seen is not None and self.last_seen is not None and t - self.t_seen <= REACQ_MAX_LOST_S:
            # the tracker may have given the same person a new id after a blur: re-lock only on ONE person near the last position
            near = [tid for tid, b in valid.items() if abs(b[3] - self.last_seen[0]) <= REACQ_YAW_GATE
                    and (b[1] is None or self.last_seen[1] is None or abs(b[1].distance_m - self.last_seen[1]) <= REACQ_DIST_GATE_M)]
            if len(valid) == 1 and len(near) == 1:
                if self._appearance_ok(near[0], appearance):
                    self.target_id = near[0]
                    reacq = True
                else:
                    rejected = True                                   # 2026-12-11 (d3_1211 66.7 s): the one box left was the distractor walking in front of the target
        if self.target_id in valid:
            self._enrol(valid, appearance)
        self.target_box = valid[self.target_id][0] if self.target_id in valid else None

        strike_triggered = False
        if self.lunge_detector is not None and (fresh is None or fresh()):
            kxy = kconf = None
            if self.target_id is not None and self.target_id in valid:
                target_bbox = valid[self.target_id][0]
                tid_key = self.target_id
                if pose_items:
                    best_p = max(((iou(target_bbox, pb), (pb, kx, kc)) for pb, kx, kc in pose_items), key=lambda m: m[0], default=None)
                    if best_p is not None and best_p[0] >= TRUNK_IOU:
                        # the raw pose box goes to the lunge detector: the ByteTrack Kalman box smooths away the width growth of a lunge (12-10: 0 fires with it, 25 with the pose box on the same frames; reports/DoanQuocKien/week-10/strike_rule_1211.md)
                        target_bbox, kxy, kconf = best_p[1]
            else:
                target_bbox = None
                tid_key = self.target_id if self.target_id is not None else 0
            cue_t = float(t_cap) if t_cap is not None else float(t)
            t_det_in_wall = time.time()
            t_det_in_perf = time.perf_counter()
            lunge_res = self.lunge_detector.update(
                cue_t, target_bbox, track_id=tid_key, epoch=int(epoch),
                frame_size=self.size, keypoints_xy=kxy, keypoints_conf=kconf,
            )
            t_det_out_wall = time.time()
            t_det_out_perf = time.perf_counter()
            if lunge_res.strike:
                obs_bearing_opt = ob_bearing if ob_m is not None else None
                side = ("left" if obs_bearing_opt > 0.0 else ("right" if obs_bearing_opt < 0.0 else None)) if obs_bearing_opt is not None else None
                strike_data = {"obstacle_side": side} if side is not None else None
                sm_res = None
                meta = frame_meta or {}
                with self._strike_lock:
                    if self.evasion is not None:
                        ev_now = float(ev_clock) if ev_clock is not None else time.perf_counter()
                        accepted = self.evasion.trigger(ev_now, obs_bearing_opt)
                        if self.sm is not None:
                            if accepted:
                                if self.sm.state.value == "EVADE":
                                    self.sm.handle_event("EVADE_COMPLETE", t=sm_t)
                                if self.sm.in_evade_cooldown(sm_t):
                                    self.sm.last_evade_end_t = sm_t - self.sm.cfg.evade_cooldown_s
                                if self.sm.state.value == "SEARCH":
                                    self.sm.handle_event("TARGET_FOUND", {"target_id": self.target_id}, t=sm_t)
                                sm_res = self.sm.handle_event("STRIKE", strike_data, t=sm_t)
                                if not sm_res.ignored and abs(sm_res.command.w) > 1e-3:
                                    self._sm_evade_w = sm_res.command.w
                            elif self.sm.state.value == "EVADE" or self.sm.in_evade_cooldown(sm_t):
                                sm_res = self.sm.handle_event("STRIKE", strike_data, t=sm_t)
                    elif self.sm is not None:
                        if self.sm.state.value == "SEARCH":
                            self.sm.handle_event("TARGET_FOUND", {"target_id": self.target_id}, t=sm_t)
                        sm_res = self.sm.handle_event("STRIKE", strike_data, t=sm_t)
                        accepted = bool(not sm_res.ignored and sm_res.state.value == "EVADE")
                        if accepted and abs(sm_res.command.w) > 1e-3:
                            self._sm_evade_w = sm_res.command.w
                    else:
                        accepted = False
                    t_cmd_ready_wall = time.time()
                    t_cmd_ready_perf = time.perf_counter()
                    if accepted:
                        self.ctl.reset()
                        strike_triggered = True
                    if self.evasion is not None:
                        cmd_ev = self.evasion.step(ev_now) if accepted else None
                    elif accepted and sm_res is not None:
                        cmd_ev = (sm_res.command.v, sm_res.command.w)
                    else:
                        cmd_ev = None
                    rec = {
                        "source": "detector",
                        "accepted": bool(accepted),
                        "epoch": int(epoch),
                        "seq": seq,
                        "track_id": tid_key,
                        "t_run_s": round(float(t), 4),
                        "t_cap": None if t_cap is None else round(float(t_cap), 6),
                        "t_rx_perf": None if meta.get("t_rx_perf") is None else round(float(meta["t_rx_perf"]), 6),
                        "t_decode_perf": None if meta.get("t_decode_perf") is None else round(float(meta["t_decode_perf"]), 6),
                        "t_perceive_in_wall": None if meta.get("t_perceive_in_wall") is None else round(float(meta["t_perceive_in_wall"]), 6),
                        "t_perceive_in_perf": None if meta.get("t_perceive_in_perf") is None else round(float(meta["t_perceive_in_perf"]), 6),
                        "t_det_in_wall": round(t_det_in_wall, 6),
                        "t_det_in_perf": round(t_det_in_perf, 6),
                        "t_det_out_wall": round(t_det_out_wall, 6),
                        "t_det_out_perf": round(t_det_out_perf, 6),
                        "t_cmd_ready_wall": round(t_cmd_ready_wall, 6),
                        "t_cmd_ready_perf": round(t_cmd_ready_perf, 6),
                        "t_cmd_sent_wall": None,
                        "t_cmd_sent_perf": None,
                        "sent_wire": False,
                        "det_in_to_ready_ms": round((t_cmd_ready_perf - t_det_in_perf) * 1000.0, 3),
                        "det_in_to_cmd_ms": None,
                        "perceive_to_cmd_ms": None,
                        "rx_to_cmd_ms": None,
                        "capture_to_cmd_ms": None,
                        "capture_to_cmd_upper_ms": None,
                        "area_growth": round(float(lunge_res.area_growth), 4),
                        "interval_s": None if lunge_res.interval_s is None else round(float(lunge_res.interval_s), 4),
                        "ankle_rise_fraction": round(float(lunge_res.ankle_rise_fraction), 4),
                        "reason": lunge_res.reason,
                        "obstacle_side": side,
                        "cmd_v": None if cmd_ev is None else round(float(cmd_ev[0]), 3),
                        "cmd_w": None if cmd_ev is None else round(float(cmd_ev[1]), 3),
                        "play": sm_res.command.play if (accepted and sm_res is not None and sm_res.command) else None,
                    }
                    self.strike_events.append(rec)
                    if accepted and on_strike_accepted is not None:
                        on_strike_accepted(rec, sm_res)
        elif self.lunge_detector is not None:
            self.lunge_detector.reset()       # a stale frame is an old view: no automatic strike from it, and no cue history carried over

        ev_cmd = None
        if self.evasion is not None:
            ev_cmd = self.evasion.step(ev_now)
        elif self.sm is not None and self.sm.state.value == "EVADE":
            ev_cmd = (self.sm.cfg.evade_v, self._sm_evade_w)

        if ev_cmd is not None:
            if self.target_id is not None and self.target_id in valid:
                self.t_seen = t
                xyxy, gp, cut, ye = valid[self.target_id]
                row.update(track_id=self.target_id, yaw_err=round(ye, 4), feet_cut=int(cut))
                tr = src.get(self.target_id)
                if self.trunk_fn is not None:
                    row.update(range_src=("trunk" if isinstance(tr, tuple) else "foot"), foot_forward_m=(round(tr[1], 3) if isinstance(tr, tuple) and tr[1] is not None else None))
                if gp is not None:
                    row.update(dist_m=round(gp.distance_m, 3), forward_m=round(gp.forward_m, 3), left_m=round(gp.left_m, 3))
                self.last_seen = (ye, gp.distance_m if gp is not None else None)
                if abs(ye) > 0.05:
                    self._search_dir = 1.0 if ye > 0 else -1.0
            v, w = ev_cmd
            self._yaw_phase = 0
            row.update(v_req=round(v, 3), w_req=round(w, 3), v=round(v, 3), w=round(w, 3), mode="EVADE")
            if reacq:
                row["event"] = "REACQUIRE"
            if strike_triggered:
                row["event"] = "STRIKE"
            self.cmd = (v, w)
            self.rows.append(row)
            return v, w

        if self.target_id is not None and self.target_id in valid:
            self.t_seen = t
            if self.sm is not None and self.sm.state.value == "SEARCH":
                self.sm.handle_event("TARGET_FOUND", {"target_id": self.target_id}, t=sm_t)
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
                if self.sm is not None:
                    if out.event == "TARGET_STATIONARY" and self.sm.state.value == "PURSUE":
                        self.sm.handle_event("TARGET_STATIONARY", t=sm_t)
                    elif (out.event in ("TARGET_MOVING", "TARGET_LOST") or out.mode == "PURSUE") and self.sm.state.value == "HOLD":
                        self.sm.handle_event(out.event if out.event in ("TARGET_MOVING", "TARGET_LOST") else "TARGET_MOVING", t=sm_t)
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
        if self._ref is not None and self.target_id in appearance:
            row["reid_cos"] = round(float(self._ref @ appearance[self.target_id]), 3)
        if self.recipe is not None:
            me = self._rs.get(self.target_id) or {}
            row.update(probe_frac=self.recipe["probe_frac"], reid_gate=self._gate_note or "", lock_state=("LOCKED" if self.target_id in valid else "LOST") if self.target_id is not None else "NONE",
                       **{"reid_" + k: (None if me.get(k) is None else round(me[k], 3)) for k in ("abs", "rel", "rel_ema")})
        if reacq:
            row["event"] = "REACQUIRE"
        elif jumped:
            row["event"] = "JUMP_REJECT"
        elif rejected and self.target_id not in valid:
            row["event"] = "REID_REJECT"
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
        pursue = [r for r, _ in ranged if r["mode"] not in ("HOLD", "EVADE")]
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
                "frames_evade": sum(1 for r in rows if r["mode"] == "EVADE"),
                "strike_events": len(self.strike_events),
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


def make_embedder(rs, probe_top=0.0, head_margin_px=4.0):
    """OSNet ([reid] model) -> callable(frame_bgr, tracks) -> {track_id: unit vector} for the re-ID gate (boxes too small to crop are left out).
    probe_top > 0: embed only the top fraction of each box (head and chest, like the door gallery crop), and leave out boxes whose head is cut off at the image top."""
    from sentry.perception.lock_recipe import top_crop
    from sentry.perception.reid import OSNetEncoder, crop_person
    enc = OSNetEncoder.from_config()

    def run(frame, tracks):
        ids, crops = [], []
        for tid, xyxy in tracks:
            if probe_top > 0:
                xyxy = top_crop(xyxy, probe_top, frame.shape[0], head_margin_px)
                if xyxy is None:
                    continue
            c = crop_person(frame, xyxy, rs["min_crop_height"] if not probe_top else min(16, rs["min_crop_height"]), rs["min_crop_width"])
            if c is not None:
                ids.append(tid)
                crops.append(c)
        return dict(zip(ids, enc.encode(crops))) if crops else {}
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
        rows = []
        for d in detector(frame):
            if d.class_id != 0 or not math.isfinite(d.confidence):
                continue
            x1, y1 = max(0.0, float(d.xyxy[0])), max(0.0, float(d.xyxy[1]))
            x2, y2 = min(float(w), float(d.xyxy[2])), min(float(h), float(d.xyxy[3]))
            if math.isfinite(x1) and math.isfinite(y1) and math.isfinite(x2) and math.isfinite(y2) and x2 > x1 and y2 > y1:
                rows.append([x1, y1, x2, y2, float(d.confidence), 0])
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
    ap.add_argument("--preview-jpg", default=None, help="write the latest Sentry frame (small JPEG, about 3 per second) here for tools.loop_console (12-19)")
    ap.add_argument("--door-limit-m", type=float, default=None, help="never drive forward past this many metres of dead-reckoned progress along the heading at the start: keeps the Sentry in the room, "
                    "away from the door (v is cut to 0, turning still works; 12-19)")
    ap.add_argument("--go-file", default=None, help="load everything, then WAIT until this file exists before the arm / R1 wait starts (tools.loop_console writes it when the Tower rejects the intruder, 12-19)")
    ap.add_argument("--stop-file", default=None, help="end the run cleanly (same stop as key q) as soon as this file exists; written by tools.loop_console when the Tower sees the target leave the door (12-19)")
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
    ap.add_argument("--evade", action="store_true", help="strike evasion override (sentry/perception/pose.py + sentry/nav/evasion.py): LungeDetector feeds STRIKE into StateMachine and EvasionOverride (key e also injects a manual STRIKE)")
    ap.add_argument("--evade-only", action="store_true", help="implies --evade with manual-only trigger (no automatic LungeDetector); the pursuit and hold commands are replaced by zero, so only the strike pulse (key e) moves the robot (floor/wheel strike measurements with people in view)")
    ap.add_argument("--no-auto-strike", action="store_true", help="with --evade: disable automatic LungeDetector so only key e injects STRIKE (wheels-off manual T2 check)")
    ap.add_argument("--evade-pose", action="store_true", help="with --evade: also run YOLOv8-pose on each frame so LungeDetector receives ankle/hip keypoints even when [strike] ankle_rise_fraction == 0")
    ap.add_argument("--no-audio", action="store_true", help="do not play local laptop WAV prompts (e.g. alarm.wav on STRIKE)")
    ap.add_argument("--replay-fps", type=float, default=10.0, help="assumed frame rate when --replay points to a plain image folder without jetbot_meta.jsonl (default: 10)")
    ap.add_argument("--no-obstacles", action="store_true", help="no obstacle detector at all (2026-11-18: unresolved on the glossy floor, it blocks forward motion for far chairs); keep the floor clear, R1 is the only stop")
    ap.add_argument("--unresolved-bottom", type=float, default=None, help="an obstacle without a floor distance blocks forward motion when its box reaches below this fraction of the image height (default 0.55 of the Explorer; with the camera pitched up the horizon is near 0.58, so far chairs block: 0.75 keeps only what is within about 1 m)")
    ap.add_argument("--tower-avoid", action="store_true", help="the ESP32 tower (50 mm ArUco ids 10-13 on its faces, [tower] in config.toml): inside trigger_m turn 90 deg away, 0.8 m sideways, turn back, straight on until clear, then re-lock the target (sentry/nav/tower_avoid.py; the manoeuvre is open loop and UNTESTED with a person)")
    ap.add_argument("--reid-gate", action="store_true", default=None, help="OSNet re-ID gate on every lock change (default [pursuit] reid_gate; one more OSNet pass per person per frame)")
    ap.add_argument("--reid-similarity", type=float, default=None, help="gate cosine (default [pursuit] reid_gate_similarity)")
    ap.add_argument("--probe-top", type=float, default=0.0, metavar="FRAC", help="robot-view lock recipe (2026-12-14, week-11/ident_r): embed only the top FRAC of each person box (head and chest, as the door gallery crop; recipe 0.45) at every lock decision, and only when the head is in the image. 0 = off. Implies --reid-gate")
    ap.add_argument("--relative-score", action="store_true", help="recipe: gate on (target gallery score - best score of the OTHER enrolled galleries), pooled per track with an EMA; needs --enrolled-dir with at least two people, else the absolute gate is used")
    ap.add_argument("--enrolled-dir", default=None, metavar="PATH", help="recipe: folder of <person>.npz galleries (key 'embeddings', unit OSNet vectors of head-and-chest door crops) of ALL enrolled people incl. the target. Implies --reid-gate; the target is --enrolled-target or, when omitted, the gallery that best matches the first locked person")
    ap.add_argument("--enrolled-target", default=None, metavar="NAME", help="recipe: name (file stem) of the target's gallery in --enrolled-dir; omitted = picked from the enrolment frames")
    ap.add_argument("--jump-gate", action="store_true", default=None, help="motion-consistency gate: drop the target when its floor position jumps more than [pursuit] jump_gate_distance_m between frames (tracker id transfer; default [pursuit] jump_gate, off)")
    ap.add_argument("--auto-pitch", choices=("log", "apply"), default=None, help="person-based camera pitch (sentry/perception/person_tilt.py): log = estimate columns in log.csv only (pitch_*, roll_est_deg, dist_reg_m), apply = also move the live pitch when confident (needs the pose model; default off)")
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
    trunk_m = float(load()["pursuit"].get("trunk_length_m", 0.50))
    trunk_conf = float(load()["pursuit"].get("trunk_conf_min", 0.8))
    feet_off = a.feet_row_offset_px if a.feet_row_offset_px is not None else float(load()["pursuit"].get("feet_row_offset_px", 0.0))
    validate_session_params(a, feet_off, trunk_m, trunk_conf, pcfg.target_distance_m)
    evasion, sm, lunge_detector, audio_player, last_bearing = None, None, None, None, {"v": None}
    if a.evade or a.evade_only:
        from sentry.app.audio import AudioPromptPlayer, LocalSpeaker
        from sentry.app.state_machine import State, StateMachine
        from sentry.nav.evasion import EvasionOverride
        from sentry.perception.pose import LungeDetector
        evasion = EvasionOverride.from_toml()
        sm = StateMachine(initial_state=State.PURSUE, t0=0.0)
        sm.active_target = "pursuit_target"
        if not a.no_auto_strike and not a.evade_only:
            lunge_detector = LungeDetector()
            effective_config["lunge_detector"] = dataclasses.asdict(lunge_detector.settings)
        if not a.no_audio:
            audio_player = AudioPromptPlayer(sender=None if a.dry_run else LocalSpeaker())
        print("strike evasion override ON (auto_strike=%s, evade_only=%s, key e = inject a STRIKE): v=%s w=+-%s for %.2f s, cooldown %.1f s"
              % (lunge_detector is not None, bool(a.evade_only), evasion.v, evasion.w, evasion.duration_s, evasion.cooldown_s), flush=True)
    strike_lock = threading.RLock()
    pc = load()["pursuit"]
    reid_gate = embed = None
    recipe = None
    if a.probe_top < 0 or a.probe_top > 1 or (a.relative_score and not a.enrolled_dir) or (a.enrolled_target and not a.enrolled_dir):
        ap.error("--probe-top is a fraction in [0, 1]; --relative-score and --enrolled-target need --enrolled-dir")
    if a.probe_top > 0 or a.enrolled_dir:
        a.reid_gate = True                                                     # the recipe is a variant of the re-ID gate
    if a.reid_gate or (a.reid_gate is None and pc.get("reid_gate", False)):
        reid_gate = dict(similarity=a.reid_similarity if a.reid_similarity is not None else float(pc["reid_gate_similarity"]),
                         margin=float(pc["reid_gate_margin"]), enrol_frames=int(pc["reid_gate_enrol_frames"]))
        embed = make_embedder(load()["reid"], a.probe_top, float(pc.get("probe_head_margin_px", 4.0)))
        effective_config["reid_gate"] = reid_gate
        print("re-ID gate ON: %s" % reid_gate, flush=True)
        if a.probe_top > 0 or a.enrolled_dir:
            from sentry.perception.lock_recipe import RelativeScorer, load_galleries
            scorer = None
            if a.enrolled_dir:
                gal = load_galleries(a.enrolled_dir)
                scorer = RelativeScorer(gal, a.enrolled_target, float(pc["relative_ema_alpha"]))
                print("recipe galleries %s (%s)%s" % (sorted(gal), ", ".join("%d vecs" % len(g) for g in gal.values()), "" if len(gal) > 1 or not a.relative_score else "; ONE gallery: --relative-score falls back to the absolute gate"), flush=True)
            recipe = dict(scorer=scorer, relative=bool(a.relative_score), rel_min=float(pc["relative_min"]), rel_margin=float(pc["relative_margin"]), probe_frac=a.probe_top)
            effective_config["lock_recipe"] = dict(probe_top=a.probe_top, relative=recipe["relative"], enrolled_dir=a.enrolled_dir, enrolled_target=a.enrolled_target, rel_min=recipe["rel_min"], rel_margin=recipe["rel_margin"],
                                                   ema_alpha=None if scorer is None else scorer.alpha, head_margin_px=float(pc.get("probe_head_margin_px", 4.0)))
            print("lock recipe ON: %s" % effective_config["lock_recipe"], flush=True)
    jump_gate = None
    if a.jump_gate or (a.jump_gate is None and pc.get("jump_gate", False)):
        jump_gate = dict(distance_m=float(pc["jump_gate_distance_m"]), max_dt_s=float(pc["jump_gate_max_dt_s"]), hold_s=float(pc["jump_gate_hold_s"]), range_m=float(pc["jump_gate_range_m"]))
        effective_config["jump_gate"] = jump_gate
        print("jump gate ON: %s" % jump_gate, flush=True)
    pursuit = Pursuit(ctl, model, ground_point, geom.undistort_points, geom.size, a.lock_range, lost_end_s=a.lost_end_s, feet_row_offset_px=feet_off,
                      integrate=not a.dry_run and not a.evade_only, lunge_detector=lunge_detector, state_machine=sm, evasion=evasion, strike_lock=strike_lock, reid_gate=reid_gate, jump_gate=jump_gate, recipe=recipe)
    pursuit.search_w = 0.5 if a.search else 0.0
    tower_ta = tower_obj = look = None
    tower_state = {"pending": False}
    if a.tower_avoid:
        from sentry.nav.tower_avoid import make_tower_avoid
        from tools.tower_marker_trial import look
        tower_ta = make_tower_avoid(model=model)
        tm = float(load()["tower"]["marker_m"]) / 2
        tower_obj = np.array([[-tm, tm, 0], [tm, tm, 0], [tm, -tm, 0], [-tm, -tm, 0]], np.float64)
        print("tower avoidance ON: %s" % (tower_ta.cfg,), flush=True)
    perceive = make_perception()
    from sentry.perception.obstacle import ObstacleDetector
    detect_obstacles = ObstacleDetector.from_config(camera_pose_path=a.camera_pose, camera_path=a.camera, floor_type=a.floor)
    pose_fn = None
    need_pose = (
        a.range_source == "trunk"
        or a.auto_pitch is not None
        or (lunge_detector is not None and (a.evade_pose or lunge_detector.settings.ankle_rise_fraction > 0.0))
    )
    if need_pose:
        pose_fn = make_pose(a.pose_weights, load())
        if a.range_source == "trunk":
            pursuit.trunk_fn = lambda kxy, kconf: trunk_range(kxy, kconf, geom.undistort_points, geom.K, geom.pitch, trunk_m, trunk_conf)
    auto_pitch = ref_geom = None
    if a.auto_pitch is not None:
        import copy
        from sentry.perception.person_tilt import AutoPitch
        ref_geom = copy.copy(geom)                                              # the registered pose, never moved: the range it gives is logged next to the live one
        auto_pitch = AutoPitch(geom, apply=a.auto_pitch == "apply", band_deg=float(pc["auto_pitch_band_deg"]), n_consecutive=int(pc["auto_pitch_n_consecutive"]), alpha=float(pc["auto_pitch_alpha"]))
        effective_config["auto_pitch"] = dict(mode=a.auto_pitch, band_deg=auto_pitch.band, n_consecutive=auto_pitch.n, alpha=auto_pitch.alpha, registered_deg=auto_pitch.registered)
        print("auto pitch %s: registered %.2f deg, band +-%.1f deg (obstacle detector keeps its own registered pose)" % (a.auto_pitch, auto_pitch.registered, auto_pitch.band), flush=True)
    if a.no_obstacles:
        print("WARNING --no-obstacles: NO obstacle stop of any kind (pursuit override, forward lock, tower-avoid abort). R1 is the only stop: keep the floor clear.", flush=True)
    print("camera pose %s: pitch %.2f deg, lens %.3f m. Obstacle avoidance is UNTESTED on the robot (floor %s): keep the floor clear, hold R1, release at any problem." % (a.camera_pose, math.degrees(geom.pitch), geom.height_m, a.floor), flush=True)

    cmd, end, done = {"v": 0.0, "w": 0.0, "t": 0.0}, {"reason": None}, threading.Event()
    strike_wakeup = threading.Event()
    pending_wire = {"rec": None}
    clock_est = None
    link = {"t": time.perf_counter()}
    last_proc_t = [None]
    saved, volts0, volts1 = [], None, None
    rx = ssh = None

    def on_strike_accepted(rec, sm_res):
        with strike_lock:
            pending_wire["rec"] = rec
        strike_wakeup.set()
        if audio_player is not None:
            clip = sm_res.command.play if (sm_res is not None and sm_res.command and sm_res.command.play) else "alarm"
            try:
                audio_player.play(clip)
            except Exception:
                pass
        print("STRIKE detected (track=%s growth=%.2f interval=%s s): evading v=%s w=%s"
              % (rec["track_id"], rec["area_growth"], rec["interval_s"], rec["cmd_v"], rec["cmd_w"]), flush=True)

    def process(frame, t, *, t_cap=None, seq=None, epoch=0, t_rx_perf=None, t_decode_perf=None, ev_clock=None):
        if last_proc_t[0] is not None and t <= last_proc_t[0]:
            t = last_proc_t[0] + 1e-6
        last_proc_t[0] = t
        t0_wall = time.time()
        t0_perf = time.perf_counter()
        tracks = perceive(frame)
        obstacles = None if a.no_obstacles else obstacle_input(detect_obstacles(frame, t, mode="pursuit"), detect_obstacles.geometry.size, a.unresolved_bottom)
        last_bearing["v"] = obstacles[1] if obstacles is not None and obstacles[0] is not None else None
        if tower_ta is not None:
            tw = look(geom, tower_obj, frame)
            out = tower_ta.step(t, (tw[1], tw[2]) if tw else None, None if obstacles is None else obstacles[0])
            if out is not None:
                v, w = out[0], out[1]
                if time.perf_counter() - t0_perf > MAX_PROCESS_S:
                    v = w = 0.0
                    tower_ta.cmd = (0.0, 0.0)                                  # the manoeuvre must not count wire time of a command that was not sent
                v_lim = door_limit_clamp(pursuit.pose[0], v, a.door_limit_m)      # the Tower manoeuvre drives too: the door limit applies to it (it did not in the first loop, 12-19)
                lim_hit = v_lim != v
                v = v_lim
                pursuit.avoid_step(t, v, w, out[2])
                if pursuit.rows:
                    pursuit.rows[-1].update(pose_x_m=round(pursuit.pose[0], 3), pose_y_m=round(pursuit.pose[1], 3), door_limit=int(lim_hit))
                cmd.update(v=v, w=w, t=time.perf_counter())
                tower_state["pending"] = True
                return
            if tower_state["pending"]:                                         # the manoeuvre ended (done or aborted): pursue again from this frame
                tower_state["pending"] = False
                pursuit.resume_after_avoid(t)
        fmeta = {
            "t_rx_perf": t_rx_perf,
            "t_decode_perf": t_decode_perf,
            "t_perceive_in_wall": t0_wall,
            "t_perceive_in_perf": t0_perf,
        }
        people = pose_fn(frame) if pose_fn is not None else None
        v, w = pursuit.update(
            t, tracks, people, obstacles,
            t_cap=t_cap, epoch=epoch, seq=seq, frame_meta=fmeta, ev_clock=ev_clock,
            on_strike_accepted=on_strike_accepted,
            fresh=lambda: time.perf_counter() - t0_perf <= MAX_PROCESS_S,
            appearance=embed(frame, tracks) if embed is not None else None,
        )
        if auto_pitch is not None and pursuit.rows:
            tb, tp = pursuit.target_box, None
            if tb is not None and people:
                best = max(((iou(tb, p[0]), p) for p in map(_unpack_pose_person, people)), key=lambda m: m[0])
                tp = best[1] if best[0] >= TRUNK_IOU else None
            row = pursuit.rows[-1]
            row.update(auto_pitch.update(*(tp or (None, None, None))))
            if tb is not None:
                gp_reg = foot_point(ref_geom.ground_point, ref_geom.undistort_points, tb, ref_geom.size, pursuit.feet_row_offset_px)[0]
                row["dist_reg_m"] = None if gp_reg is None else round(gp_reg.distance_m, 3)
        ev_running = evasion is not None and evasion.active(ev_clock if ev_clock is not None else time.perf_counter())
        v_lim = door_limit_clamp(pursuit.pose[0], v, a.door_limit_m)
        if v_lim != v:
            v = v_lim
            pursuit.override_command(v, w)                      # the pose and the log say what was really sent
            lim_hit = True
        else:
            lim_hit = False
        if pursuit.rows:
            pursuit.rows[-1].update(pose_x_m=round(pursuit.pose[0], 3), pose_y_m=round(pursuit.pose[1], 3), door_limit=int(lim_hit))
        if time.perf_counter() - t0_perf > MAX_PROCESS_S and not ev_running:  # a slow frame is an old view of the world: never drive on it
            v, w = 0.0, 0.0
            pursuit.override_command(v, w)                      # the pose and the log say what was really sent
        cmd.update(v=v, w=w, t=time.perf_counter())
        if pursuit.end_reason and end["reason"] is None:
            end["reason"] = pursuit.end_reason
        write_status(a.status, pursuit, "RUN")

    t_run0 = time.perf_counter()
    written = {"done": False}

    def _evasion_summary(strikes_snapshot):
        if evasion is None:
            return None
        accepted_det = [s for s in strikes_snapshot if s.get("source") == "detector" and s.get("accepted")]
        rejected_det = [s for s in strikes_snapshot if s.get("source") == "detector" and not s.get("accepted")]
        accepted_man = [s for s in strikes_snapshot if s.get("source") == "manual_key" and s.get("accepted")]
        wire_sent = [s for s in strikes_snapshot if s.get("sent_wire")]

        def _max_field(items, key):
            vals = [s[key] for s in items if s.get(key) is not None]
            return max(vals) if vals else None

        return dict(
            count=evasion.count,
            rejected=evasion.rejected,
            v=evasion.v,
            w=evasion.w,
            duration_s=evasion.duration_s,
            cooldown_s=evasion.cooldown_s,
            auto_strike=lunge_detector is not None,
            evade_only=bool(a.evade_only),
            detector_settings=None if lunge_detector is None else dataclasses.asdict(lunge_detector.settings),
            state_machine_state=None if sm is None else sm.state.value,
            detector_strikes_accepted=len(accepted_det),
            detector_strikes_rejected=len(rejected_det),
            manual_strikes_accepted=len(accepted_man),
            wire_sent_strikes=len(wire_sent),
            clock_synced=clock_est is not None,
            clock_rtt_ms=None if clock_est is None else round(clock_est.rtt_s * 1000.0, 3),
            max_det_in_to_ready_ms=_max_field(accepted_det, "det_in_to_ready_ms"),
            max_det_in_to_cmd_ms=_max_field(wire_sent, "det_in_to_cmd_ms"),
            max_perceive_to_cmd_ms=_max_field(wire_sent, "perceive_to_cmd_ms"),
            max_rx_to_cmd_ms=_max_field(wire_sent, "rx_to_cmd_ms"),
            max_capture_to_cmd_ms=_max_field(wire_sent, "capture_to_cmd_ms"),
            max_capture_to_cmd_upper_ms=_max_field(wire_sent, "capture_to_cmd_upper_ms"),
        )

    def write_outputs():
        """Called from the live loop's finally (also after an error or Ctrl+C), so the evidence of a stopped run is never lost."""
        if written["done"]:
            return
        written["done"] = True
        with strike_lock:
            strikes_snapshot = [dict(s) for s in pursuit.strike_events]
        summary = dict(pursuit.summary(), label=a.label, dry_run=a.dry_run, replay=a.replay, end_reason=end["reason"], camera_pose_file=a.camera_pose, pitch_down_deg=round(math.degrees(geom.pitch), 2),
                       feet_row_offset_px=pursuit.feet_row_offset_px, range_source=a.range_source, trunk_length_m=trunk_m, trunk_conf_min=trunk_conf, trunk_frames=sum(1 for r in pursuit.rows if r.get("range_src") == "trunk"), config=effective_config, battery_v_start=volts0, battery_v_end=volts1, seconds=round(time.perf_counter() - t_run0, 1), date=time.strftime("%Y-%m-%d %H:%M"), obstacle_avoidance=not a.no_obstacles, floor=a.floor,
                       tower_avoid=None if tower_ta is None else dict(count=tower_ta.count, aborted=tower_ta.aborted, events=tower_ta.events, config=dataclasses.asdict(tower_ta.cfg)),
                       evasion=_evasion_summary(strikes_snapshot))
        run_dir = save_run(a.out, a.label, pursuit.rows, summary, saved, strikes=strikes_snapshot if evasion is not None else None)
        write_status(a.status, pursuit, "ENDED", ended=True)
        print("ENDED: %s | %s" % (end["reason"], json.dumps({k: summary[k] for k in ("frames", "run_span_s", "unobserved_time_s", "coverage_tracked_fraction", "time_fraction_distance_in_band_of_run", "time_fraction_centred_of_run", "hold_events")})), flush=True)
        print("saved", run_dir, flush=True)

    if a.replay is not None:
        replay_root = Path(a.replay)
        meta_path = replay_root / "jetbot_meta.jsonl"
        if meta_path.is_file():
            raw_lines = [ln for ln in meta_path.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
            if not raw_lines:
                raise SystemExit("no metadata rows in %s" % meta_path)
            t0_local, t0_cap, prev_seq, prev_t_cap, epoch, n_ok = None, None, None, None, 0, 0
            for idx, ln in enumerate(raw_lines):
                meta = json.loads(ln)
                rel = meta.get("file", "")
                p_img = replay_root / "jetbot" / rel
                if not p_img.is_file():
                    p_img = replay_root / rel
                img = cv2.imread(str(p_img))
                if img is None or img.shape[1::-1] != tuple(geom.size):
                    continue
                seq = meta.get("seq")
                t_cap = meta.get("t_cap")
                if t_cap is not None and (isinstance(t_cap, bool) or not isinstance(t_cap, (int, float)) or not math.isfinite(t_cap)):
                    t_cap = None
                t_loc_raw = meta.get("t_local")
                if t_loc_raw is not None and (isinstance(t_loc_raw, bool) or not isinstance(t_loc_raw, (int, float)) or not math.isfinite(t_loc_raw)):
                    t_loc_raw = None
                if (prev_seq is not None and seq is not None and seq < prev_seq) or (prev_t_cap is not None and t_cap is not None and t_cap < prev_t_cap):
                    epoch += 1
                    pursuit.ctl.reset()
                if seq is not None:
                    prev_seq = seq
                if t_cap is not None:
                    prev_t_cap = t_cap
                if t_loc_raw is not None:
                    if t0_local is None:
                        t0_local = float(t_loc_raw)
                    t_rel = float(t_loc_raw) - t0_local
                elif t_cap is not None:
                    if t0_cap is None:
                        t0_cap = float(t_cap)
                    base_off = (last_proc_t[0] + 1.0 / a.replay_fps) if (last_proc_t[0] is not None and t0_cap == float(t_cap)) else 0.0
                    t_rel = base_off + (float(t_cap) - t0_cap)
                else:
                    t_rel = (last_proc_t[0] + 1.0 / a.replay_fps) if last_proc_t[0] is not None else (idx / a.replay_fps)
                if last_proc_t[0] is not None and t_rel <= last_proc_t[0]:
                    t_rel = last_proc_t[0] + 1e-3
                process(img, t_rel, t_cap=t_cap, seq=seq, epoch=epoch, ev_clock=t_rel)
                n_ok += 1
            if n_ok == 0:
                raise SystemExit("no valid %s images in %s" % (geom.size, a.replay))
        else:
            files = sorted(p for p in replay_root.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
            if not files:
                raise SystemExit("no images in %s" % a.replay)
            stamps = frame_stamps(files)                                        # --save-frames names each frame by its run time: replay on that clock, in that order
            if stamps is not None:
                files = [p for _, p in sorted(zip(stamps, files))]
            for i, p in enumerate(files):
                img = cv2.imread(str(p))
                if img is None or img.shape[1::-1] != tuple(geom.size):
                    continue
                t_rel = float(p.stem) if stamps is not None else i / a.replay_fps
                process(img, t_rel, ev_clock=t_rel)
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
        if a.evade or a.evade_only:
            try:
                from sentry.net.clock_sync import synchronize
                clock_est = synchronize(ip=a.ip)
                print("clock sync OK: offset %.3f s, RTT %.1f ms" % (clock_est.offset_s, clock_est.rtt_s * 1000.0), flush=True)
            except (OSError, TimeoutError, ValueError) as exc:
                print("clock sync unavailable (%s): capture_to_cmd_ms will be null, laptop rx_to_cmd_ms and det_in_to_cmd_ms remain active" % exc, flush=True)
                clock_est = None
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
            if pose_fn is not None:
                pose_fn(first.frame_bgr)
        from sentry.app.preview import PreviewWriter
        preview_w = PreviewWriter(a.preview_jpg) if a.preview_jpg else None
        print("start checks passed: battery, video", flush=True)
        r1 = {"held": True, "fail": 0}
        if a.go_file and not a.dry_run:
            print("WAITING FOR GO (models loaded; the chase waits for %s)" % a.go_file, flush=True)
            while not os.path.exists(a.go_file):
                if a.stop_file and os.path.exists(a.stop_file):
                    raise SystemExit("ABORT: stop file before the go signal")
                time.sleep(0.2)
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
                    strike_wakeup.clear()
                    if s is not None:
                        now_s = time.perf_counter()
                        with strike_lock:
                            ov = evasion.step(now_s) if (evasion is not None and end["reason"] is None) else None   # the strike pulse outranks pursuit, hold and the obstacle override; the robot cap and the e-stop still apply
                            if ov is None:
                                pending_wire["rec"] = None
                                pend = None
                            else:
                                pend = pending_wire["rec"]
                        if ov is not None:
                            if pend is not None:
                                sent_ok = getattr(s, "send_urgent", s.send)(*ov)
                                if sent_ok is not False:
                                    t_sent_perf = time.perf_counter()
                                    t_sent_wall = time.time()
                                    with strike_lock:
                                        if pending_wire["rec"] is pend:
                                            pending_wire["rec"] = None
                                        _stamp_wire_send(pend, t_sent_wall, t_sent_perf, _clock_for(pend, clock_est))
                            else:
                                s.send(*ov)
                        else:
                            s.send(*((0.0, 0.0) if a.evade_only else command_to_send(cmd, now_s)))
                    strike_wakeup.wait(1 / 30.0)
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
        t_run0 = time.perf_counter()
        link["t"] = t_run0
        live_prev_seq, live_prev_t_cap, live_epoch = None, None, 0
        posix_tty_old = None
        posix_fd = None
        if os.name != "nt":
            try:
                if sys.stdin is not None and sys.stdin.isatty():
                    import termios
                    import tty
                    posix_fd = sys.stdin.fileno()
                    posix_tty_old = termios.tcgetattr(posix_fd)
                    tty.setcbreak(posix_fd)
            except Exception:
                posix_tty_old = posix_fd = None

        def _poll_operator_key():
            try:
                import msvcrt
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("\x00", "\xe0"):
                        msvcrt.getwch()
                        return None
                    return ch.lower()
                return None
            except ImportError:
                pass
            if posix_fd is not None:
                import select
                rdy, _, _ = select.select([posix_fd], [], [], 0.0)
                if rdy:
                    raw = os.read(posix_fd, 16)
                    if not raw or raw.startswith(b"\x1b"):
                        return None
                    return raw[:1].decode("utf-8", errors="ignore").lower() or None
            return None

        try:
            while end["reason"] is None:
                f = rx.read(timeout=0.5)
                now_mono = time.perf_counter()
                if f is None:
                    if now_mono - link["t"] > LINK_STALE_S:
                        cmd.update(v=0.0, w=0.0, t=now_mono)                  # no video: stop at once
                    if now_mono - link["t"] > 3.0:
                        end["reason"] = "no robot frame for 3 s"
                    continue
                link["t"] = now_mono
                f_seq = getattr(f, "seq", None)
                f_t_cap = getattr(f, "t_cap", None)
                f_t_rx = getattr(f, "t_rx", None)
                f_t_decode = getattr(f, "t_decode", None)
                if (live_prev_seq is not None and f_seq is not None and f_seq < live_prev_seq) or (live_prev_t_cap is not None and f_t_cap is not None and f_t_cap < live_prev_t_cap):
                    live_epoch += 1
                    pursuit.ctl.reset()
                if f_seq is not None:
                    live_prev_seq = f_seq
                if f_t_cap is not None:
                    live_prev_t_cap = f_t_cap
                t_rel = now_mono - t_run0
                process(f.frame_bgr, t_rel, t_cap=f_t_cap, seq=f_seq, epoch=live_epoch, t_rx_perf=f_t_rx, t_decode_perf=f_t_decode)
                if preview_w is not None:
                    preview_w.maybe(f.frame_bgr)
                if a.save_frames:
                    ok_, jpg = cv2.imencode(".jpg", f.frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok_:
                        saved.append((t_rel, jpg.tobytes()))
                if now_mono - t_run0 > a.seconds:
                    end["reason"] = "time limit"
                key = _poll_operator_key()
                if key == "q":
                    end["reason"] = "operator pressed q"
                elif a.stop_file and os.path.exists(a.stop_file):
                    end["reason"] = "stop file (Tower saw the target leave, or operator STOP)"
                elif key == "e" and evasion is not None:
                    t_key_wall, t_key_perf = time.time(), time.perf_counter()
                    side_man = ("left" if last_bearing["v"] > 0.0 else ("right" if last_bearing["v"] < 0.0 else None)) if last_bearing["v"] is not None else None
                    with strike_lock:
                        ok_ev = evasion.trigger(t_key_perf, last_bearing["v"])
                        sm_res_man = None
                        if sm is not None and ok_ev:
                            sm_t_man = max(sm.t, t_key_perf - t_run0)
                            if sm.state.value == "EVADE":
                                sm.handle_event("EVADE_COMPLETE", t=sm_t_man)
                            if sm.in_evade_cooldown(sm_t_man):
                                sm.last_evade_end_t = sm_t_man - sm.cfg.evade_cooldown_s
                            sm_res_man = sm.handle_event("STRIKE", {"obstacle_side": side_man} if side_man else None, t=sm_t_man)
                        ev_step = evasion.step(t_key_perf) if ok_ev else None
                        man_rec = {
                            "source": "manual_key",
                            "accepted": bool(ok_ev),
                            "epoch": live_epoch,
                            "seq": live_prev_seq,
                            "track_id": pursuit.target_id,
                            "t_run_s": round(t_key_perf - t_run0, 4),
                            "t_cap": None,
                            "t_rx_perf": None,
                            "t_decode_perf": None,
                            "t_perceive_in_wall": None,
                            "t_perceive_in_perf": None,
                            "t_det_in_wall": round(t_key_wall, 6),
                            "t_det_in_perf": round(t_key_perf, 6),
                            "t_det_out_wall": round(t_key_wall, 6),
                            "t_det_out_perf": round(t_key_perf, 6),
                            "t_cmd_ready_wall": round(t_key_wall, 6),
                            "t_cmd_ready_perf": round(t_key_perf, 6),
                            "t_cmd_sent_wall": None,
                            "t_cmd_sent_perf": None,
                            "sent_wire": False,
                            "det_in_to_ready_ms": 0.0,
                            "det_in_to_cmd_ms": None,
                            "perceive_to_cmd_ms": None,
                            "rx_to_cmd_ms": None,
                            "capture_to_cmd_ms": None,
                            "capture_to_cmd_upper_ms": None,
                            "area_growth": 0.0,
                            "interval_s": None,
                            "ankle_rise_fraction": 0.0,
                            "reason": "manual_key",
                            "obstacle_side": side_man,
                            "cmd_v": None if ev_step is None else round(float(ev_step[0]), 3),
                            "cmd_w": None if ev_step is None else round(float(ev_step[1]), 3),
                            "play": sm_res_man.command.play if (ok_ev and sm_res_man is not None and sm_res_man.command) else None,
                        }
                        pursuit.strike_events.append(man_rec)
                        if ok_ev:
                            pending_wire["rec"] = man_rec
                    if ok_ev:
                        strike_wakeup.set()
                        if audio_player is not None:
                            try:
                                audio_player.play("alarm")
                            except Exception:
                                pass
                    print("STRIKE injected: %s" % ("evading" if ok_ev else "ignored (pulse or cooldown)"), flush=True)
        except BaseException as e:                                            # inference error, Ctrl+C, ...: keep the reason in the evidence
            if end["reason"] is None:
                end["reason"] = "error: %s: %s" % (type(e).__name__, e)
            raise
        finally:
            if posix_tty_old is not None and posix_fd is not None:
                try:
                    import termios
                    termios.tcsetattr(posix_fd, termios.TCSADRAIN, posix_tty_old)
                except Exception:
                    pass
            cmd.update(v=0.0, w=0.0, t=time.perf_counter())
            time.sleep(0.4)
            done.set()
            strike_wakeup.set()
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
