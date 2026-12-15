"""One window to run the whole 2026-12-15 session: task list, what is needed, the protocol with a countdown, the Sentry battery / e-stop strip, the 4 h clock
with block warnings, the result log, and (tools/session_runner.py) it LAUNCHES the steps itself: environment, pose file and password are configured
automatically, each step runs as a tracked subprocess (key-press tools in their own console window), and O auto-runs a whole task.
The e-stop is untouched: the Sentry still moves only while R1 is held (hold Start 1.5 s to arm on the gamepad); motion steps are refused without a Sentry link or
below 11.4 V; --no-estop is refused; K stops only processes this window started.

  python -m tools.session_ui [--ip auto] [--log data/session_1215/session_log.jsonl]
  python -m tools.session_ui --selftest                                                      (no window, no network)

Keys: 1-9 A-E H-J or Up/Down = task    Left/Right or Tab = step    G = start the task clock    L = launch this step now    O = auto-run the task from this step
      (a 10 s countdown before every motion or protocol step: get in position; W holds / resumes, L starts at once)    K = stop this step's process
      V = confirm a manual step (arm the e-stop, notepad)    Y = copy the command    P pass / F fail / N note (type, Enter saves, Esc cancels)    X skip    R clock    Q or Esc quit
A finished task is NOT passed by the window: it writes step_done / task_done records to the log; the reviewer (Claude) judges them and appends the verdict with tools.session_verdict (shown here within 2 s). P / F still override. The log is re-read at start (crash safe).
Step output: data/session_1215/logs/<task>_<step>.log. Plan and pass criteria: docs/Session Plan 2026-12-15.md.
"""
import argparse
import json
import os
import re
import subprocess
import tempfile
import textwrap
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from tools.sentry_ui import BLUE, GREEN, GREY, RED, WHITE, YELLOW, text
from tools.session_runner import Runner, resolve_pose, startup_checks
from tools.trial_ui import estop_state, phase_at, read_status

# ---- constants: one place to adjust when a tool's flag names change (agents A/B are renaming them in parallel) -------------------------------------------
DIR = "data/session_1215"                                    # gitignored: raw frames, faces and logs stay local
LOG = DIR + "/session_log.jsonl"
POSE_GLOB = "calib/camera_pose_tower_*.json"                 # newest = today's Tower registration (sentry_ui key T)
TOWER_URL = "{tower}"                                        # found by tools.session_runner.find_tower: an OV2640 Tower serves http://<ip>:81/stream itself (the IP changes), else the relay http://127.0.0.1:81/stream
FACE_ENROL = "--synthetic --face-model adaface_ir50 --hires"         # tools.enroll_door extras (face recipe)
FACE_MONITOR = "--face-model adaface_ir50 --synthetic-enrol --decision-frames 6 --inference-hz 10"   # tools.monitor_door extras
GALLERY_DIR = "data/galleries/body_1215"                     # <name>.npz body galleries (DQK, HNHL, KR already built 12-14); tools.build_body_gallery adds VOL
PARKED = DIR + "/gallery_parked"                             # a gallery moved out of GALLERY_DIR for the "distractor not enrolled" runs
VOL_FRAMES = DIR + "/vol_frames"                             # Tower frames of the volunteer for the gallery
LOCK_FLAGS = "--search --lost-end-s 30 --reid-similarity 0.65 --jump-gate --probe-top 0.45 --relative-score --enrolled-dir " + GALLERY_DIR   # tools.pursue_live lock recipe (agent B); --enrolled-dir implies --reid-gate
VOL = "VOL"                                                  # gallery name (file stem) of the volunteer
HUG_MARGIN = 1.5            # --stuck-margin: free driving scored 2.6-7.0 on 12-12 over noise 1.06, so noise + 1.5 = 2.56 stays just under the slowest free driving
BUDGET_MIN = 240            # 3 h 45 min of work + 15 min buffer
BLOCKS = [("SETUP", 0, 15), ("SOLO", 15, 45), ("DOOR", 45, 76), ("ROBOT", 76, 118), ("DEMO", 118, 146), ("SLACK", 146, 210), ("WRAP", 210, 225), ("BUFFER", 225, 240)]   # SLACK: dorm-group tasks only if time remains
WARN_LEFT_MIN = 5
BATT_OK, BATT_LIVE_MIN, BATT_STOP = 11.1, 11.4, 10.5
WL_DQK, WL_VOL, WL_BOTH = DIR + "/wl_dqk", DIR + "/wl_vol", DIR + "/wl_both"          # whitelist folders: <folder>/<person id>.npz
POSE_PAT = "{pose}"
OBST_FLOOR = "matte"        # --floor of the dorm obstacle tasks: glossy on a reflective floor; 12-12 classroom: neither resolved distances (see task E)


# ---- protocols (start_s, instruction, duration_s), same shape as tools.trial_ui.PROTOCOLS: every walking / trial duration is HALVED against the first draft ----------------
def seq(*parts):
    """Concatenate protocols, each one starting where the previous ended."""
    out, t = [], 0
    for p in parts:
        out += [(t + s, x, d) for s, x, d in p]
        t += p[-1][0] + p[-1][2]
    return out


def entries(n, who, jacket_after=None):
    """n door entries of 12 s: walk in (5), stand (3), leave (4). Same as the 5 Hz run, so only the rate differs. jacket_after: a 30 s jacket change after that entry."""
    parts = []
    for k in range(1, n + 1):
        tag = "%s ENTRY %d/%d: " % (who, k, n)
        parts.append([(0, tag + "WALK IN to 2 m from the Tower, face it", 5), (5, tag + "STAND 3 s, look at the Tower", 3), (8, tag + "LEAVE, out of view", 4)])
        if k == jacket_after:
            parts.append([(0, who + ": CHANGE JACKET now (a different colour), wait", 30)])
    return seq(*parts)


def trials(n, who, setup, act, back, t_setup=6, t_act=3, t_back=6):
    return seq(*[[(0, "TRIAL %d/%d  %s: %s" % (k, n, who, setup), t_setup), (t_setup, "TRIAL %d/%d  %s: %s" % (k, n, who, act), t_act),
                  (t_setup + t_act, "TRIAL %d/%d  %s: %s" % (k, n, who, back), t_back)] for k in range(1, n + 1)])


PROTO = {
    "enrol": [(0, "LOOK at the Tower lens from 2 m, follow its prompts", 15), (15, "Turn your head slowly LEFT then RIGHT", 15),
              (30, "Chin slightly UP then DOWN", 15), (45, "LOOK at the lens again, neutral face", 15)],
    "door_dqk": entries(8, "DQK", jacket_after=4),
    "door_stranger": entries(10, "VOLUNTEER"),
    "door_both": seq(entries(8, "VOLUNTEER"), entries(8, "DQK")),
    "lock45": [(0, "VOLUNTEER: STAND at 1.5 m, face the Sentry", 5), (5, "VOLUNTEER: WALK AWAY slowly, straight", 15), (20, "VOLUNTEER: STOP 3 s, then walk again", 10),
               (30, "VOLUNTEER: WALK a slow curve left, then right", 10), (40, "VOLUNTEER: step OUT of view 3 s, COME BACK", 5)],
    "cross45": [(0, "VOLUNTEER: WALK AWAY slowly.  DQK: stand still, R1 held", 8), (8, "VOLUNTEER: keep walking.  DQK: CROSS between Sentry and VOLUNTEER, twice", 17),
                (25, "VOLUNTEER: STOP 3 s, then walk.  DQK: stand still", 8), (33, "BOTH: WALK SIDE BY SIDE, then separate", 12)],
    "lunge6": trials(6, "VOLUNTEER", "STAND still at 1.5-2 m, facing the Sentry (wait until it stops)", "LUNGE NOW: one fast step, stop 0.5 m short", "BACK to the start, stand still"),
    "pulse4": seq([(0, "Tape arrow under the Sentry front. HOLD R1, nobody in front", 10)],
                  *[[(0, "PULSE %d/4: press e in the pursue window NOW" % k, 4), (4, "PULSE %d/4: release R1, measure heading + back move, note them" % k, 8)] for k in range(1, 5)]),
    "hug30": [(0, "Sentry 1.3 m from the padded wall, facing it. HOLD R1", 8), (8, "Head-on push: watch, call CONTACT, count seconds", 14), (22, "Did it back away? Note stuck yes/no. Release R1 at 30 s", 8)],
    "search40": [(0, "VOLUNTEER: WALK AWAY slowly, the Sentry follows", 8), (8, "VOLUNTEER: HIDE out of view (door or wall)", 10), (18, "Sentry searches: stay hidden", 10),
                 (28, "VOLUNTEER: STEP BACK INTO VIEW", 6), (34, "VOLUNTEER: WALK on slowly", 6)],
    "intruder": [(0, "VOLUNTEER: wait OUTSIDE the door, out of the Tower view", 15), (15, "VOLUNTEER: ENTER through the door, walk 3 m in", 15),
                 (30, "VOLUNTEER: WALK on, lead the Sentry", 20), (50, "VOLUNTEER: HIDE 5 s, then reappear", 10)],
}


# ---- tasks ---------------------------------------------------------------------------------------------------------------------------------------------------
@dataclass
class Step:
    label: str
    cmd: str = ""
    win: str = "A"                      # which PowerShell window: A main, B for key-press tools
    proto: str = None
    how: str = ""                       # what the people do in this step (shown under the selected step)
    status_clock: bool = False          # follow the run time t of data/pursuit/live_status.json (tools.pursue_live) instead of the G key


@dataclass
class Task:
    id: str
    block: str
    title: str
    minutes: int
    people: str
    hw: str
    wheels: str
    purpose: str
    passes: str
    fails: str
    steps: list = field(default_factory=list)
    needs: list = field(default_factory=list)      # task ids that must be finished (pass / fail / skipped) before this one can be started
    prio: str = "must"                             # must (door + volunteer, setup, wrap) / should (C5, C12: Sentry + floor, solo) / dorm (floor and furniture only: do them at the dorm; tomorrow only if time remains)


def _pur(label, extra, seconds, out="pursuit"):
    return "python -m tools.pursue_live --label %s --ip auto --camera-pose %s --seconds %d %s --out %s/%s" % (label, POSE_PAT, seconds, extra, DIR, out)


def _runs(prefix, name, n, extra, seconds, proto, status=True):
    return [Step("%s run %d/%d" % (name, k, n), _pur("%s_%d" % (prefix, k), extra, seconds), "B", proto, status) for k in range(1, n + 1)]


def _explore(prefix, name, n, seconds, extra=""):
    return [Step("%s run %d/%d" % (name, k, n), ("python -m tools.explore_live --label %s_%d --floor %s --camera-pose %s --seconds %d %s --out %s/explore" % (prefix, k, OBST_FLOOR, POSE_PAT, seconds, extra, DIR)).replace("  ", " "), "B")
            for k in range(1, n + 1)]


def _door(label, wl, proto, seconds):
    return Step(label, "python -m tools.monitor_door --url %s --whitelist %s --out-dir %s/door_%s --seconds %d --display --save-overlay --save-raw --diagnostics %s"
                % (TOWER_URL, wl, DIR, label.split()[0].lower(), seconds, FACE_MONITOR), "A", proto)


def _enrol(pid, out, label):
    return Step(label, "python -m tools.enroll_door --url %s --person-id %s --out-dir %s --seconds 90 --display %s" % (TOWER_URL, pid, out, FACE_ENROL), "A", "enrol")


RELAY = Step("Tower stream relay (leave it running; Tower needed)", "python -m tools.esp_mjpeg_relay")
ROOM = "DORM ROOM CHECK: a floor where obstacle distances resolve (floor check in task E), --floor %s, 0.6 m tiles marked with tape, a free 3 m path" % OBST_FLOOR
TASKS = [
    Task("1", "SETUP", "Setup: charge, link, Tower", 15, "DQK", "Sentry + Tower needed", "on the floor, not driven",
         "Battery >= 11.1 V (live tools refuse < 11.4 V), link up, today's Tower pitch for --camera-pose.",
         "tools.jetbot_status prints the voltage; calib/camera_pose_tower_<date>_<n>.json exists (4 faces).", "Charge and wait; Tower faces fail: re-seat the Tower 30 cm in front, one face at a time.",
         [Step("Battery, Wi-Fi, power mode", "python -m tools.jetbot_status auto"),
          Step("Tower pitch: press T, register 4 faces (Tower needed)", "python -m tools.sentry_ui --ip auto"),
          Step("Arm the e-stop: hold Start 1.5 s, then R1 to move (check the strip above says ARMED)")]),
    Task("2", "SOLO", "C5 uplink + min_pwm", 15, "DQK alone (volunteer travelling)", "Sentry needed", "uplink: not driven. min_pwm: ON a surface, pivots in place, 0.3 m clear, R1 held",
         "Issue #159 / ledger C5: p95 < 50 ms (12-10: 90.5 and 95.6 ms, NOT MET); min_pwm per wheel on the floor (12-10 table value 0.12 kept).",
         "Uplink: two 120 s runs per network (the issue wording: NOT halved), p95 and p50 written down; min_pwm: both wheels get a value (one repeat instead of two).",
         "Uplink still > 50 ms: report the figure. min_pwm ramp not clean: repeat once, keep 0.12 and say so.",
         [Step("uplink hotspot run 1 (120 s)", "python -m tools.log_latency --ip auto --seconds 120 --out %s/latency_hotspot_1.csv" % DIR),
          Step("uplink hotspot run 2 (120 s)", "python -m tools.log_latency --ip auto --seconds 120 --out %s/latency_hotspot_2.csv" % DIR),
          Step("uplink school Wi-Fi run 1 (ONLY if it is the demo network)", "python -m tools.log_latency --ip auto --seconds 120 --out %s/latency_school_1.csv" % DIR),
          Step("uplink school Wi-Fi run 2", "python -m tools.log_latency --ip auto --seconds 120 --out %s/latency_school_2.csv" % DIR),
          Step("min_pwm per wheel on the floor (1 repeat)", "python -m tools.min_pwm_probe --label mp_1215 --ip auto --repeats 1 --wheels-on-ground-ack", "B")], prio="should"),
    Task("3", "SOLO", "C12 e-pulse heading", 7, "DQK alone", "Sentry needed", "ON the floor, 1 m clear, tape arrow, R1 held",
         "Issue #166 / ledger C12: the live pulse turns 45 deg, the 11-28 record 72-90 deg; cause open (battery 11.5-11.7 V, floor, this robot).",
         "4 pulses: heading and back move per pulse (tape), battery V at start and end; compare with the min_pwm per-wheel result.",
         "Heading stays about 45 deg: write it as the measured value with the battery V. No code change today.",
         [Step("4 manual pulses (key e, own window)", "python -m tools.pursue_live --label e_1215 --ip auto --camera-pose %s --evade-only --seconds 70 --out %s/pursuit" % (POSE_PAT, DIR), "B", "pulse4")], prio="should"),
    Task("4", "DOOR", "Door: DQK 8 entries", 11, "DQK (the volunteer may still be arriving)", "Tower needed", "no Sentry",
         "Face recipe (adaface_ir50, synthetic enrolment, 6 decision frames) on the Tower: genuine accept rate and the jacket-change effect.",
         "8 entries logged (spec 8-10); accepts / rejects per entry in the monitor_door log; jacket change after entry 4.",
         "Face never found: check Tower height (face 2 m away, head and chest in view), relay running. All rejected: note it, do not change the threshold.",
         [RELAY, _enrol("P01", WL_DQK, "DQK enrol (90 s)"), _door("DQK entries (8, jacket change)", WL_DQK, "door_dqk", 240)]),
    Task("5", "DOOR", "Door: stranger 10 entries", 5, "DQK + volunteer (not enrolled)", "Tower needed", "no Sentry",
         "False-accept rate of an unenrolled stranger against the DQK whitelist.",
         "10 entries, 0 accepted as DQK (FAR 0/10).", "Any accept: note the entry number and keep the diagnostics folder for HNHL on Saturday.",
         [RELAY, _door("STRANGER entries (10)", WL_DQK, "door_stranger", 140)]),
    Task("6", "DOOR", "Door: volunteer enrol 8+8", 11, "DQK + volunteer", "Tower needed", "no Sentry",
         "Two identities: each person is the impostor for the other; a swap counts as an impostor accept.",
         "8 entries each, correct identity each time; swaps counted.", "Swaps: keep the folder, note who was taken for whom.",
         [RELAY, _enrol("P02", WL_VOL, "VOLUNTEER enrol (90 s)"),
          Step("Both whitelists in one folder (copy)", "New-Item -ItemType Directory -Force %s | Out-Null; Copy-Item %s/P01.npz, %s/P02.npz %s" % (WL_BOTH, WL_DQK, WL_VOL, WL_BOTH)),
          _door("BOTH entries (8 volunteer + 8 DQK)", WL_BOTH, "door_both", 220)]),
    Task("7", "DOOR", "Volunteer body gallery", 4, "volunteer at the door (20+ frames), DQK", "Tower needed", "no Sentry",
         "The lock recipe needs a body gallery of the volunteer (head and chest as the Tower sees it) in the enrolled folder; DQK, HNHL and KR are already there (built 12-14).",
         "%s/%s.npz exists (tools.build_body_gallery reports the count, 20 vectors)." % (GALLERY_DIR, VOL),
         "Fewer than 20 usable frames: grab again with the volunteer turning slowly 1.5-2.5 m from the Tower. The lock tasks stay blocked until this task is passed, failed or skipped.",
         [RELAY,
          Step("grab 30 Tower frames, volunteer stands at the door and turns slowly (Tower needed)",
               "python -c \"import cv2,time,pathlib; d=pathlib.Path('%s'); d.mkdir(parents=True,exist_ok=True); c=cv2.VideoCapture('%s'); [(cv2.imwrite(str(d/('%%03d.jpg'%%i),c.read()[1]), time.sleep(0.3))) for i in range(30)]\"" % (VOL_FRAMES, TOWER_URL)),
          Step("build the gallery", "python -m tools.build_body_gallery --frames %s --person %s --out %s --n 20" % (VOL_FRAMES, VOL, GALLERY_DIR))]),
    Task("8", "ROBOT", "Lock 45 s x 4", 13, "DQK holds R1 + volunteer walks", "Sentry needed", "ON the floor, 3 x 4 m clear, R1 held",
         "Issue #168 / ledger C3: identity switches per minute (12-10: 2.67, NOT MET against <= 1) with the new lock recipe. Runs halved to 45 s: pool the 4 runs (3 min) for the rate.",
         "4 x 45 s: pooled switches per minute from tools.reid_passes, target kept; speed cap 0.3. FLAG: a single 45 s run is too short for a per-minute rate.",
         "Wrong lock: leave R1 or stop; keep the run, write the second of the switch.",
         _runs("lock_1215", "LOCK", 4, "%s --enrolled-target %s" % (LOCK_FLAGS, VOL), 45, "lock45"), needs=["7"]),
    Task("9", "ROBOT", "Crossing 2 enrolled + 2 not", 17, "DQK walks holding the pad (R1), volunteer = target", "Sentry needed", "ON the floor, 3 x 4 m clear",
         "Does the lock keep the target when the crossing person is enrolled (DQK in the gallery folder) or not (DQK's file moved out and back)?",
         "4 x 45 s (runs 1-2 DQK enrolled, 3-4 not, two crossings per run); pooled switches per minute for each pair.", "Switch to DQK in an enrolled run: note it, it is a result.",
         _runs("cross_enr_1215", "CROSS DQK ENROLLED", 2, "%s --enrolled-target %s" % (LOCK_FLAGS, VOL), 45, "cross45")
         + [Step("DQK NOT enrolled: move DQK.npz out of the gallery folder", "New-Item -ItemType Directory -Force %s | Out-Null; Move-Item %s/DQK.npz %s/" % (PARKED, GALLERY_DIR, PARKED))]
         + _runs("cross_not_1215", "CROSS DQK NOT enrolled", 2, "%s --enrolled-target %s" % (LOCK_FLAGS, VOL), 45, "cross45")
         + [Step("put DQK.npz back (do not forget)", "Move-Item %s/DQK.npz %s/" % (PARKED, GALLERY_DIR))], needs=["7"]),
    Task("a", "ROBOT", "Padded lunge x 6", 12, "DQK holds R1, volunteer lunges with a foam pad", "Sentry needed", "ON the floor, padding on the Sentry front (issue #166), 3 x 3 m clear, no cables",
         "Issue #166 / ledger C12 + Strike: does the strike detector fire on a real lunge, and does the evade pulse (0.14 m back, 45 deg) follow? Offline it fired on 1/12 and 4/12, so no fire is a likely result.",
         "Per trial: auto STRIKE y/n, pulse executed y/n, Sentry moved back y/n, contact y/n (typed as a note). Reported as a first live number: the plan row needs 6/6 (recall >= 90 %); 5/6 = 83 % does not meet it.",
         "Contact with the camera or anything hard: stop the task at once. No fire in 6: note it, no tuning today (key e, the manual strike, still tests the pulse). The Sentry stops dead or the window shows an error: release R1, tell Claude.",
         [Step("1. Padding on, floor clear, foam pad ready (by hand)"),
          Step("2. Gamepad armed, battery checked (by hand)"),
          Step("3. Rehearse ONE lunge with the Sentry not running (by hand)"),
          Step("4. 6 lunge trials, 100 s (key e is the fallback, own window)", "python -m tools.pursue_live --label lunge_1215 --ip auto --camera-pose %s --evade --evade-pose --lost-end-s 30 --seconds 100 --out %s/pursuit" % (POSE_PAT, DIR), "B", "lunge6", True),
          Step("5. After the run: type the 6 trial results, check the Sentry (by hand)")]),
    Task("b", "DEMO", "Demo: search, re-acquire", 10, "DQK holds R1 + volunteer", "Sentry needed", "ON the floor, 3 x 4 m clear",
         "Issue #170 / ledger Search and re-acquire: footage of the Sentry losing the target, searching and re-locking.",
         "2 takes of 40 s with raw frames saved; note which re-acquired.", "No re-lock: keep the take, it is the limit to report.",
         _runs("search_1215", "SEARCH take", 2, "%s --enrolled-target %s" % (LOCK_FLAGS, VOL), 40, "search40"), needs=["7"]),
    Task("c", "DEMO", "Demo: full loop, intruder", 18, "DQK holds R1 + volunteer = intruder", "Tower + Sentry needed", "ON the floor, door 3 m away",
         "Issue #170 / ledger Full loop: find the door, STANDBY, the volunteer enters, pursuit (session_run chains them).",
         "One recorded loop: STANDBY reached, intruder followed; time of each stage in the note.", "Find-door fails (12-12: 4 of 5): repeat with --aim-deg checked once; keep the failed take.",
         [RELAY, Step("full loop: find-door then pursuit (key p after STANDBY; own window)", "python -m tools.session_run --label loop_1215 --camera-pose %s -- --handshake data/handshake/class_door_front --handshake-from-robot --tower-place --wait 120 --aim-deg -7 --out %s/deploy" % (POSE_PAT, DIR), "B", "intruder")]),
    # ---- DORM group: floor and furniture only (no door, no volunteer). Planned for the dorm; tomorrow only in the SLACK block if the clock allows ----------------------
    Task("d", "SLACK", "DORM C6 hug stuck test", 8, "DQK alone", "Sentry needed", "ON the floor, padded wall about 1.3 m ahead, R1 held. " + ROOM,
         "Issue #160 / ledger C6: 12-12 the stuck detector missed a head-on push (score 3.99-5.55 vs free driving 2.6-7.0) at margin 0.8. Needs only a padded wall.",
         "3 trials of 30 s (halved): stuck_events > 0 and backs away within 5 s; a miss is a result (record the push score and any false stuck).",
         "Larger margin may fire while driving freely: record the count, do not tune on the spot. Contact too hard: release R1.",
         [Step("hug trial %d/3 (--stuck-margin %.1f)" % (k, HUG_MARGIN), "python -m tools.explore_live --label hug_1215_%d --floor %s --camera-pose %s --box 3 --seconds 30 --stuck-margin %.1f --out %s/explore"
               % (k, OBST_FLOOR, POSE_PAT, HUG_MARGIN, DIR), "B", "hug30") for k in (1, 2, 3)], prio="dorm"),
    Task("e", "SLACK", "DORM C6 map vs tape + floor check", 20, "DQK alone", "Sentry needed", "ON the floor; " + ROOM,
         "Issue #160 / ledger C6 + C9 precondition. 12-12: on the glossy classroom floor every chair was 'reflection_unresolved' and matte distances were wrong, so this check decides whether C9 and the sweet-spot are possible there.",
         ">= 80 % of >= 20 obstacles within 0.20 m of an occupied cell (tool header). FLAG: 10-12 obstacles in this slot make it a PARTIAL number, not a pass.",
         "Floor check fails (abort at the start check, or a chair distance off the tape by > 0.3 m): mark FAIL, skip the next two dorm tasks, this is the limit to report.",
         [Step("write the tape file: one row per obstacle on the 0.6 m tiles, start pose = origin (layout of reports/DoanQuocKien/week-10/robot_day_1212/chairs_tape_1212.csv)", "notepad %s/obstacles_tape.csv" % DIR),
          Step("floor check: 2 chairs at 1.2 m and 2.4 m, no run, compare the printed distances with the tape",
               "python -m tools.explore_live --label floorchk_1215 --floor %s --camera-pose %s --seconds 20 --dry-run --out %s/explore" % (OBST_FLOOR, POSE_PAT, DIR), "B")]
         + _explore("map_1215", "MAP", 1, 90, "--carve-free")
         + [Step("map error against the tape (run folder is <label>_<n>: check the name)", "python -m tools.evaluate_map_tape --map %s/explore/map_1215_1_1/grid.npz --tape %s/obstacles_tape.csv --pose 0,0,0 --out %s/map_vs_tape_1215.json" % (DIR, DIR, DIR))], prio="dorm"),
    Task("h", "SLACK", "DORM sweet-spot 5 starts", 15, "DQK alone", "Sentry needed", "ON the floor, same furniture as the map task. " + ROOM,
         "Issue #160 / ledger Sweet-spot (5 of 5): needs a map with free space. 12-12: 0 of 2401 doors got a spot without --carve-free, and NO selector command line exists for a live grid yet.",
         "5 explore runs of 45 s from 5 different start spots with --carve-free; the selector is run offline at home on the 5 grids (a runner is missing: not scoreable on the day).",
         "Free-space carving gives walls that are not seen: keep the grids anyway.",
         _explore("sweet_1215", "SWEET start", 5, 45, "--carve-free"), needs=["e"], prio="dorm"),
    Task("i", "SLACK", "DORM C9 repulsion 3 x 90 s", 25, "DQK alone", "Sentry needed", "ON the floor, furniture at 0.6 m tile multiples, R1 held. " + ROOM,
         "Issue / ledger C9 and Obstacle repulsion (never run on the Sentry): exploration with repulsion 0.6 m, 0 collisions. D5 wire session: see the plan (tools.record_d5), not wired here. Only if the floor check passed.",
         "0 collisions in 3 x 90 s (the plan allows 3 x 90 s reported as 3 of 5, PARTIAL); collisions typed at the end of each run by the operator.",
         "A collision: stop, note it, do not repeat the run today.", _explore("rep_1215", "C9", 3, 90), needs=["e"], prio="dorm"),
    Task("j", "WRAP", "Wrap: battery, backup", 15, "DQK", "Sentry", "off",
         "Leave the Sentry charged and the data backed up; keep docs/JetBot Notes.md return checklist true.",
         "Battery logged, clean shutdown, data backed up, power mode 5 W.", "Battery < 10.5 V: charge before anything else.",
         [Step("Battery at the end", "python -m tools.jetbot_status auto"),
          Step("Back up the session data", "robocopy data\\session_1215 D:\\CS532\\classroom_1215_backup /E"),
          Step("Clean shutdown (wait for the lights, then cut power)", "python -c \"import os; from tools import jetbot_ssh as j; from sentry.net.discover import resolve; pw=os.environ['JETBOT_PASSWORD']; c=j.connect(resolve('auto'),'jetbot',pw); j.sudo(c,'shutdown -h now',pw)\"")]),
]
HOW = {
 "1": ["Press L. Reads battery, Wi-Fi and power mode over SSH in about 5 s. Need 11.4 V or more to drive. Nothing moves.",
       "Tower needed: put the Tower 30 cm in front of the Sentry camera. Press L, a window 'sentry' opens. Click it, press T, then show each of the 4 Tower faces to the camera one at a time until it registers (about 5 s each). Press Q when 4 faces are done. This writes calib/camera_pose_tower_<date>_<n>.json.",
       "On the gamepad hold Start for 1.5 s. The strip at the top must turn yellow ARMED. Then press V here to confirm. Do not press any other gamepad button: it is a hard stop and needs re-arming."],
 "2": ["Sentry stays still. Press L and do not touch the network for 120 s (no downloads, no video calls on the hotspot). Result: p50 and p95 uplink latency in ms; target p95 under 50 ms.",
       "Same as run 1, a second 120 s on the hotspot. Do not touch anything while it runs.",
       "Only if the school Wi-Fi is the demo network: connect the laptop and the Sentry to it first, then press L. Otherwise press X on this step or skip it.",
       "Second 120 s on the school Wi-Fi, same conditions.",
       "Sentry ON the floor, 0.3 m clear around it, wheels on a surface. A second window opens. Hold R1; it pivots one wheel at a time with a rising PWM and records the value where each wheel starts to turn. Release R1 at once if it goes anywhere. Takes about 1 min."],
 "3": ["Sentry ON the floor, 1 m clear, put a tape arrow on the floor along its heading. A second window opens. Press E in that window 4 times, about 5 s apart, while holding R1. After each pulse mark where the heading ends up and measure the turn angle against the tape (about 45 deg is the 12-12 value). Write the battery voltage at the start and end."],
 "4": ["Tower needed. Press L once and leave this window running for the whole door block (the Tower video goes through it). It reports OK after a few seconds.",
       "DQK stands 2 m from the Tower in front of the door, facing it, and follows the 5 prompts in the window (straight, left, right, straight, straight), about 90 s at most. Press G. This enrols DQK's face (P01).",
       "Press L then do 8 entries: walk in through the door toward the Tower, stand 3 s about 1.5 m away facing it, walk out and repeat. After entry 4 put on or take off a jacket. Stay about 240 s (the run ends itself). Each entry is accepted or rejected in the log; no key presses needed."],
 "5": ["Tower relay: press L if it is not running from task 4. It stays up.",
       "Volunteer (not enrolled) does 10 entries the same way as DQK entered: in through the door, stand 3 s facing the Tower, out, repeat. DQK stays out of view. Press L first. Target: 0 accepted as DQK."],
 "6": ["Tower relay: press L if it is not running.",
       "Volunteer stands 2 m from the Tower facing it and follows the 5 prompts (straight, left, right, straight, straight), about 90 s at most. Press G. This enrols the volunteer (P02).",
       "Press L. Copies both enrolments into one folder, takes a second. No people needed.",
       "Press L. Volunteer and DQK alternate: 8 entries each, in through the door, stand 3 s facing the Tower, out. A swap (volunteer taken for DQK or the reverse) counts as an error. About 220 s."],
 "7": ["Tower relay: press L if it is not running.",
       "Volunteer stands 1.5 to 2.5 m from the Tower and turns slowly through a full circle over 10 s while the Tower captures 30 frames (about 10 s). Press L, then turn. Head and chest must be in view.",
       "Press L. Builds the body gallery from those frames (needs 20 usable). Tasks 8, 9 and B stay blocked until this step has run."],
 "8": ["Sentry ON the floor, 3 x 4 m clear. Press L, a second window opens with a 10 s countdown (get in position). DQK holds R1 throughout. Volunteer walks in front of the Sentry as the target, slowly, turning corners, for 45 s; the window shows the protocol prompts. Do not let the Sentry hit anything: release R1 to stop. Repeat for the 4 runs."] * 4,
 "9": ["Sentry ON the floor, 3 x 4 m clear. DQK (enrolled) holds R1 and walks across the volunteer's path twice during the run. Volunteer is the target and keeps walking. 45 s.",
       "Same as run 1, a second crossing run, 45 s.",
       "Press L: moves DQK's gallery file out of the folder so DQK is a stranger to the Sentry. No people needed.",
       "DQK now not enrolled: same crossing as run 1, DQK crosses twice, 45 s.",
       "Same as the previous run, 45 s.",
       "Press L: puts DQK's file back. Do not skip this."],
 "a": ["Fit the foam on the Sentry front so nothing hard (screws, the camera board) is within 20 cm of the front edge, and keep the camera lens uncovered. Clear a 3 x 3 m floor: no cables, shoes or chairs. The volunteer takes a soft pad (cushion or foam block, held in both hands, never a hard object). Press V when it is all ready.",
       "DQK: hold Start 1.5 s until the strip at the top turns yellow ARMED. R1 is the dead-man: hold it to move, release it and the Sentry stops (any other button stops it too). Battery must be 11.4 V or more (the run refuses below) and the speed cap is 0.3 m/s. Put the Sentry on the floor facing the volunteer's start spot, 1.5 to 2 m away. Press V.",
       "Sentry NOT running (no R1, no run). Volunteer stands 2 m from the Sentry facing it, then makes ONE fast big step toward it with the pad held out in front, about half a metre in under half a second, and STOPS 0.5 m short of the pad edge. Step back and stand still. A slow walk will not fire the detector: it needs the body to grow in the picture within 0.1 s. Press V.",
       "Press L (a new window opens, models load about 12 s, then the Sentry arms; hold R1 from then on). The volunteer follows the on-screen prompts: 6 s STAND still at 1.5 to 2 m (the Sentry may creep to 1.2 m and stop: wait until it has stopped), 3 s LUNGE NOW (fast step, stop 0.5 m short), 6 s BACK and stand still. If the Sentry did NOT dodge, DQK presses  e  in the Sentry window at once (manual strike, counts as manual). Release R1 on any real contact.",
       "Press N and type one line in this form: T1 auto y, pulse y, back y, contact n ; T2 ... up to T6 (auto = the detector fired by itself, pulse = the Sentry executed the evade move, back = it moved backward, contact = the volunteer touched it; write manual for a trial where you pressed e). Then P if the run completed or F if it broke. Check the foam and the camera for knocks, release R1. I read strikes.json and the log of the run and compare with your lines."],
 "b": ["Sentry ON the floor, 3 x 4 m clear. DQK holds R1. Volunteer walks in front, then at the prompt hides behind a chair or door for 5 s and reappears. Watch whether the Sentry searches and re-locks. 40 s, 2 takes."] * 2,
 "c": ["Tower relay: press L if it is not running.",
       "Tower needed, Sentry ON the floor 3 m from the door. DQK holds R1. Press L; the window opens with the find-door. When the Sentry reaches STANDBY press P in that window. Volunteer enters as the intruder and the Sentry pursues. Note the time of each stage."],
 "d": ["Dorm. Padded wall about 1.3 m ahead of the Sentry. DQK holds R1; it drives toward the wall for 30 s. Does the stuck detector fire and back away within 5 s? Release R1 if the contact is hard."] * 3,
 "e": ["Write one row per obstacle (position on the 0.6 m tiles) into the file notepad opens, start pose at the origin. Save and close it.",
       "Put 2 chairs at 1.2 m and 2.4 m ahead. Nothing moves (dry run). Check the printed distances are within 0.3 m of the tape. If not, the floor check fails.",
       "Hold R1; the Sentry explores 90 s while mapping. 0.6 m tile furniture, 3 x 4 m clear.",
       "Press L: compares the map with the tape file. Target 80 % of at least 20 obstacles within 0.20 m."],
 "h": ["Dorm. Same furniture as the map task. Place the Sentry at a different start spot each run (5 spots). Hold R1; it explores 45 s and saves a grid. The selector is run later at home."] * 5,
 "i": ["Dorm. Furniture on the 0.6 m tiles, 3 x 4 m clear. DQK holds R1; the Sentry explores 90 s with obstacle repulsion. Count any collision and tell me at the end of the run; stop at once on a collision."] * 3,
 "j": ["Press L. Final battery reading; 10.5 V or below means charge before anything else.",
       "Press L. Copies data/session_1215 to D:\\CS532\\classroom_1215_backup.",
       "Press L. Clean shutdown of the Sentry. Wait for the lights to go out, then cut power."],
}
for _t in TASKS:
    for _s, _h in zip(_t.steps, HOW[_t.id]):
        _s.how = _h
TASK = {t.id: t for t in TASKS}
KEYS = "123456789abcdehij"                                   # task keys; the control keys are p f n y g r x q (never a task key)
CONTROL_KEYS = "pfnygrxqlokvwz"
PRIO_TAG = {"must": "MUST", "should": "SHOULD", "dorm": "DORM"}
PRIO_COL = {"must": GREEN, "should": YELLOW, "dorm": GREY}
PRIO_NOTE = {"must": "", "should": "drop 2nd", "dorm": "drop 1st"}


# ---- pure logic (tested) -----------------------------------------------------------------------------------------------------------------------------------
def block_status(elapsed_min):
    """(name, start, end, minutes_left, level) of the block running at elapsed_min; level ok / warn (<= 5 min left) / over (past the budget)."""
    for name, a, b in BLOCKS:
        if elapsed_min < b:
            left = b - elapsed_min
            return name, a, b, left, "warn" if left <= WARN_LEFT_MIN else "ok"
    return "OVER", BUDGET_MIN, BUDGET_MIN, BUDGET_MIN - elapsed_min, "over"


def block_end(block):
    return {n: b for n, _, b in BLOCKS}[block]


def is_late(task, state, elapsed_min):
    """A task still todo after its block ended (dorm tasks are never late: they are the ones to drop)."""
    return state == "todo" and task.prio != "dorm" and elapsed_min > block_end(task.block)


def drop_candidate(states, elapsed_min):
    """When the session is behind (a non-dorm task is late, or the 15 min buffer has started): the task to drop first = the first todo dorm task, else the first todo 'should'. None when on time."""
    todo = [t for t in TASKS if states[t.id]["state"] == "todo"]
    if not (elapsed_min >= BUDGET_MIN - 15 or any(is_late(t, "todo", elapsed_min) for t in todo)):
        return None
    for prio in ("dorm", "should"):
        for t in todo:
            if t.prio == prio:
                return t
    return None


def unmet(task, states):
    """ids in task.needs that are still todo or running."""
    return [n for n in task.needs if states[n]["state"] in ("todo", "running")]


def battery_label(v):
    if v is None:
        return "battery ?", GREY
    if v < BATT_STOP:
        return "%.2f V  STOP, CHARGE" % v, RED
    if v < BATT_OK:
        return "%.2f V  LOW (live tools refuse < %.1f)" % (v, BATT_LIVE_MIN), RED
    if v < BATT_LIVE_MIN:
        return "%.2f V  below the live-tool limit %.1f" % (v, BATT_LIVE_MIN), YELLOW
    return "%.2f V  OK" % v, GREEN


def newest_pose(root="."):
    files = sorted(Path(root).glob(POSE_GLOB), key=lambda p: p.stat().st_mtime)
    return files[-1].as_posix() if files else "<calib/camera_pose_tower_DATE_N.json: register the Tower first (task 1)>"


def command_text(step, pose):
    return step.cmd.replace(POSE_PAT, pose)


class Session:
    """Task states from the JSON-lines log. Events: session_start, start, result (pass / fail / skipped), note. The last event of a task wins; a crash loses nothing."""

    def __init__(self, path, now=time.time):
        self.path, self.now = Path(path), now
        self.t_start = None
        self.paused_s, self.pause_t = 0.0, None                              # time stopped with Z: not counted in the session clock
        self.state = {t.id: dict(state="todo", note="", start=None, bat=None) for t in TASKS}
        if self.path.exists():
            if not self.path.read_bytes().endswith(b"\n"):                     # crash in the middle of a line: close it so the next record is not glued to it
                with self.path.open("a", encoding="utf-8") as f:
                    f.write("\n")
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    self._apply(json.loads(line))
                except ValueError:
                    pass                                                   # a half-written last line after a crash
        if self.t_start is None:
            self._write(dict(event="session_start"))
            self.t_start = self.now()

    def _apply(self, r):
        if r["event"] == "pause":
            self.pause_t = r["t"]
            return
        if r["event"] == "resume":
            self.paused_s += r["t"] - (self.pause_t or r["t"])
            self.pause_t = None
            return
        if r["event"] == "session_start":
            self.t_start = self.t_start or r["t"]
            return
        s = self.state.get(r.get("task"))
        if s is None:
            return
        if r["event"] == "start":
            s.update(state="running", start=r["t"], bat=r.get("battery_v"))
        elif r["event"] == "result":
            s.update(state=r["outcome"], note=r.get("note") or s["note"], start=r.get("start_t"), bat=r.get("battery_start_v"))
        elif r["event"] == "note":
            s["note"] = r.get("note") or s["note"]

    def _write(self, rec):
        t = self.now()
        rec = dict(rec, t=round(t, 3), ts=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        return rec

    def start(self, tid, battery=None, step=None):
        if self.state[tid]["state"] == "running":
            return
        self._apply(self._write(dict(event="start", task=tid, step=step, battery_v=battery)))

    def finish(self, tid, outcome, note="", battery=None, step=None):
        assert outcome in ("pass", "fail", "skipped")
        s = self.state[tid]
        self._apply(self._write(dict(event="result", task=tid, outcome=outcome, note=note, step=step, start_t=s["start"], battery_start_v=s["bat"], battery_end_v=battery)))

    def event(self, **rec):
        """A record for the reviewer (step_done, task_done): written to the log, does not change a task state."""
        return self._write(rec)

    def reload(self):
        """Re-read the log so verdicts appended from outside (tools.session_verdict) show up in this window."""
        self.state = {t.id: dict(state="todo", note="", start=None, bat=None) for t in TASKS}
        self.paused_s, self.pause_t = 0.0, None                              # the pause events are replayed below: start from zero or they add up on every reload
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                self._apply(json.loads(line))
            except ValueError:
                pass

    def note(self, tid, note, step=None):
        self._apply(self._write(dict(event="note", task=tid, note=note, step=step)))

    def toggle_pause(self):
        self._apply(self._write(dict(event="resume" if self.pause_t else "pause")))

    def elapsed_min(self):
        now = self.pause_t if self.pause_t else self.now()
        return (now - self.t_start - self.paused_s) / 60.0


# ---- link strip (read-only SSH) ------------------------------------------------------------------------------------------------------------------------------
class Link(threading.Thread):
    """Reads the e-stop latch every 0.5 s and the battery every 10 s. .latch None = no link, .volts None = unknown. Sends nothing."""

    def __init__(self, ip):
        super().__init__(daemon=True)
        self.ip, self.latch, self.volts, self.stop, self.why = ip, None, None, False, "starting"
        self.lastlog = ""                                                 # last line of estop.log: ARM does not touch the latch file, only this log shows ARMED

    def run(self):
        pw = os.environ.get("JETBOT_PASSWORD")
        if not pw:
            self.why = "set JETBOT_PASSWORD"
            return
        from tools import jetbot_ssh
        from tools.jetbot_status import ina219_bus_volts
        client, ip, last_v = None, None, 0.0
        while not self.stop:
            try:
                if client is None:
                    from sentry.net.discover import resolve
                    ip = ip or resolve(self.ip)
                    client = jetbot_ssh.connect(ip, "jetbot", pw)
                _, o, _ = client.exec_command("cat /home/jetbot/sentry/ESTOP 2>/dev/null; echo \"[$?]\"; tail -n 1 /home/jetbot/sentry/estop.log", timeout=5)
                out = o.read().decode(errors="replace").strip()
                head, _, tail = out.partition("]\n")
                self.lastlog = tail.split(" ", 1)[-1].strip() if tail else ""
                self.latch = "" if head.endswith("[1") else head[:head.rfind("[")].strip()
                if time.time() - last_v > 10:
                    self.volts, last_v = ina219_bus_volts(jetbot_ssh.sudo(client, "i2cget -y 1 0x41 0x02 w", pw)), time.time()
                self.why = "ok"
            except (Exception, SystemExit) as e:                           # resolve() exits when the Sentry is not found: keep trying
                self.latch, client, self.why = None, None, str(e)[:60]
                time.sleep(2.0)
            time.sleep(0.5)


def copy_clipboard(s):
    try:
        subprocess.run(["clip"], input=s.encode("ascii", "replace"), check=True, timeout=5)
        return True
    except Exception:
        print(s, flush=True)                                                # no clipboard: the command is printed in this console instead
        return False


# ---- window ---------------------------------------------------------------------------------------------------------------------------------------------------
W, H = 1280, 720
STATE_COL = {"todo": GREY, "running": BLUE, "pass": GREEN, "fail": RED, "skipped": YELLOW}


def wrap(s, width, n):
    lines = textwrap.wrap(s, width) or [""]
    return lines[:n]


class UI:
    def __init__(self, session, link=None, pose=None, status="data/pursuit/live_status.json", runner=None):
        self.s, self.link, self.pose, self.status = session, link, pose or newest_pose(), status
        self.sel, self.step, self.t0, self.msg, self.input = 0, 0, None, "", None      # input = (outcome, buffer) while a note is typed
        self.run = runner if runner is not None else Runner()
        self.auto_msg = ""

    @property
    def task(self):
        return TASKS[self.sel]

    def volts(self):
        return self.link.volts if self.link else None

    def run_time(self, step):
        if step.status_clock:
            st = read_status(self.status)
            if st is not None and not st.get("ended"):
                return st["t"] or 0.0, True
        return (time.time() - self.t0 if self.t0 else None), False

    def select(self, i):
        self.sel, self.step, self.t0, self.input = i % len(TASKS), 0, None, None

    def key(self, k):
        """k: lower-case name from keyname(); returns False to quit."""
        t = self.task
        if self.input is not None:
            outcome, buf = self.input
            if k == "enter":
                self.record(outcome, buf)
                self.input = None
            elif k == "esc":
                self.input = None
            elif k == "bs":
                self.input = (outcome, buf[:-1])
            elif len(k) == 1:
                self.input = (outcome, buf + k)
            return True
        if k in ("q", "esc"):
            return False
        if k in KEYS:
            self.select(KEYS.index(k))
        elif k == "up":
            self.select(self.sel - 1)
        elif k == "down":
            self.select(self.sel + 1)
        elif k in ("right", "tab", "left"):
            self.step, self.t0 = (self.step + (-1 if k == "left" else 1)) % max(1, len(t.steps)), None
        elif k == "y":
            if t.steps and t.steps[self.step].cmd:
                ok = copy_clipboard(command_text(t.steps[self.step], self.pose))
                self.msg = "copied: paste it in PowerShell window %s" % t.steps[self.step].win if ok else "no clipboard: printed in the console"
        elif k == "g":
            if unmet(t, self.s.state):
                self.msg = "FIRST do task %s (it builds what this task needs; X skips it on purpose)" % ", ".join(unmet(t, self.s.state)).upper()
                return True
            if t.steps and t.steps[self.step].cmd and self.run.status(t.id, self.step, t.steps[self.step])[0] != "running":
                self.act("l")                                          # G on a step with a command STARTS it (no prompts without a recording)
            else:
                self.s.start(t.id, self.volts(), self.step)
                self.t0 = time.time()
        elif k == "r":
            self.t0 = time.time()
        elif k == "z":
            self.s.toggle_pause()
            self.msg = "CLOCK PAUSED (Z resumes)" if self.s.pause_t else "clock running"
        elif k in ("l", "o", "k", "v", "w"):
            self.act(k)
        elif k in ("p", "f", "n"):
            self.input = ({"p": "pass", "f": "fail", "n": "note"}[k], "")
        elif k == "x":
            self.record("skipped", "")
        return True

    def link_ok(self):
        return self.link is not None and self.link.latch is not None

    def act(self, k):
        """Execute: L launch the step now, O auto-run the task from this step, K stop the process this window started, V confirm a manual step, W hold / resume the auto-run."""
        t = self.task
        if not t.steps:
            return
        step, pose = t.steps[self.step], resolve_pose(self.pose)
        if k == "v":
            self.run.confirm(t.id, self.step)
            self.msg = "step %d confirmed" % (self.step + 1)
        elif k == "w":
            self.run.hold()
            self.msg = "auto-run hold toggled"
        elif k == "k":
            self.msg = self.run.stop(t.id, self.step)
        elif k in ("l", "o"):
            if unmet(t, self.s.state):
                self.msg = "FIRST do task %s" % ", ".join(unmet(t, self.s.state)).upper()
                return
            if "{pose}" in step.cmd and pose is None:
                self.msg = "no Tower pose file yet: run task 1 (sentry_ui key T)"
                return
            if self.s.state[t.id]["state"] != "running":
                self.s.start(t.id, self.volts(), self.step)
            if k == "l":
                self.msg = self.run.launch(t.id, self.step, step, step.cmd.replace("{pose}", pose or ""), self.volts(), self.link_ok()) if step.cmd else "manual step: do it, then V"
            else:
                self.run.start_auto(t.id, self.step)
                self.msg = "auto-run from step %d (W holds)" % (self.step + 1)
            self.t0 = time.time()
            self.loading = bool(t.steps[self.step].proto and self.run.h.get((t.id, self.step)) and not self.run.ready(t.id, self.step))

    def tick(self):
        for tid, k, rc, log in self.run.pop_finished():
            self.s.event(event="step_done", task=tid, step=k, label=TASK[tid].steps[k].label, rc=rc, log=log, battery_v=self.volts())
        while self.run.done_tasks:
            tid = self.run.done_tasks.pop(0)
            self.s.event(event="task_done", task=tid, title=TASK[tid].title, logs=["data/session_1215/logs/%s_%d.log" % (tid, k + 1) for k in range(len(TASK[tid].steps))],
                         battery_v=self.volts(), review="judge against: " + TASK[tid].passes)
        if getattr(self, "loading", False) and self.run.ready(self.task.id, self.step):
            self.loading, self.t0 = False, time.time()                 # the prompts start when the monitor records, not at launch
        if time.time() - getattr(self, "_rl", 0) > 2.0:
            self._rl = time.time()
            self.s.reload()
        m = self.run.tick(TASKS, resolve_pose(self.pose), self.volts(), self.link_ok())
        if m:
            self.auto_msg = m
        a = self.run.auto
        if a and a["task"] != self.task.id:
            self.select(KEYS.index(a["task"]))                       # follow the auto-run
        if a:
            self.step = min(a["idx"], len(self.task.steps) - 1)

    def record(self, outcome, note):
        t = self.task
        if outcome == "note":
            self.s.note(t.id, note, self.step)
            self.msg = "note saved"
        else:
            self.s.finish(t.id, outcome, note, self.volts(), self.step)
            self.msg = "%s saved" % outcome
            self.t0 = None

    def render(self):
        img = np.full((H, W, 3), 30, np.uint8)
        el = self.s.elapsed_min()
        name, a, b, left, level = block_status(el)
        col = {"ok": GREEN, "warn": YELLOW, "over": RED}[level]
        cv2.rectangle(img, (0, 0), (W, 46), (50, 50, 50), -1)
        if self.s.pause_t:
            cv2.rectangle(img, (0, 0), (W, 46), (30, 30, 120), -1)
            text(img, "CLOCK PAUSED: press Z to resume", (14, 32), 0.85, YELLOW, 2)
        else:
            text(img, "SESSION %d:%02d:%02d / 4:00" % (el // 60, el % 60, (el * 60) % 60), (14, 32), 0.85, col if level != "ok" else WHITE, 2)
        text(img, "block %s %d:%02d-%d:%02d   %s" % (name, a // 60, a % 60, b // 60, b % 60, ("%.0f min left" % left) if level != "over" else "OVER THE BUDGET"), (330, 32), 0.75, col, 2)
        bl, bc = battery_label(self.volts())
        text(img, "Sentry " + bl, (800, 32), 0.7, bc, 2)
        if self.link is not None and self.link.latch is not None:
            es, ec = estop_state(self.link.latch)
            if self.link.latch and self.link.lastlog.startswith("ARMED"):         # latched "startup" but armed since: R1 clears it
                es, ec = "ARMED: hold R1 to move (Sentry log: " + self.link.lastlog[:40] + ")", YELLOW
        else:
            es, ec = "Sentry OFFLINE (%s): the window still works" % (self.link.why if self.link else "no link"), YELLOW
        cv2.rectangle(img, (0, 46), (W, 84), (40, 40, 40), -1)
        text(img, es, (14, 74), 0.8, ec, 2)
        for i, t in enumerate(TASKS):                                      # task list
            y = 106 + 32 * i
            st = self.s.state[t.id]
            late = is_late(t, st["state"], el)
            if i == self.sel:
                cv2.rectangle(img, (0, y - 22), (400, y + 9), (70, 60, 40), -1)
            text(img, "%s" % t.id.upper(), (8, y), 0.65, WHITE, 2)
            text(img, t.title[:27], (38, y), 0.48, WHITE, 1)
            text(img, "LATE" if late else st["state"].upper(), (335, y), 0.48, YELLOW if late else STATE_COL[st["state"]], 2)
            text(img, "%s %dm   %s" % (t.block, t.minutes, PRIO_TAG[t.prio] + ("  " + PRIO_NOTE[t.prio] if PRIO_NOTE[t.prio] else "")), (38, y + 13), 0.35, PRIO_COL[t.prio], 1)
        drop = drop_candidate(self.s.state, el)
        if drop is not None:
            cv2.rectangle(img, (420, 88), (W, 108), (40, 40, 100), -1)
            text(img, "BEHIND: drop %s first -> %s (%s)" % (drop.id.upper(), drop.title, PRIO_TAG[drop.prio]), (426, 104), 0.5, WHITE, 1)
        t = self.task
        st = self.s.state[t.id]
        x = 420
        text(img, "%s  %s   [%s]" % (t.id.upper(), t.title, PRIO_TAG[t.prio]), (x, 134), 0.85, WHITE, 2)
        text(img, "PEOPLE: %s   |   %s   |   wheels: %s" % (t.people, t.hw, t.wheels), (x, 156), 0.42, YELLOW if "needed" in t.hw else WHITE, 1)
        for j, ln in enumerate(wrap("WHY: " + t.purpose, 118, 2)):
            text(img, ln, (x, 174 + 15 * j), 0.4, GREY, 1)
        if unmet(t, self.s.state):
            text(img, "FIRST: task %s (G blocked)" % ", ".join(unmet(t, self.s.state)).upper(), (x + 600, 156), 0.45, RED, 2)
        y = 214
        for k, sp in enumerate(t.steps):
            on = k == self.step
            rs, rt = self.run.status(t.id, k, sp)
            tag = {"idle": "", "running": "RUNNING " + rt, "ok": "OK " + rt, "fail": "FAIL " + rt, "manual": "MANUAL: " + rt, "gate": "GATE " + rt}[rs]
            text(img, "%s %d. %s%s" % (">" if on else " ", k + 1, sp.label[:70], ("   " + tag) if tag else ""), (x, y), 0.45,
                 {"running": BLUE, "ok": GREEN, "fail": RED, "gate": YELLOW, "manual": YELLOW}.get(rs, BLUE if on else WHITE), 1)
            y += 18
            if on:
                if not sp.cmd:
                    nxt, nc = ("DONE. Next step: press Right, or O to continue", GREEN) if rs == "ok" else ("PRESS  V  when you have done this by hand", YELLOW)
                elif rs == "running":
                    nxt, nc = ("RUNNING. Wait for it (K stops it)%s" % ("; it opens its own window: use the keys named below" if sp.win == "B" else ""), BLUE)
                elif rs == "ok":
                    nxt, nc = ("DONE. Next step: press Right, or O to continue", GREEN)
                elif rs == "fail":
                    nxt, nc = ("FAILED. Press  L  to run it again, or tell Claude", RED)
                else:
                    nxt, nc = ("PRESS  L  to run this step%s" % (" (a new window opens)" if sp.win == "B" else ""), YELLOW)
                text(img, ">>> " + nxt, (x + 18, y), 0.55, nc, 2)
                y += 22
                for ln in wrap("DO: " + sp.how, 125, 4):
                    text(img, ln, (x + 18, y), 0.4, WHITE, 1)
                    y += 15
                if sp.cmd:
                    for ln in wrap(command_text(sp, self.pose), 125, 2):
                        text(img, ln, (x + 18, y), 0.34, (170, 220, 170), 1)
                        y += 13
        step = t.steps[self.step] if t.steps else None
        pr = PROTO.get(step.proto) if step and step.proto else None
        py = 430
        if pr:
            now, followed = self.run_time(step)
            if getattr(self, "loading", False):
                text(img, "LOADING the models (about 12 s): DO NOT walk yet", (x, py + 40), 0.8, RED, 2)
            elif now is None:
                text(img, "Press G or L: starts the step AND the prompts (%d s)" % (pr[-1][0] + pr[-1][2]), (x, py + 40), 0.8, YELLOW, 2)
            else:
                i, instr, left_s = phase_at(pr, now)
                if step.cmd and not followed and self.run.status(t.id, self.step, step)[0] != "running":
                    text(img, "NOT RECORDING: the step is not running. Press L", (x, py + 12), 0.8, RED, 2)
                for j, ln in enumerate(wrap(instr, 40, 3)):
                    text(img, ln, (x, py + 40 + 38 * j), 1.0, BLUE if i is not None else GREEN, 3)
                total = pr[-1][0] + pr[-1][2]
                text(img, "%4.0f s left in this step  |  run time %.0f s%s" % (left_s, now, "  (follows the run)" if followed else ""), (x, py + 160), 0.6, WHITE, 1)
                cv2.rectangle(img, (x, py + 172), (W - 20, py + 190), (70, 70, 70), -1)
                px = lambda s: x + int((W - 20 - x) * min(s, total) / total)
                cv2.rectangle(img, (px(now), py + 168), (px(now) + 3, py + 194), WHITE, -1)
                if i is not None:
                    cv2.rectangle(img, (px(pr[i][0]), py + 172), (px(pr[i][0] + pr[i][2]), py + 190), (200, 140, 60), 1)
        tl = self.run.tail(t.id, self.step) if t.steps else ""
        text(img, (self.auto_msg or "")[:95] + ("   | " + tl[:60] if tl else ""), (x, 622), 0.42, YELLOW, 1)
        text(img, "PASS: " + t.passes[:130], (x, 640), 0.4, GREEN, 1)
        text(img, "IF IT FAILS: " + t.fails[:125], (x, 658), 0.4, YELLOW, 1)
        cv2.rectangle(img, (0, 668), (W, H), (45, 45, 45), -1)
        if self.input is not None:
            text(img, "%s - note (Enter saves, Esc cancels): %s_" % (self.input[0].upper(), self.input[1]), (14, 700), 0.7, YELLOW, 2)
        else:
            text(img, "state %s %s  %s" % (st["state"].upper(), ("note: " + st["note"][:70]) if st["note"] else "", self.msg), (14, 686), 0.5, WHITE, 1)
            text(img, "1-9 A-E H-J task | Tab step | L launch O auto-run K stop V confirm W hold | Y copy G start | P pass F fail N note X skip | Q quit", (14, 708), 0.45, GREY, 1)
        return img


KEYMAP = {27: "esc", 13: "enter", 9: "tab", 8: "bs", 2490368: "up", 2621440: "down", 2424832: "left", 2555904: "right", 65362: "up", 65364: "down", 65361: "left", 65363: "right"}


def keyname(k):
    return KEYMAP.get(k) or (chr(k).lower() if 32 <= k < 127 else None)


def selftest():
    """No window, no network: tasks are consistent, every protocol runs, the log round-trips, one frame per task renders."""
    assert len(KEYS) == len(TASKS) == len(set(KEYS)) and not set(KEYS) & set(CONTROL_KEYS)
    for t in TASKS:
        assert all(TASK[n] in TASKS[:TASKS.index(t)] for n in t.needs), t.id                    # needs come earlier in the list
        for s in t.steps:
            assert s.how, (t.id, s.label)
            assert "--no-estop" not in s.cmd and "ESP32" not in s.label, s
            assert not re.search(r"\b\d+\.\d+\.\d+\.\d+\b", s.cmd.replace("127.0.0.1", "")), s.cmd              # never a hardcoded robot IP
            if "pursue_live" in s.cmd or "explore_live" in s.cmd:
                assert "--camera-pose" in s.cmd, s.cmd
            if s.proto:
                assert s.proto in PROTO, s.proto
    for name, p in PROTO.items():
        assert all(p[i][0] + p[i][2] == p[i + 1][0] for i in range(len(p) - 1)), name           # no gaps, no overlaps
    with tempfile.TemporaryDirectory() as d:
        s = Session(Path(d) / "log.jsonl")
        ui = UI(s, pose="calib/x.json")
        for k in ("g", "n", "a", "enter", "p", "enter"):
            ui.key(k)
        ui.key("2")
        ui.key("x")
        assert Session(Path(d) / "log.jsonl").state["1"]["state"] == "pass"
        for i in range(len(TASKS)):
            ui.select(i)
            assert ui.render().shape == (H, W, 3)
    print("selftest ok: %d tasks, %d protocols" % (len(TASKS), len(PROTO)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--log", default=LOG)
    ap.add_argument("--status", default="data/pursuit/live_status.json")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    link = Link(a.ip)
    link.start()
    ui = UI(Session(a.log), link, status=a.status)
    for ok, txt in startup_checks():
        print(("ok   " if ok else "WARN ") + txt, flush=True)
    print("window 'session' opened, log %s, pose %s (Q or Esc quits)" % (a.log, ui.pose), flush=True)
    while True:
        ui.tick()
        cv2.imshow("session", ui.render())
        k = keyname(cv2.waitKeyEx(50))
        if (k and not ui.key(k)) or cv2.getWindowProperty("session", cv2.WND_PROP_VISIBLE) < 1:
            break
    link.stop = True
    ui.run.close()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
