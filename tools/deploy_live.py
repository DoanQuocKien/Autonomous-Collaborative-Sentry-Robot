"""Live Phase 1 deployment (the T2 deployment sequence): the robot drives to the sweet spot, the laptop prompts, the ESP32 handshake is checked, the robot backs up to standby.

  python -m tools.deploy_live --label cafe --vantage 1.2 0.6 --centre 3.0 0.0 --handshake data/handshake/cafe_arch --no-robot     # laptop rehearsal: real ESP32 handshake + prompts, a simulated pose
  python -m tools.deploy_live --label class --vantage 1.8 0.5 --centre 4.0 0.0 --handshake data/handshake/class_door --dry-run    # robot connected, NO motor commands
  python -m tools.deploy_live --label class --vantage 1.8 0.5 --centre 4.0 0.0 --handshake data/handshake/class_door --camera-pose calib/camera_pose_x.json   # the real run

SECOND MODE (Phase 1 chain, `--door`): instead of typing the sweet spot, declare the room and let the tool choose it:
  python -m tools.deploy_live --label p1 --door 5.1 0.0 --box -1 -2 5 2 --wall 5.1 -2.1 5.1 2.1 --wall -1.1 -2.1 -1.1 2.1 --wall -1.1 2.1 5.1 2.1 --wall -1.1 -2.1 5.1 -2.1 \
        --centre 2 0 --entrance sim --handshake manual --no-robot --no-audio          # laptop rehearsal: a simulated entrance detector, the key v verifies
The robot scans in short pulses until the entrance detector (--entrance <folder from tools.enroll_entrance>, `sim`, or `manual` = the key e) sees the door, picks the best sweet spot
inside the declared room (sentry/nav/declared_room.py: line of sight, 1.5-3.0 m from the door with --distance-margin on each side, close to a wall, reachable in a straight line) and deploys.
The map is DECLARED from your tape measurements (box = cleared floor, walls and door occupied), not explored: say so in the report. No sweet spot or no entrance: the run stops with the reason.

Coordinates are in the START frame, metres, measured with a tape: the robot starts at (0, 0) facing +x, y is to its left. --vantage is where it must stop (the sweet spot: line of
sight to the door, 1.5-3.0 m from it, near a wall or furniture), --centre the room centre it turns to face. --handshake is a folder with ref/ and sweep/ made by tools.handshake_test
(the ESP32's own reference frames of the door and a sweep of the room without it); `manual` replaces the detector by the key v (verify). Close every other reader of the ESP32 stream.
SEQUENCE: start checks (battery, frames, optional obstacle check, handshake models) -> 3 beeps -> HOLD R1 -> the robot drives, the laptop says "place the entrance camera", you hold the ESP32 toward
the door, the laptop says "camera verified", the robot reverses and stops (STANDBY) -> 2 beeps -> a few questions for the T2 sheet (tape distances).
SAFETY: the robot only moves while R1 is held (robot_udp + estop, speed cap 0.3). The run also stops on: R1 released, the e-stop poll failing twice, no robot frame for 0.5 s, the time limit, q
in this window, and (only with --camera-pose) a blocker seen by the obstacle detector while driving forward: it STOPS, it does not avoid. A cleared floor is the operator's job; people are not
obstacles to the detector. Commands are legal for the motor dead zone (sentry/app/deploy_runner.py); the pose is dead reckoning (indicative only: heading error about +-10 deg per metre).
OUTPUT: data/deploy/<label>_<n>/ with log.csv and summary.json (events, prompts, end reason, DR error at the vantage, handshake statistics, battery, your tape answers).
"""
import argparse
import csv
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

from sentry.app.audio import AudioPromptPlayer, LocalSpeaker
from sentry.app.deploy_runner import DeployRunner, DeploySettings
from sentry.app.state_machine import State, StateMachine
from sentry.nav.explore import ExploreSettings, Explorer, fresh_command
from sentry.nav.wheel_model import WheelModel

ESTOP_LATCH = "/home/jetbot/sentry/ESTOP"
from sentry.config import load as _load_cfg
from sentry.config import is_private
MIN_BATTERY_V = _load_cfg()["safety"]["min_battery_live_v"]        # config.toml [safety]; graded runs: the speed model is fitted at 11.28-11.70 V and the 2026-10-30 blind runs were all at 11.28-11.36 V
ESP_FRESH_S = 1.0           # a handshake result older than this counts as "not in view"
LINK_STALE_S = 0.5          # no robot frame for this long: stop
LINK_GRACE_S = 1.0          # extra time for the first frame after the threads start


def beep(freq, ms):
    try:
        import winsound
        winsound.Beep(freq, ms)
    except ImportError:
        sys.stdout.write("\a")
        sys.stdout.flush()


def key_pressed():
    try:
        import msvcrt
        if msvcrt.kbhit():
            return msvcrt.getwch().lower()
    except ImportError:
        pass
    return None


class WindowedHandshake(object):
    """Live handshake rule over the detector's per-frame answers: "in view" only when, in the last `span_s` seconds, there are at least `min_frames` answers and at least `frac` of them
    are in view. WHY: on 2026-10-30 at the classroom door, a single-frame detector answered "in view" for isolated frames and short runs of 4-8 frames even when the ESP32 pointed
    away (21 in a row at the glazed partition): the state machine's rule of 3 consecutive frames would have verified in 7 of 10 reject trials, and a latched single answer (what this
    tool did before) would verify on ONE frame. The placed camera is still, so a real placement gives a steady majority for seconds."""

    def __init__(self, span_s=5.0, min_frames=6, frac=0.7):
        self.span_s, self.min_frames, self.frac = span_s, min_frames, frac
        self.results = []                                    # (t, in_view)
        self.since = float("-inf")                           # answers older than this do not count (reset): a timestamp, not a clear, so the reader thread cannot put old answers back

    def add(self, t, in_view):
        self.results.append((t, bool(in_view)))
        self.results = [(tt, v) for tt, v in list(self.results) if t - tt <= self.span_s]

    def reset(self, t):
        self.since = t

    def _window(self, now):
        return [v for tt, v in list(self.results) if now - tt <= self.span_s and tt >= self.since]

    def in_view(self, now):
        w = self._window(now)
        return len(w) >= self.min_frames and sum(w) / float(len(w)) >= self.frac

    def stats(self, now):
        w = self._window(now)
        return len(w), (sum(w) / float(len(w)) if w else 0.0)


def make_flag(esp, window, sm, waiting_state=State.WAIT_CAMERA):
    """The handshake flag for the control loop. The window is CLEARED each time the machine enters the waiting state (the prompt "place the entrance camera"): evidence gathered
    BEFORE the request must not verify the camera (the first classroom rehearsal on 2026-10-30 verified 0.1 s after the prompt because the ESP32 already faced the door)."""
    seen = {"state": None}

    def flag(now):
        esp["in_view"] = window.in_view(now) if esp.get("t") is not None else esp["in_view"]
        if sm.state != seen["state"]:
            if sm.state == waiting_state:
                window.reset(now)
                esp["in_view"], esp["t"] = False, None
            seen["state"] = sm.state
        return fresh_flag(esp, now)
    return flag


def fresh_flag(feed, now, max_age=ESP_FRESH_S):
    """feed: dict with in_view and t (when the detector last answered), or None -> True only for a fresh in-view answer."""
    return bool(feed and feed.get("t") is not None and now - feed["t"] <= max_age and feed.get("in_view"))

SPIN_PULSE_S, SPIN_PAUSE_S, FIX_STILL_S, FIX_MAX_W = 0.2, 0.5, 0.4, 0.15     # a spin goes in 0.2 s pulses with 0.5 s pauses when marker fixes are on; a fix needs the robot still for 0.4 s; steering below 0.15 counts as straight


def blend_fix(pose, fix, gain):
    """Move the dead-reckoned pose toward a marker pose by `gain` (yaw along the short way)."""
    x, y, yaw = pose
    return (x + gain * (fix[0] - x), y + gain * (fix[1] - y), math.atan2(math.sin(yaw + gain * math.atan2(math.sin(fix[2] - yaw), math.cos(fix[2] - yaw))), math.cos(yaw + gain * math.atan2(math.sin(fix[2] - yaw), math.cos(fix[2] - yaw)))))


def control_loop(runner, model, cmd, end, get_flag, get_link, seconds, clock=time.time, sleep=time.sleep, rate_hz=30.0, key=lambda: None, pose_cb=None, get_fix=None, gate=None):
    """The 30 Hz loop: dead-reckon the pose from the command the robot was given, step the runner, publish the command, check the safety conditions.
    get_link(now) -> None (no robot) or dict(stale=bool, blocked=bool). Returns (rows, final pose, dead-reckoned path length). Ends by setting end['reason']."""
    x = y = yaw = 0.0
    path, prev, rows, manual_until = 0.0, (0.0, 0.0), [], 0.0
    fix_seen, last_moving, spin_start, pause_until, end["fixes"] = 0, clock(), None, 0.0, 0     # get_fix(): (n, x, y, yaw, distance) of the newest marker pose or None
    t0 = last = clock()
    runner.start(0.0, 0.0)
    last_state = None
    while end["reason"] is None:
        now = clock()
        t = now - t0
        k = key()
        if k == "q":
            end["reason"] = "operator pressed q"
            break
        dt = min(now - last, 0.1)
        last = now
        v_m, w_r = model.body_speeds(*prev)                  # the pose follows what the robot was told to do during dt
        x += v_m * math.cos(yaw) * dt
        y += v_m * math.sin(yaw) * dt
        yaw = math.atan2(math.sin(yaw + w_r * dt), math.cos(yaw + w_r * dt))
        path += abs(v_m) * dt
        if get_fix is not None:
            if abs(prev[1]) >= FIX_MAX_W or prev[0] < 0:
                last_moving = now                             # turning (or reversing): the frame is older than the pose, so no fix until the robot has been still for FIX_STILL_S
            fx = get_fix()
            if fx is not None and fx[0] != fix_seen:
                fix_seen = fx[0]
                if now - last_moving >= FIX_STILL_S:
                    x, y, yaw = blend_fix((x, y, yaw), fx[1:4], 0.3 if fx[4] <= 1.5 else 0.2)
                    end["fixes"] += 1
        if pose_cb is not None:
            pose_cb((x, y, yaw))
        link = get_link(now)
        if link is not None and link["stale"]:
            end["reason"] = "no robot frame for %.1f s" % LINK_STALE_S
            break
        if k == "v":
            manual_until = now + 0.5                          # the key latches for 0.5 s: the runner needs 3 consecutive in-view ticks
        flag = get_flag(now) or now < manual_until
        if gate is not None and not gate(now):
            flag = False                                      # the tower gate also covers the manual key (--handshake manual)
        v, w = runner.step(t, (x, y, yaw), flag)
        reset = getattr(runner, "pose_reset", None)
        if reset is not None:
            x, y, yaw = reset
            runner.pose_reset = None
        failed = getattr(runner, "failed", None)                 # a chain runner (Phase1Runner) says why it cannot go on
        if failed:
            end["reason"] = failed
            cmd.update(v=0.0, w=0.0, t=now)
            break
        if link is not None and link["blocked"] and v > 0.0:
            end["reason"] = "obstacle ahead while driving (stopped; this tool does not avoid)"
            v = w = 0.0
            cmd.update(v=0.0, w=0.0, t=now)
            break
        if get_fix is not None and v == 0.0 and w != 0.0:        # a spin goes in pulses so that the marker fix can look at a still robot between them
            if now < pause_until:
                w = 0.0
            elif spin_start is None:
                spin_start = now
            elif now - spin_start >= SPIN_PULSE_S:
                spin_start, pause_until, w = None, now + SPIN_PAUSE_S, 0.0
        else:
            spin_start = None
        prev = (v, w)
        cmd.update(v=v, w=w, t=now)
        rows.append((round(t, 3), round(x, 3), round(y, 3), round(yaw, 3), v, round(w, 3), runner.sm.state.value, int(flag)))
        if runner.sm.state != last_state:
            last_state = runner.sm.state
            if last_state == State.WAIT_CAMERA:
                print("PLACE THE ESP32 and keep HOLDING R1 until the 2 beeps (at least 10 s): verification takes 1-2 s after the camera is aimed", flush=True)
        if runner.sm.state == State.STANDBY:
            end["reason"] = "STANDBY reached"
            print("STANDBY: release R1 now", flush=True)
            break
        if t > seconds:
            end["reason"] = "time limit"
            break
        sleep(max(0.0, 1.0 / rate_hz - (clock() - now)))
    return rows, (x, y, yaw), path


def make_handshake(folder, from_robot=False):
    """EntranceDetector enrolled with the ESP32's own reference frames and calibrated on the sweep (as tools.handshake_test eval). from_robot: returned EMPTY, enrolled later by enrol_from_robot()."""
    import cv2
    from sentry.perception.entrance import EntranceConfig, EntranceDetector
    if from_robot:
        print("handshake detector: reference = the robot's own frame at the stand-off (sweep from %s)" % folder, flush=True)
        return EntranceDetector(None, EntranceConfig())
    root = Path(folder)
    refs = [cv2.imread(str(p)) for p in sorted((root / "ref").glob("r*.jpg"))]
    sweep = [cv2.imread(str(p)) for p in sorted((root / "sweep").glob("s*.jpg"))]
    if not refs or not sweep:
        raise SystemExit("%s needs ref/r*.jpg and sweep/s*.jpg (python -m tools.handshake_test ref|sweep --name ...)" % folder)
    det = EntranceDetector(None, EntranceConfig())
    det.enroll_esp32(refs)
    thr = det.calibrate(sweep[::2] if len(sweep) > 60 else sweep)
    print("handshake detector: %d reference frames, XFeat threshold %s" % (len(refs), thr[0]), flush=True)
    return det


def enrol_from_robot(det, robot_frame, folder, hfov, pitch, min_inliers=0, save_to=None, yaw=0.0):
    """Render the robot's frame as the ESP32 view, enrol it as the only reference and calibrate the XFeat threshold on the sweep. -> the rendered view."""
    import cv2
    from sentry.perception.virtual_view import load_fisheye, render_esp_view
    K, D, size = load_fisheye()
    view = render_esp_view(robot_frame, K, D, hfov_deg=hfov, pitch_deg=pitch, yaw_deg=yaw, size=(640, 480))
    det.enroll_esp32([view])
    if min_inliers > 0:
        det.xfeat_thr = min_inliers                     # the fixed floor replaces the sweep calibration (it was 2-4 s at the stand-off, while R1 is held)
    else:
        sweep = [cv2.imread(str(p)) for p in sorted((Path(folder) / "sweep").glob("s*.jpg"))]
        if not sweep:
            raise SystemExit("%s needs sweep/s*.jpg" % folder)
        det.calibrate(sweep[::4])
    thr = (det.xfeat_thr,)
    print("handshake reference from the robot: XFeat threshold %s (hfov %.0f, pitch %+.0f)" % (thr[0], hfov, pitch), flush=True)
    if save_to is not None:
        cv2.imwrite(str(save_to), view)
    return view


def new_run_dir(out, label):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    numbers = [int(path.name[len(label) + 1:]) for path in out.glob(label + "_*")
               if path.name[len(label) + 1:].isdigit()]
    number = max(numbers, default=0) + 1
    while True:
        path = out / ("%s_%d" % (label, number))
        try:
            path.mkdir(exist_ok=False)
            return path
        except FileExistsError:
            number += 1


def main():
    import cv2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", default="run")
    ap.add_argument("--vantage", type=float, nargs=2, default=None, metavar=("X", "Y"), help="the sweet spot typed in (manual mode); not needed with --door")
    ap.add_argument("--find-door", action="store_true", help="find and centre the door, then drive to [find_door].stand_off_m (default 2.25 m) using the enrolment scale, wait for tower/handshake and reverse to STANDBY. Use --centre-only to centre in place")
    approach_mode = ap.add_mutually_exclusive_group()
    approach_mode.add_argument("--stand-off", type=float, default=None, help="--find-door: target distance in m, overriding [find_door].stand_off_m. Uses ref_range_m from entrance.json")
    approach_mode.add_argument("--centre-only", action="store_true", help="--find-door: centre in place, then prompt/handshake/reverse without the forward approach")
    ap.add_argument("--area-exponent", type=float, default=2.0, help="--find-door: outline area ~ range^-exponent (see tools.approach_door)")
    ap.add_argument("--door", type=float, nargs=2, default=None, metavar=("X", "Y"), help="Phase 1 chain: the door position (tape, start frame); the sweet spot is chosen from the declared room")
    ap.add_argument("--box", type=float, nargs=4, default=None, metavar=("X0", "Y0", "X1", "Y1"), help="the cleared floor of the declared room (with --door)")
    ap.add_argument("--wall", type=float, nargs=4, action="append", default=[], metavar=("X0", "Y0", "X1", "Y1"), help="a wall segment of the declared room (repeat); the door must lie on one")
    ap.add_argument("--entrance", default=None, help="with --door: a folder from tools.enroll_entrance (the robot's own camera), 'sim' (simulated from the pose) or 'manual' (key e)")
    ap.add_argument("--scan-hold", type=float, default=0.8, help="with --door: seconds to hold still between scan pulses; the robot-eye entrance detector runs at about 4 fps (233 ms per frame), and the filter needs 3 in-view results in a row")
    ap.add_argument("--distance-margin", type=float, default=0.3, help="with --door: shrink the 1.5-3.0 m window by this on each side (dead reckoning error)")
    ap.add_argument("--centre", type=float, nargs=2, default=None, metavar=("X", "Y"), help="the room centre the robot turns to face (not with --find-door: it faces the door)")
    ap.add_argument("--handshake", default="manual", help="folder with ref/ and sweep/ from tools.handshake_test, or 'manual' (press v)")
    ap.add_argument("--esp-ip", default="auto", help="the ESP32-CAM address, or auto (found on the network: the hotspot hands out a new subnet on some days)")
    ap.add_argument("--camera-pose", default=None, help="camera pose JSON of the CURRENT mount: enables the obstacle stop (and the start check)")
    ap.add_argument("--floor", choices=("glossy", "matte", "unknown"), default="unknown")
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--dry-run", action="store_true", help="robot connected (frames, battery) but NO motor commands and R1 not needed; the pose is integrated as if the commands were executed")
    ap.add_argument("--no-robot", action="store_true", help="no robot at all (laptop rehearsal): implies --dry-run")
    ap.add_argument("--wait", type=float, default=30.0, help="seconds to wait for R1 after the beeps")
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--user", default="jetbot")
    ap.add_argument("--password", default=os.environ.get("JETBOT_PASSWORD"))
    ap.add_argument("--out", default="data/deploy")
    ap.add_argument("--motion-session", default=None, help="calib/motion_session_*.json from tools.motion_check: this floor's speed scale, left/right turn scales and drift for the dead reckoning (without it the robot veered off the line on 2026-10-30)")
    ap.add_argument("--anchors", default=None, help="ArUco board anchors CSV (marker_id,x_m,y_m,z_m,yaw_deg) in the frame of the start pose: the pose is corrected from the boards in the robot's video (spins go in pulses)")
    ap.add_argument("--fix-range", type=float, default=1.5, help="boards farther than this give no pose fix (their orientation is too noisy)")
    ap.add_argument("--servo-marker", type=int, default=None, help="approach by following this board (id) in the robot's video: spin in pulses until it is seen, drive at it steering by its bearing, stop at --servo-stop (dead reckoning only until it is first seen)")
    ap.add_argument("--servo-board", type=float, nargs=2, default=None, metavar=("X", "Y"), help="--servo-marker: the board's position in the start frame; on arrival the pose is set to the vantage with the heading toward it (so the turn to face the centre starts from the truth)")
    ap.add_argument("--servo-margin", type=float, default=0.044, help="--servo-marker: stop the motors this much BEFORE the stop range: the robot coasts 0.043 m (sd 0.014, n = 5, 2026-10-30) after the command goes to zero")
    ap.add_argument("--servo-stop", type=float, default=0.87, help="--servo-marker: stop at this camera-to-board range (m) = the sweet spot's distance to the board")
    ap.add_argument("--min-battery", type=float, default=MIN_BATTERY_V, help="refuse to start below this pack voltage (project rule: 11.1 V is OK, 10.5 V stop; the speed model is calibrated at 11.8-12.2 V)")
    ap.add_argument("--no-save-frames", action="store_true", help="by default every robot video frame of the run is saved (JPEG q80, with its time) in <run>/frames for later analysis; faces may be in them: data/ stays local")
    ap.add_argument("--handshake-from-robot", action="store_true", help="the --handshake folder supplies only sweep/ (negatives); the reference is the ROBOT's own frame at the stand-off, rendered as the ESP32's flat narrow view (sentry/perception/virtual_view.py), so the tower's mounting angle does not matter")
    ap.add_argument("--aim-deg", type=float, default=0.0, help="--find-door: the detected door bearing the Sentry centres on, in degrees (+ = door to the left). The detector centres on its inlier centroid, which sat about 8 deg right of the visual door centre on 2026-12-12 (detector +5, tape/image about 13), so +8 aims the Sentry at the visual centre")
    ap.add_argument("--hs-hfov", type=float, default=35.0, help="--handshake-from-robot: virtual horizontal field of view in degrees (matched to the ESP32, not calibrated; offline 2026-12-12: 35-40 separated best)")
    ap.add_argument("--preview-esp", default=None, help="write the Tower's latest frame (small JPEG, about 3 per second) here for tools.loop_console")
    ap.add_argument("--hs-min-inliers", type=int, default=60, help="--handshake-from-robot: XFeat inlier floor. The sweep-only threshold (about 27) is too low: tower frames from the wrong pose still see part of the door and reach 41-54 inliers, true placements gave 83-117 offline")
    ap.add_argument("--hs-pitch", type=float, default=20.0, help="--handshake-from-robot: virtual up-tilt in degrees (the tower sits low and aims up at the door)")
    ap.add_argument("--hs-span", type=float, default=5.0, help="handshake rule: window in seconds (the detector answers at about 1.5-2.2 fps in a live run: 5 s holds 7-11 answers)")
    ap.add_argument("--hs-frames", type=int, default=6, help="handshake rule: at least this many detector answers in the window")
    ap.add_argument("--hs-frac", type=float, default=0.7, help="handshake rule: at least this fraction of them in view (the camera is placed still: a real placement gives a steady majority)")
    ap.add_argument("--answers", default=None, help="JSON file with the tape answers (keys as in summary.json tape_answers); without it they are asked at the end when a terminal is attached, else add them with tools.tape_answers")
    ap.add_argument("--tower-place", action="store_true", help="the ESP32 sits on the tower: after the robot stops, the tower must be PLACED in front of it, back marker (id 10) toward the robot, within --tower-range and --tower-bearing for --tower-hold s, BEFORE the handshake counts; with --door the stop is moved --tower-offset farther from the door (the tower, not the robot, must be in the 1.5-3.0 m window)")
    ap.add_argument("--tower-pose", default="calib/camera_pose_self_1120_1.json", help="--tower-place: camera pose JSON for the marker detector (only the lens model is used)")
    ap.add_argument("--tower-range", type=float, nargs=2, default=(0.2, 0.3), metavar=("MIN", "MAX"), help="--tower-place: camera-to-tower distance window (m, PnP; read 0.23 for a tape 0.20 on 2026-11-20)")
    ap.add_argument("--tower-bearing", type=float, default=15.0, help="--tower-place: |bearing| limit of the tower (deg)")
    ap.add_argument("--tower-hold", type=float, default=1.0, help="--tower-place: seconds the tower must stay in the window")
    ap.add_argument("--tower-offset", type=float, default=0.25, help="--tower-place with --door: the robot stops this much (m) farther from the door than the tower will stand (middle of --tower-range)")
    ap.add_argument("--tower-window", type=float, default=10.0, help="--tower-place: seconds between the placement prompts (a beep) while the tower is not in place")
    ap.add_argument("--no-audio", action="store_true", help="do not speak (rehearsal in a quiet room); the prompts are still logged")
    from sentry.config import load as load_cfg
    cfg_ = load_cfg()
    tp_, fd_ = cfg_["tower_place"], cfg_["find_door"]
    ap.set_defaults(tower_range=tuple(tp_["range_m"]), tower_bearing=tp_["bearing_deg"], tower_hold=tp_["hold_s"], tower_offset=tp_["offset_m"], tower_window=tp_["prompt_window_s"], area_exponent=fd_["area_exponent"])
    a = ap.parse_args()
    if not a.no_save_frames and not is_private(a.out):
        print('frames are NOT saved: --out %s is outside the gitignored data/' % a.out, flush=True)
        a.no_save_frames = True
    if a.find_door and a.stand_off is None and not a.centre_only:
        a.stand_off = fd_["stand_off_m"]
    answers_file = None
    if a.answers:                                         # validate BEFORE the robot starts: a bad file must not cost a physical trial
        from tools.tape_answers import load_answers_file
        try:
            answers_file = load_answers_file(a.answers)
        except ValueError as exc:
            raise SystemExit("ABORT: %s" % exc)
    a.dry_run = a.dry_run or a.no_robot
    if not 10 <= a.seconds <= 300:
        ap.error("seconds in [10, 300]")
    from tools.scan_boards import check_args
    check_args(a, dict(min_battery=(10.5, 13.0), stand_off=(1.5, 3.0), area_exponent=(1.0, 2.5), tower_hold=(0.1, 10.0), tower_window=(2.0, 60.0), tower_bearing=(1.0, 45.0), tower_offset=(0.0, 1.0)))
    if a.tower_place and not 0.05 <= a.tower_range[0] < a.tower_range[1] <= 1.0:
        ap.error("--tower-range MIN MAX must satisfy 0.05 <= MIN < MAX <= 1.0 m")
    if a.stand_off is not None and not a.find_door:
        ap.error("--stand-off is only used with --find-door")
    if a.centre_only and not a.find_door:
        ap.error("--centre-only is only used with --find-door")
    if a.find_door and a.no_robot:
        ap.error("--find-door needs the robot's camera: it cannot run with --no-robot")
    if not a.find_door and a.centre is None:
        ap.error("--centre is required (except with --find-door)")
    if a.find_door:
        if a.vantage is not None or a.door is not None:
            ap.error("--find-door replaces --vantage and --door")
        a.entrance = a.entrance or "data/entrance/class_door"
        if a.entrance in ("sim", "manual"):
            ap.error("--find-door needs an --entrance folder (the robot-eye detector)")
    else:
        a.entrance = a.entrance or "manual"
        if (a.vantage is None) == (a.door is None):
            ap.error("give exactly one of --vantage (manual sweet spot), --door (Phase 1 chain) and --find-door")
    if a.tower_place and a.vantage is not None:
        print("NOTE --tower-place with --vantage: the stop point is used as typed (give the ROBOT's stop, tower offset %.2f m behind the ESP32's sweet spot)" % a.tower_offset, flush=True)
    if a.door is not None and (a.box is None or not a.wall):
        ap.error("--door needs --box and at least one --wall (the declared room)")

    model, done = (WheelModel.from_session(a.motion_session) if a.motion_session else WheelModel()), threading.Event()
    cmd = {"v": 0.0, "w": 0.0, "t": time.time()}
    end = {"reason": None}
    r1 = {"held": True, "fail": 0}
    link = {"t": time.time(), "blocked": False}
    esp = {"in_view": False, "t": None, "frames": 0, "in_view_frames": 0, "inliers": 0}
    gate = None
    if a.tower_place:
        import numpy as np
        from sentry.perception.camera import CameraGeometry
        from sentry.perception.camera_pose import detect_corners
        from sentry.perception.tower_markers import MARKER_M, PlacementGate
        from tools.speed_trial import marker_range
        gate = PlacementGate(tuple(a.tower_range), a.tower_bearing, a.tower_hold)
        tgeom, s_ = CameraGeometry.from_files("calib/camera.json", a.tower_pose), MARKER_M / 2.0
        tobj = np.array([[-s_, s_, 0], [s_, s_, 0], [s_, -s_, 0], [-s_, -s_, 0]], np.float64)
    window = WindowedHandshake(a.hs_span, a.hs_frames, a.hs_frac)       # defaults 5 s / 6 answers / 70 %: measured live on 2026-10-30 (negative 3 % in view, 0 of 1337 ticks; positive verified 8.4 s after the prompt)
    threads, ssh, rx, volts0, volts1, password = [], None, None, None, None, None
    speaker = AudioPromptPlayer(sender=LocalSpeaker(backend=(lambda path: None) if a.no_audio else None))

    if a.handshake != "manual" and a.esp_ip == "auto":
        from sentry.net.discover import find_esp32
        a.esp_ip = find_esp32()
        if a.esp_ip is None:
            raise SystemExit("no ESP32 found on this network (is it powered and on the hotspot? give --esp-ip)")
        print("ESP32 found at %s" % a.esp_ip, flush=True)
    detector = None if a.handshake == "manual" else make_handshake(a.handshake, a.handshake_from_robot)
    hs_robot = {"on": bool(a.handshake_from_robot and detector is not None), "ready": False, "frame": None, "view": None}
    sm = StateMachine()                                                  # StateMachineConfig.from_toml(): config.toml [thresholds] + [state_machine]
    pose_now = {"p": (0.0, 0.0, 0.0)}
    fixer, fixed = None, {"m": None, "servo": None}

    def servo_obs():
        s = fixed["servo"]
        return (s[1], s[2]) if s is not None and time.time() - s[0] < 0.6 else None
    servo_tr, servo_log, frames_buf = None, [], []
    esp_frames = []
    hs_log, frame_log, fix_n = [], [], {"calls": 0, "hits": 0}      # every handshake answer (t, in_view, inliers), every robot frame (t_wall, seq, t_cap), MarkerFix calls and non-None results
    if a.servo_marker is not None:
        from sentry.nav.localization import LocalizationTracker
        servo_tr = LocalizationTracker(motion_calib=None, camera_calib="calib/camera.json", max_marker_distance_m=1e6)
    if a.anchors:
        from sentry.nav.marker_fix import MarkerFix
        fixer = MarkerFix(a.anchors, max_range_m=a.fix_range)
    manual = {"until": 0.0}
    grid = entrance_det = None
    if a.find_door:
        from sentry.app.find_door_runner import FindDoorRunner
        from sentry.app.phase1_runner import Phase1Settings
        from sentry.perception.entrance import Camera, EntranceDetector
        from tools.approach_door import reference_scale
        fd_ref = reference_scale(a.entrance)
        if a.stand_off is not None and fd_ref is None:
            raise SystemExit("ABORT: --stand-off needs ref_range_m in %s/entrance.json (the one-time enrolment scale)" % a.entrance)
        runner = FindDoorRunner(sm, speaker, ref=fd_ref, stand_off_m=a.stand_off, exponent=a.area_exponent, aim_deg=a.aim_deg)
        entrance_det = EntranceDetector.load(a.entrance, camera=Camera.from_json("calib/camera.json"))
        print("entrance detector loaded from %s; the robot measures the door, centres on it%s, no coordinates" % (a.entrance, "" if a.stand_off is None else " and drives to a %.2f m stand-off" % a.stand_off), flush=True)
    elif a.door is not None:
        from sentry.config import load as load_config
        from sentry.nav.declared_room import declared_grid
        from sentry.nav.vantage import VantageSelector
        from sentry.app.phase1_runner import Phase1Runner, Phase1Settings
        cfg = load_config()
        off = a.tower_offset if a.tower_place else 0.0
        selector = VantageSelector(cfg["thresholds"]["entrance_min_m"] + a.distance_margin + off, cfg["thresholds"]["entrance_max_m"] - a.distance_margin + off,
                                   cfg["vantage"]["robot_radius_m"], cfg["vantage"]["boundary_weight"], cfg["vantage"]["distance_weight"])
        grid = declared_grid(a.box, a.wall, a.door)
        runner = Phase1Runner(sm, speaker, grid, selector, a.door, a.centre, settings=Phase1Settings(hold_s=a.scan_hold))
        if a.entrance not in ("sim", "manual"):
            from sentry.perception.entrance import Camera, EntranceDetector
            entrance_det = EntranceDetector.load(a.entrance, camera=Camera.from_json("calib/camera.json"))
            print("entrance detector loaded from %s" % a.entrance, flush=True)
    else:
        runner = DeployRunner(sm, speaker, vantage_xy=a.vantage, centre_xy=a.centre, settings=DeploySettings(),
                              servo=(lambda t: servo_obs()) if a.servo_marker is not None else None, servo_stop_m=a.servo_stop, servo_board_xy=a.servo_board, servo_margin_m=a.servo_margin)

    def entrance_feeder():
        """sim: the door counts as in view when the robot faces it (within 0.5 rad); manual: for 0.5 s after the key e. 20 Hz, like the robot's frames."""
        from sentry.perception.entrance import EntranceResult
        while not done.is_set():
            x, y, yaw = pose_now["p"]
            to_door = math.atan2(a.door[1] - y, a.door[0] - x)
            rel = math.atan2(math.sin(to_door - yaw), math.cos(to_door - yaw))
            seen = abs(rel) < 0.5 if a.entrance == "sim" else time.time() < manual["until"]
            runner.observe_entrance(EntranceResult(seen, 30, None, rel if seen else None, None), time.time())
            time.sleep(0.05)

    def esp_reader():
        import cv2
        import numpy as np
        from sentry.app.preview import PreviewWriter
        from tools.record_d2 import jpegs
        while not done.is_set():                              # the Tower's Wi-Fi drops and times out often (37 reconnects in 230 s on 2026-12-19): reconnect instead of ending the reader
            try:
                esp_stream()
                time.sleep(0.2)
            except Exception as exc:
                esp["error"] = repr(exc)
                esp["reconnects"] = esp.get("reconnects", 0) + 1
                time.sleep(0.5)

    def esp_stream():
        import cv2
        import numpy as np
        from sentry.app.preview import PreviewWriter
        from tools.record_d2 import jpegs
        prev = PreviewWriter(a.preview_esp) if a.preview_esp else None
        t_say = 0.0
        if True:
            for jpg in jpegs("http://%s:81/stream" % a.esp_ip):
                if done.is_set():
                    return
                frame = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    continue
                if prev is not None:
                    prev.maybe(frame)
                if hs_robot["on"] and not hs_robot["ready"]:
                    continue                                   # no reference yet: the robot has not reached the stand-off
                res = detector.detect(frame)
                now = time.time()
                if now - t_say >= 1.0:
                    t_say = now
                    print("TOWERVIEW inliers=%d need=%d door_in_view=%s" % (int(res.inliers), a.hs_min_inliers, "YES" if res.in_view else "NO"), flush=True)
                if len(esp_frames) < 600 and esp["frames"] % 2 == 0:
                    esp_frames.append((now, jpg))                 # the tower's own view, for the angle needed to see people entering (local only, like every frame)
                window.add(now, res.in_view)
                esp.update(in_view=window.in_view(now), t=now, inliers=int(res.inliers), single_frame=bool(res.in_view))
                esp["frames"] += 1
                esp["in_view_frames"] += int(res.in_view)
                hs_log.append((round(now, 3), int(res.in_view), int(res.inliers)))

    obs_det = explorer = None
    if not a.no_robot:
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
        print("battery %.2f V" % volts0)
        if volts0 < a.min_battery:
            raise SystemExit("ABORT: battery %.2f V < %.1f V: charge first" % (volts0, a.min_battery))
        control_port = load()["net"]["control_port"]
        rx = ZMQReceiver(ip=a.ip)
        rx.start()
        obs_det = explorer = None
        if a.camera_pose:
            from sentry.perception.obstacle import ObstacleDetector
            obs_det = ObstacleDetector.from_config(camera_pose_path=a.camera_pose, floor_type=a.floor)
            explorer = Explorer(ExploreSettings(), obs_det.geometry.size)
            first = None                                                       # warm-up: the first inference loads the model and takes seconds; inside the control loop it
            for _ in range(40):                                                # tripped the 0.5 s frame-stale stop 3 s into every run (found 2026-11-11, dry runs t2c_dry_1/2)
                first = rx.read(timeout=1.0)
                if first is not None:
                    break
            if first is not None:
                print("warming up the obstacle detector...", flush=True)
                for k in range(3):
                    obs_det(first.frame_bgr, time.time() + k * 0.1, mode="explore", floor_type=a.floor)
        else:
            print("NO OBSTACLE CHECK (no --camera-pose): the floor must be cleared and you must hold R1", flush=True)

        def sender():
            s = UDPSender(a.ip, control_port, 30) if not a.dry_run else None
            try:
                while not done.is_set():
                    if s is not None:
                        v, w = fresh_command(cmd["v"], cmd["w"], cmd["t"], time.time())
                        s.send(v, w)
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
                if (not r1["held"]) and end["reason"] is None:
                    end["reason"] = "R1 released (e-stop latch present)"
                if r1["fail"] >= 2 and end["reason"] is None:
                    end["reason"] = "lost the SSH link to the robot (cannot see R1)"
                time.sleep(0.2)

        def frames():
            while not done.is_set():
                f = rx.read(timeout=0.5)
                if f is None:
                    continue
                link["t"] = time.time()
                hs_robot["frame"] = f.frame_bgr
                frame_log.append((round(time.time(), 3), f.seq, f.t_cap))
                if not a.no_save_frames:
                    ok_, jpg = cv2.imencode(".jpg", f.frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok_:
                        frames_buf.append((time.time(), jpg.tobytes()))
                if gate is not None:
                    try:
                        found = [m for m in detect_corners(f.frame_bgr) if m[0] == 10][:1]
                        gate.update(time.time(), marker_range(tgeom, tobj, f.frame_bgr, found) if found else None)
                    except Exception as exc:
                        print("tower gate error: %r" % (exc,), flush=True)           # the gate stays closed; the other detectors keep running
                if servo_tr is not None:
                    for d in servo_tr.detect_markers(f.frame_bgr):
                        if d.marker_id == a.servo_marker:
                            fixed["servo"] = (time.time(), d.distance_m, d.bearing_rad)
                            servo_log.append((time.time(), d.distance_m, d.bearing_rad, cmd["v"], cmd["w"]))
                            break
                if fixer is not None:
                    try:
                        fix_n["calls"] += 1
                        got = fixer.measure(f.frame_bgr)
                        fix_n["hits"] += got is not None
                        fixed["m"] = got or fixed["m"]
                    except Exception as exc:
                        end["reason"] = end["reason"] or "marker fix error: %r" % exc
                if entrance_det is not None:
                    try:
                        runner.observe_entrance(entrance_det.detect(f.frame_bgr), time.time())
                    except Exception as exc:
                        end["reason"] = end["reason"] or "entrance detector error: %r" % exc
                if obs_det is not None:
                    try:
                        obs = obs_det(f.frame_bgr, time.time(), mode="explore", floor_type=a.floor)
                        link["blocked"] = explorer.blocking(obs)[0]
                        if grid is not None:                       # furniture the detector sees joins the declared map
                            from sentry.nav.gridmap import Pose2D
                            grid.update(Pose2D(*pose_now["p"]), obs.ground_points)
                    except Exception as exc:
                        end["reason"] = end["reason"] or "obstacle detector error: %r" % exc

        first = None
        for _ in range(40):
            first = rx.read(timeout=1.0)
            if first is not None:
                break
        if first is None:
            raise SystemExit("ABORT: no video frame from the robot")
        print("start checks passed: battery, frames", flush=True)
        if not a.dry_run:
            for _ in range(3):
                beep(1500, 300)
            print("HOLD R1 now (within %.0f s). Stop any time: release R1 or press q here." % a.wait, flush=True)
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
            print("R1 held: driving", flush=True)
        threads.extend([threading.Thread(target=sender), threading.Thread(target=watcher), threading.Thread(target=frames)])
    if detector is not None:
        threads.append(threading.Thread(target=esp_reader))
    if hs_robot["on"]:
        def robot_reference():
            while not done.is_set() and sm.state != State.WAIT_CAMERA:
                time.sleep(0.1)
            time.sleep(0.5)                                    # the robot has just stopped: let the frame settle
            if done.is_set() or hs_robot["frame"] is None:
                return
            hs_robot["view"] = enrol_from_robot(detector, hs_robot["frame"].copy(), a.handshake, a.hs_hfov, a.hs_pitch, a.hs_min_inliers)
            hs_robot["ready"] = True
        threads.append(threading.Thread(target=robot_reference))
    if gate is not None:
        def tower_prompt():
            while not done.is_set():
                if sm.state == State.WAIT_CAMERA and not gate.ok(time.time()):
                    print("PLACE THE TOWER %.2f-%.2f m in front of the robot, back marker toward it (now: %s)" % (a.tower_range[0], a.tower_range[1], gate.last and [round(gate.last[0], 2), round(gate.last[1], 1)]), flush=True)
                    if not a.no_audio:
                        beep(600, 300)
                    t_next = time.time() + a.tower_window
                    while time.time() < t_next and not done.is_set() and not gate.ok(time.time()):
                        time.sleep(0.2)
                        if gate.last is not None and int(time.time() * 5) % 5 == 0:      # about once a second: live readout for the operator window (12-19)
                            r_, b_ = gate.last
                            print("TOWER r=%.2f b=%+.1f window %.2f-%.2f +-%.0f %s" % (r_, b_, a.tower_range[0], a.tower_range[1], a.tower_bearing,
                                  "IN" if (a.tower_range[0] <= r_ <= a.tower_range[1] and abs(b_) <= a.tower_bearing) else "OUT"), flush=True)
                else:
                    time.sleep(0.2)
        threads.append(threading.Thread(target=tower_prompt))
    if a.door is not None and a.entrance in ("sim", "manual"):
        threads.append(threading.Thread(target=entrance_feeder))
    link["t"] = time.time() + LINK_GRACE_S      # the watchdog counts from now: link["t"] was set at start-up, before the models and the SSH link, so the first tick looked stale (found by the dry run on 2026-10-30)
    for th in threads:
        th.daemon = True
        th.start()

    # the 0.5 s video watchdog guards the OBSTACLE detector; without --camera-pose the robot's video steers nothing, and a weak Wi-Fi link (2.5-5 fps measured in the classroom on 2026-10-30)
    # would abort every run for nothing. The robot's own 0.3 s command watchdog, R1 and the e-stop poll still stop it.
    get_link = (lambda now: None) if a.no_robot else (lambda now: {"stale": obs_det is not None and not -(LINK_GRACE_S + 1.0) <= now - link["t"] <= LINK_STALE_S, "blocked": link["blocked"]})
    t_wall = time.time()
    try:
        def key():
            k = key_pressed()
            if k == "e":                                          # manual entrance: in view for 0.5 s
                manual["until"] = time.time() + 0.5
            return k
        base_flag = make_flag(esp, window, sm)
        rows, final, path = control_loop(runner, model, cmd, end, base_flag, get_link, a.seconds, gate=None if gate is None else gate.ok, key=key,
                                         pose_cb=lambda p: pose_now.__setitem__("p", p), get_fix=(lambda: fixed["m"]) if fixer is not None else ((lambda: None) if servo_tr is not None else None))
    finally:
        cmd.update(v=0.0, w=0.0, t=time.time())            # the sender then repeats zero; its close() sends a final stop
        time.sleep(0.4)
        done.set()
        if rx is not None:
            rx.close()
    if ssh is not None:
        from tools import jetbot_ssh
        from tools.jetbot_status import ina219_bus_volts
        try:
            volts1 = ina219_bus_volts(jetbot_ssh.sudo(ssh, "i2cget -y 1 0x41 0x02 w", password))
        except Exception:
            volts1 = None                                    # SSH lost during the run: end voltage unknown, the evidence below must still be saved
    time.sleep(1.2)
    beep(1000, 300)
    beep(1000, 300)
    print("ENDED: %s | %.1f s | DR path %.1f m | final DR pose (%.2f, %.2f, %.0f deg) | prompts %s" % (end["reason"], time.time() - t_wall, path, final[0], final[1], math.degrees(final[2]), runner.prompts), flush=True)

    answers = {}
    if answers_file is not None:
        answers = answers_file
    elif not a.dry_run and sys.stdin is not None and sys.stdin.isatty():
        for key, q in (("door_distance_m_tape", "Distance from the robot to the entrance door (m, tape): "), ("line_of_sight_clear", "Clear line of sight to the entrance (y/n): "),
                       ("near_boundary_or_furniture", "Adjacent wall or furniture within 1 m (y/n): "), ("furniture_distance_m_tape", "Distance to that wall or furniture (m, tape; blank if none): "),
                       ("offset_x_forward_m", "Tape offset from the sweet spot along x (forward from the START, m, + ahead): "), ("offset_y_left_m", "Tape offset along y (left of the START, m, + left): "),
                       ("collisions", "Collisions or touches (number): ")):
            try:
                answers[key] = input(q).strip()
            except (EOFError, KeyboardInterrupt, OSError):
                answers[key] = ""          # unanswered: the evidence below is still saved; add them with tools.tape_answers
    elif not a.dry_run:
        print("WARNING: the tape answers were NOT captured (no terminal, no --answers file). Add them now: python -m tools.tape_answers <run folder> --offset-x .. --offset-y ..", flush=True)
    out_dir = Path(a.out)
    run_dir = new_run_dir(out_dir, a.label)
    with open(run_dir / "log.csv", "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(("t", "x_m", "y_m", "yaw_rad", "cmd_v", "cmd_w", "state", "handshake_in_view"))
        wr.writerows(rows)
    vp = [p for _, name, p in runner.events if name == "VANTAGE_REACHED"]
    chosen = getattr(runner, "vantage", None)
    target = (chosen.x_m, chosen.y_m) if chosen is not None else a.vantage
    if grid is not None:
        grid.save(run_dir / "grid.npz")
    summary = {"mode": "find_door" if a.find_door else "declared_room" if a.door is not None else "manual_vantage", "found_pose": getattr(runner, "found_pose", None), "find_door_measures": getattr(runner, "measures", None), "door": a.door, "box": a.box, "walls": a.wall, "entrance_mode": a.entrance if (a.door is not None or a.find_door) else None,
               "chosen_vantage": None if chosen is None else {"x": round(float(chosen.x_m), 3), "y": round(float(chosen.y_m), 3), "door_distance_m": round(float(chosen.door_distance_m), 3),
                                                              "boundary_distance_m": round(float(chosen.boundary_distance_m), 3)},
               "phase1_notes": getattr(runner, "notes", []), "door_bearing_error_deg": getattr(runner, "door_bearing_error_deg", None),
               "label": a.label, "dry_run": a.dry_run, "no_robot": a.no_robot, "end_reason": end["reason"], "success": end["reason"] == "STANDBY reached",
               "vantage_target": target, "room_centre": a.centre, "dr_pose_at_vantage_reached": vp[0] if vp else None,
               "dr_error_at_vantage_m": round(math.hypot(vp[0][0] - target[0], vp[0][1] - target[1]), 3) if vp and target else None,
               "state_changes": runner.log, "events": [(round(t, 2), name) for t, name, _ in runner.events], "prompts": runner.prompts,
               "handshake": {"mode": a.handshake, "rule": {"span_s": a.hs_span, "min_frames": a.hs_frames, "fraction": a.hs_frac}, "frames": esp["frames"], "in_view_frames": esp["in_view_frames"], "last_inliers": esp["inliers"], "error": esp.get("error")},
               "marker_fixes": end.get("fixes"), "marker_fix_calls": fix_n["calls"], "marker_fix_results": fix_n["hits"], "servo_sightings": len(servo_log), "anchors": a.anchors, "dr_path_m": round(path, 2), "dr_final_pose": [round(v, 3) for v in final], "battery_v_start": volts0, "battery_v_end": volts1,
               "tower_place": None if gate is None else dict(gate.summary(), offset_m=a.tower_offset if a.door is not None else None, prompts_window_s=a.tower_window),
               "camera_pose_file": a.camera_pose, "obstacle_check": bool(a.camera_pose), "tape_answers": answers, "date": time.strftime("%Y-%m-%d %H:%M")}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1))
    for name, head, data in (("handshake.csv", ("t", "in_view", "inliers"), hs_log), ("frames.csv", ("t_wall", "seq", "t_cap"), frame_log)):
        if data:
            with open(run_dir / name, "w", newline="") as fh:
                w_ = csv.writer(fh)
                w_.writerow(head)
                w_.writerows(data)
    if esp_frames:
        (run_dir / "esp_frames").mkdir(exist_ok=True)
        for t_, jpg in esp_frames:
            (run_dir / "esp_frames" / ("%.3f.jpg" % t_)).write_bytes(jpg)
    if hs_robot["view"] is not None:
        import cv2
        cv2.imwrite(str(run_dir / "hs_robot_reference.jpg"), hs_robot["view"])      # the rendered ESP-like view that was the reference; the robot frame itself is in frames/
    if frames_buf:
        (run_dir / "frames").mkdir(exist_ok=True)
        for t_, jpg in frames_buf:
            (run_dir / "frames" / ("%.3f.jpg" % t_)).write_bytes(jpg)
        print("saved %d video frames" % len(frames_buf), flush=True)
    if servo_log:
        with open(run_dir / "servo.csv", "w", newline="") as fh:
            w_ = csv.writer(fh)
            w_.writerow(["t", "range_m", "bearing_rad", "cmd_v", "cmd_w"])
            w_.writerows([tuple(round(v, 4) for v in r) for r in servo_log])
    print("saved", run_dir)


if __name__ == "__main__":
    main()
