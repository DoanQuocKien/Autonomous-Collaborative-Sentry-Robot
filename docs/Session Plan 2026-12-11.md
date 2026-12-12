# Classroom session Friday 2026-12-11 (DQK, HNHL, KR; floor available; assumed 150 min, adjust to the real slot)

Written 2026-12-10 from `docs/Task Status.md`, `docs/Implementation Plan.md`, issues #158-#161 and a data audit (Opus agent, 2026-12-10: what is already recorded on disk). Ranked by importance to the final demo, tasks that need all three people first. Left out: anything done (edge load with a person in view, C2, C5, min_pwm, face threshold), abandoned (C7 pursuit runs, outside volunteers), same robot and camera (no recalibration, no new setup), or needing code or design first (search and the two-intruder loop have no runner, path following and 360 deg scan #158 have no tool, door head-and-chest model, strike rule variants, wire recall).

## Read first: prerequisite tonight (DQK decision)
Task 1 runs `tools.pursue_live --evade` with the automatic `LungeDetector` (KR's PR #162). That code is on `main`; DQK's branch `DoanQuocKien/w10-audit-fixes` (PR #164, stacked on PR #152) is behind `main`. A trial merge of `main` into it conflicts in 5 files (`sentry/app/phase2_pipeline.py`, `sentry/app/phase3_runner.py`, `tools/pursue_live.py`, `tests/test_phase3_runner.py`, `tests/test_target_queue.py`). The robot already runs the new code of #164 (session id, watchdog log, deployed 2026-12-10). Options:
- **A (recommended):** resolve the 5 conflicts tonight (merge `main` into the branch, run the full suite), push, ask HNHL to re-review #152/#164. Tomorrow every laptop runs one branch with strike, coverage and map-vs-tape (`tools.evaluate_map_tape`) and the session id.
- **B:** run tomorrow on `main` and skip the session id: needs a check that the robot's new `robot_udp.py` still accepts packets without it (untested).
- **C:** drop task 1 and run only tasks 2-5 on the current branch (the map-vs-tape script is on `main` only: copy the file).

Common to all robot tasks: `python -m tools.jetbot_status auto` first, stop below 10.5 V (12.40 V on 2026-12-10); e-stop armed with Start held 1.5 s, R1 held to move; speed cap 0.3; `--camera-pose calib/camera_pose_tower_1210_1.json` (newest pose, same mount, no new pose); record raw frames and per-frame logs (faces local only); the robot never runs without one person at the gamepad and the floor around it clear.

---

## Task 1. Live strike to evade with a padded lunge (all three, 30 min)
**Why it matters.** The strike-then-evade reaction is half of the demo's safety story, and the live loop (LungeDetector to STRIKE to EVADE, PR #162) has never run on the robot. Everything so far is offline: HNHL's 24 lunges on 11-27 with a static robot (`data/D4_lunges`), the evade pulse alone (11-23 wheels off, 11-28 floor, `data/pursuit/c12_floor_1128*`), and offline scores: area rule recall 1 of 12 (calibration) and 4 of 12 (test), 5.0 to 7.8 false triggers per 5 min against <= 1.

**Roles.** DQK: gamepad (Start, R1), laptop. HNHL: the lunger, with a foam pad (a cushion or sleeping mat held against the chest, no hard objects). KR: spotter at 2 m to the side (calls stop), logs trial numbers, watches the contact.

**Setup (5 min).** 3 x 3 m cleared floor, robot facing HNHL at 1.5 m, nobody else in view. First `python -m tools.pursue_live --label strike_1211 --camera-pose calib/camera_pose_tower_1210_1.json --evade --evade-pose --dry-run` for 20 s (no commands: confirms the detector sees HNHL and the frame rate is about 20 fps).

**Trials.**
1. **Lunges (10, about 12 min).** HNHL stands at 1.5 to 2.0 m, then lunges toward the robot with the pad, one lunge per 10 s, KR calls the trial number. DQK holds R1. For each trial the log records: STRIKE fired yes or no, frame-to-command latency, evade pulse executed (v = -1.0 scaled by the 0.3 cap, w = +/-0.8, 400 ms), robot displacement, pad contact yes or no.
2. **Walking without lunges (5 min).** HNHL walks back and forth in front of the robot at normal speed (no lunge). The number of STRIKE triggers is the false-trigger count per 5 min.
3. **Manual pulse check (3 trials).** Key `e` (manual STRIKE) on a still HNHL: confirms the pulse moves the robot back and away and that cooldown works.

**Pass criteria (plan 4.3 strike row).** Recall >= 90 % on lunges, <= 1 false trigger per 5 min of walking, latency <= 150 ms frame to command. **Expected:** the offline rule will miss (recall 8-33 %). A miss is a result, not a failed session: it gives the first live number and decides whether to use the shoulder-width keypoint variant (`--evade-pose`, see `week-10` strike rule variants). If pad contact happens, stop and review the evade direction before continuing.

**Output.** `data/pursuit/strike_1211_<n>/` (log.csv, summary.json, frames), plus KR's trial sheet (CSV: trial, fired, latency, contact). Ledger rows to update: Strike detection, Evasion trials with a person, C12.

**Decision for DQK.** Run it (needs option A or B above) or skip it. Cost: 30 min of all three people; the lunge recall is already known to be poor offline.

---

## Task 2. D3 re-ID following run with the missing pair HNHL + KR (all three, 20 min)
**What exists.** D3 in the plan means a JetBot following one or two people (walk, stop, occlude, cross). It was never recorded as a robot run. Stand-ins: D4 11-27 (DQK + HNHL crossing, 3.0 min, 0 switches), D6 11-28 (DQK + KR, 2 outfits, 90 s of crossings, 0 switches), D3b 12-05 (HNHL + KR crossing, 60 s, **robot static**, lock replay: 0 switches per minute at threshold 0.70, KR 2 per minute at 0.50-0.65, circular oracle).
**What is missing.** The robot following the HNHL + KR pair, 3 min, moving. That is the only way to see the lock keep the right person while the robot itself moves.

**Roles.** DQK: gamepad. HNHL and KR: the two walkers. HNHL is the target (largest person within 3.5 m at the first valid frame); KR is the distractor who crosses.

**Run.** `python -m tools.pursue_live --label d3_1211 --camera-pose calib/camera_pose_tower_1210_1.json --seconds 180 --search`. Sequence (3 min): 40 s HNHL walks away slowly in a straight line, robot follows; 40 s HNHL walks, KR crosses between robot and HNHL twice; 40 s HNHL stops 3 s (hold) then resumes; 40 s both walk side by side, then separate; 20 s KR leaves view and returns. KR does not wear the same top as HNHL (both wore black jackets on 12-05: change one).

**Pass criteria (plan).** ID switches <= 1 per minute in two-person scenes; re-lock after a crossing recorded. **Pursuit band is not a criterion** (C7 abandoned).
**Output.** `data/pursuit/d3_1211_<n>/`; replay with `python -m tools.reid_passes` for the per-minute switches. Ledger rows: C3, Tracking, C4.

**Decision for DQK.** The 3-min stand-ins and the 12-05 crossing already cover re-ID on recorded video; this run adds robot motion only. Keep (20 min) or cut. Cut first if time is short.

---

## Task 3. C6 leftovers: hug test, map against tape, sweet-spot 5 of 5 (DQK robot, KR tape and script, HNHL observer, 40 min)
**What exists.** Phase 1 ran on the robot on 12-02 (two full 92 s runs, about 16 m of dead-reckoned path, maps in `data/explore/c6_live_1202_*/grid.npz`). The stuck detector fired only in a dry run, never on a real hug. KR's `tools.evaluate_map_tape` exists on `main` and on this branch and has never produced an output. The sweet-spot was run 6 times on rooms declared from tape (2 strict), never on a map the robot built.

**3a. Stuck-detector hug test (10 min).** Drive `python -m tools.explore_live --label hug_1211 --floor glossy --camera-pose calib/camera_pose_tower_1210_1.json --seconds 60` toward a wall with the box limit relaxed (`--box 3`), HNHL ready at the wall. Three trials: head-on, 45 degrees, into a corner. Pass: the stuck detector fires and the robot backs away within 5 s each time (log field `stuck_events` > 0), no collision damage; the operator logs contact. This is a real hug: keep the speed cap at 0.3 and a foam pad on the wall.

**3b. Map against tape (15 min).** Place 20 tape-marked obstacles (chairs, boxes, plants: the detector's classes) around the arena. KR measures each (x, y) with the tape and writes `obstacles_tape.csv` (world metres, schema in the script header). DQK runs `python -m tools.explore_live --label map_1211 --floor glossy --camera-pose calib/camera_pose_tower_1210_1.json --seconds 180`, then `python -m tools.evaluate_map_tape --map data/explore/map_1211_<n>/grid.npz --tape obstacles_tape.csv --out reports/DoanQuocKien/week-10/map_vs_tape_1211.json`. Pass: >= 80 % of 20 obstacles have an occupied cell within 20 cm. **Expected:** dead-reckoning heading error is about +/-10 degrees per metre, so the map may fail; the result is the first measured number. Walls are not detected, only obstacles.

**3c. Sweet-spot on the built map (15 min).** On the map from 3b, run the sweet-spot selector (KR's tooling, `sentry/nav`) five times with the robot restarted from different spots. Pass: the chosen spot satisfies the 3 spec conditions in 5 of 5 runs (door 1.5-3.0 m, 1 m from furniture and walls, door in view). Plan decision 12-02: the map must come from what the robot sees, no taped declaration. **Status 2026-12-12: not runnable as written**: the selector found no valid spot for any of 2401 candidate doors on either saved real grid, because `explore_live` only writes obstacle endpoints (no free-space rays) and the free cells are 0.12 m discs under the path (start clearance 0.129 m < 0.15 m); a mapping change comes first, so 3c is dropped from the solo session.

**Output.** `data/explore/<label>_<n>/`, the map-vs-tape JSON, a sweet-spot table. Ledger rows: C6, Room map, Sweet-spot. Issue #160.

**Decision for DQK.** Do 3a only (10 min, cheap, clear result), or all three (40 min).

---

## Task 4. C8 handshake 10/10 and 10/10, then find-door (DQK, KR; HNHL optional; 30 min)
**What exists** (recounted by the audit from `results.json`): `class_door` 10-30 7/10 accepts and 9/10 rejects; `cafe_arch` 10-28 9/10 and 10/10; `class_door_low2` 11-11 10/10 and 10/10 but **marked preliminary** (accepts never moved, about 410 inliers; rejects reused from 10-30; sweep reused); `class_door_low3` 1/10 and 10/10 (cross-placement). `class_door_1114`, `_1116` and `_1120` hold ref and sweep only. Find-door: 1 success in 4 real runs on the old robot (target >= 3 of 5), nothing on the new robot. Ledger text "best 9/10 and 7/10" is wrong: it mixes two runs.

**Setup (5 min).** The ESP32 tower at its final position at the door, OV2640 board at the height it will be used (this is the placement that counts; the 11-11 pass used a low placement). Close every other reader of the MJPEG stream (one connection only).

**Run, all on the final placement (15 min).**
1. `python -m tools.handshake_test ref --name door_1211` (5 frames of the door view from about 2 m).
2. `python -m tools.handshake_test sweep --name door_1211` (25 s moving the camera around, door not in view).
3. `python -m tools.handshake_test trials --name door_1211` (20 segments of 5 s alternating FACE the door and TURN AWAY, beeps tell which). KR moves the camera; for the rejects point it at a look-alike (a second door, a window) at least twice.
4. `python -m tools.handshake_test eval --name door_1211`.
Pass: 10 of 10 accepts, 10 of 10 rejects, in one session, new reference, new sweep, trials never reused.

**Find-door, 3 to 5 runs (15 min).** `python -m tools.session_run --label fd_1211 --camera-pose calib/camera_pose_tower_1210_1.json -- --handshake data/handshake/class_door_low2 --tower-place --wait 120` (needs `ref_range_m` in `data/entrance/class_door/entrance.json`; the ArUco boards around the robot as in `tools.scan_boards`). Pass: at least 3 of 5 runs reach STANDBY with the door located. Use `--no-pursuit` to stop after the first stage.

**Output.** `data/handshake/door_1211/results.json`, `data/deploy/fd_1211_<n>/`. Ledger rows: C8, ESP32 handshake.

**Decision for DQK.** 20 min for the handshake (the plan's hard number), 15 more for find-door. A pass here also removes the "NOT MET" mark from the ESP32 handshake row.

---

## Task 5. C9 exploration with obstacle repulsion (DQK, HNHL, KR; 25 min)
**What exists.** Only the two 12-02 Phase 1 runs of about 92 s, collisions never logged (`collisions_reported_by_operator` null), no furniture setup. Wires: recall 0.000 (NOT MET, known miss, not part of this task).

**Setup (5 min).** Clear 3 x 3 m, 4 pieces of furniture the detector knows (chair, plant, box that counts as suitcase, table) placed by HNHL and KR; nobody stands in the arena (people are not obstacles to the detector).
**Run (5 x 3 min, 20 min with resets).** `python -m tools.explore_live --label rep_1211 --floor glossy --camera-pose calib/camera_pose_tower_1210_1.json --seconds 180` five times, furniture moved between runs. The operator tells the tool the collisions at the end of each run (`collisions_reported_by_operator`): a collision is any contact, not only damage. DQK holds R1; HNHL and KR each watch one side and call contact. Repulsion distance 0.6 m (config).
**Pass.** 0 collisions in 5 x 3 min. **Expected:** on the glossy floor most obstacles have no distance (issue #43), so the robot stops instead of detouring; stops are fine, contact is not.
**Output.** `data/explore/rep_1211_<n>/`; ledger rows: Obstacle repulsion, C9.

**Decision for DQK.** The slot may fit only 3 runs: report them as 3 of 5 and mark PARTIAL.

---

## Cut order (if the slot is short)
5, then 4's find-door, then 2, then 3b and 3c. Keep 1 (if option A or B), 3a and 4's handshake.

## Not classroom tasks yet (no tool or runner exists)
Search and re-acquire on the robot, the two-intruder full loop, path following and the 360 deg scan (#158). They need code first; a team session cannot run them.

## After the session (home)
Update `docs/Task Status.md` and tag the finished parts in `docs/Implementation Plan.md` (rows C3, C6, C8, C9, C12, Strike, Tracking, Room map, Sweet-spot, ESP32 handshake); comment on #159 (done 12-10: uplink and min_pwm) and #160. Re-run `tools.evaluate_face_roc` for the final face number.

## Outcome of the Thursday 2026-12-10 classroom session (DQK, HNHL, KR) and what moves to Saturday (solo)
- Task 1 strike (dry run, no pursuit): 0 STRIKE fires with the tracker box; CORRECTED by the offline study (`reports/DoanQuocKien/week-10/strike_rule_1211.md`): the cause is the Kalman-smoothed box, the trial sheet had 3 wrong rows, the walking run (8.6 fps) proves nothing on false triggers; `data/pursuit/strike_1211_lunge_1`, `_walk_1`. The manual `e` pulse check with the new robot code was not run.
- Camera pitch changes whenever the robot moves: tower pose `calib/camera_pose_tower_1210_1.json` (-9.86 deg) fixed a 0.49 m reading for a person at 1.8 m; re-register the tower in `tools.sentry_ui` after the robot moves.
- Task 2 D3 (90 s, HNHL + KR, robot following): 1 wrong lock (to KR at 66.7 s, side by side) and a recovery; `reports/DoanQuocKien/week-10/d3_1211`.
- Task 4 handshake: DONE by DQK decision (low2 + 0/444 false in-view offline); find-door not run.
- Saturday solo: find-door 3-5 runs, C9 exploration with repulsion (3 x 90 s or 5 x 3 min), map against tape (3b), hug test (3a), sweet-spot on the built map (3c), the `e` pulse check. None of these needs a teammate.
- Saturday solo, add: the 10-minute tilt ground-truth measurement (see the Live camera tilt row in `docs/Task Status.md`) and a strike recording at the live frame rate (>= 35 lunges, >= 18.5 min of walking with the robot pursuing).

## Today, Saturday 2026-12-12 (solo, DQK; verified by a second audit, not yet run)
Robot order (about 100 min): 1 `python -m tools.jetbot_status auto` (charge first; the live tools refuse below 11.4 V). 2 register the tower in `python -m tools.sentry_ui --ip auto` (key T) -> `calib/camera_pose_tower_1212_<n>.json`, used as the pose below (re-register after any move). 3 door range check: `python -m tools.deploy_live --label fdr_1212 --find-door --dry-run --seconds 30` with the robot 3.0 m from the door, compare with the tape (`ref_range_m` 1.96 is an old-robot enrolment). 4 find-door 3-5 runs: `python -m tools.session_run --label fd_1212 --camera-pose <pose> --no-pursuit -- --handshake data/handshake/class_door_low2 --tower-place --wait 120` (never latch R1). 5 `e` pulse check: `python -m tools.pursue_live --label e_1212 --camera-pose <pose> --evade-only --seconds 60`, press `e` while holding R1. 6 hug test (3a): `python -m tools.explore_live --label hug_1212 --floor glossy --camera-pose <pose> --box 3 --seconds 60`, three trials. 7 C9 repulsion, 5 x 180 s (or 3 x 90 s) with furniture at 0.6 m tile multiples, collisions typed at the end: `python -m tools.explore_live --label rep_1212 --floor glossy --camera-pose <pose> --seconds 180`; the same runs feed 3b. 8 `jetbot_status` again, 5 W mode, shutdown, charge, return checklist.
Optional: tilt ground truth (8 min). Dropped: 3c (above), D3 `--reid-gate` re-run (two people), strike recording (the rule fails offline in every variant; lunges need only `--dry-run`), C5 re-run, C15, C11, redeploy of `obstacle_layer.py`/`espcam.py` (only the edge fallback and bench import them).
At home after: `python -m tools.evaluate_map_tape --map data/explore/rep_1212_<n>/grid.npz --tape <csv: obstacle_id,label,tape_distance_m,lateral_offset_m> --pose 0,0,0 --out reports/DoanQuocKien/week-10/map_vs_tape_1212.json`.
