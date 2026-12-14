# Session Tuesday 2026-12-15 (DQK + one outside volunteer, Sentry + Tower, about 4 h)

Written 2026-12-14 from `docs/Task Status.md`, `docs/JetBot Notes.md` (return checklist), `reports/DoanQuocKien/week-10/robot_day_1212.md` and issues #159, #160, #166, #168, #170. The window `python -m tools.session_ui --ip auto` runs this plan (task list, commands to copy with Y, protocol countdowns, battery / e-stop strip, 4 h clock, result log `data/session_1215/session_log.jsonl`; it only watches, nothing is sent to the Sentry). Every constant that may change (flag names of the face and lock recipes, Tower URL, gallery folder, floor setting) sits in the constants block at the top of `tools/session_ui.py`; the same flags are used below.

**Volunteer:** one person, NOT enrolled anywhere, acts as the stranger, the second identity, the lock target, the lunger and the intruder. DQK is the only operator (gamepad, laptop).

## Rules for the whole session
- Battery: `python -m tools.jetbot_status auto` at the start, between long tests and at the end. >= 11.1 V OK, < 10.5 V stop and charge; live tools refuse < 11.4 V (12-12 ended at 11.38 V: charge the night before).
- The Sentry moves only while R1 is held (`jetson/estop.py`: hold Start 1.5 s to arm). Speed cap 0.3. Never `--no-estop`. Wheels-on-ground exceptions only where a task says so (min_pwm pivot, 0.3 m clear).
- Two PowerShell windows (conda env `sentry`, `$env:PYTHONPATH='.'`, `$env:PYTHONIOENCODING='utf-8'`, `JETBOT_PASSWORD` set): **A** for monitors, door tools and the status commands, **B** for the key-press tools (`pursue_live` key `e`, `explore_live`, `session_run` key `p`: they read the console key, a background shell cannot). The session window is a third window and only watches.
- Commands use `--ip auto` (the hotspot changes the IP). Raw frames and per-frame logs are recorded for every robot task (default under `data/`); faces stay local (`data/` is gitignored; never copy frames or faces into the repo).
- Announce before the step: the UI says "Tower needed" / "Sentry needed" on every task.
- Priorities (UI tags): **MUST** = setup, wrap and everything that needs the Tower door or the volunteer (door block, body gallery, lock runs, crossings, padded lunges, demo footage). **SHOULD** = C5 and C12 (Sentry + floor, no door, no volunteer: done while the volunteer travels). **DORM** = floor and furniture only (hug, map against tape, sweet-spot, C9): planned for the dorm session below. When the clock runs over, the UI header says "BEHIND: drop X first": DORM tasks go first, then SHOULD, never MUST.

## Time budget (3 h 45 min of work + 15 min buffer)
| Block | Start-end | People | Tasks (UI key) | Planned min |
| :-- | :-- | :-- | :-- | :-- |
| SETUP | 0:00-0:15 | DQK | 1 charge check, `jetbot_status`, link, Tower pitch (sentry_ui key T) | 15 |
| SOLO | 0:15-0:45 | DQK (volunteer travelling) | 2 C5 uplink + min_pwm (SHOULD), 3 C12 e-pulse heading (SHOULD) | 15 + 7 (8 spare) |
| DOOR | 0:45-1:16 | DQK + volunteer, Tower | 4 DQK enrol + 8 entries, 5 stranger 10 entries, 6 volunteer enrol + 8 + 8 entries, 7 body gallery | 11 + 5 + 11 + 4 |
| ROBOT | 1:16-1:58 | DQK + volunteer, Sentry | 8 lock 45 s x 4, 9 crossing 2 + 2, A padded lunge x 6 | 13 + 17 + 12 |
| DEMO | 1:58-2:26 | DQK + volunteer, Sentry (+ Tower) | B search and re-acquire, C full loop with the volunteer as intruder | 10 + 18 |
| SLACK | 2:26-3:30 | DQK alone | D, E, H, I = the DORM group, only if the floor check passes (see below) | up to 68 |
| WRAP | 3:30-3:45 | DQK | J battery, `jetbot_status`, backup, clean shutdown, return checklist | 15 |
| BUFFER | 3:45-4:00 | - | slack; the 5 h stretch is NOT recommended | 15 |

The volunteer stretch is one contiguous block (0:45-2:26, tasks 4-C): no-person tasks come first (1-3) and last (SLACK, WRAP). If the volunteer arrives early, start task 4 early (the DQK enrolment needs no volunteer and may be pulled into the SOLO block). If everything in the SLACK block is dropped, the session ends about 2:41 plus the wrap.

## What was reduced (every walking / trial duration halved; flags against the acceptance wording)
| Item | First draft | Now | Counts against the acceptance wording? |
| :-- | :-- | :-- | :-- |
| C5 uplink | 2 x 120 s per network | **unchanged**, 2 x 120 s | The issue #159 text says two 120 s runs per network: halving would not count. Hotspot always; school Wi-Fi only if it is the demo network. |
| min_pwm | 2 repeats | 1 repeat (`--repeats 1`) | Still one value per wheel; the surface bound is the same. |
| C12 e-pulse | 5 pulses | 4 pulses | Diagnosis, no number to meet. |
| Door entries | 18 s each, DQK 10 | 12 s each (5 s walk in, 3 s stand, 4 s leave), DQK 8 incl. one jacket change | Spec says 8-10 for DQK: met. A shorter walk-in gives fewer frames per entry: `--decision-frames 6` must still be reached, check the log. |
| Lock runs | 4 x 90 s | 4 x 45 s | Plan (C3): <= 1 identity switch per minute: a 45 s run is too short for a rate on its own, **report the pooled 3 min**. |
| Crossing | 4 x 90 s | 4 x 45 s, 2 crossings per run kept | Same: pooled per pair (2 enrolled, 2 not). |
| Padded lunges | 10 | 6 | Plan 4.3 strike row: recall >= 90 %: on 6 trials that is 6 of 6 (5 of 6 = 83 %). Report as a first live number, not as a pass of the row. |
| Search footage | 3 x 80 s | 2 x 40 s | Footage, no number. |
| Hug (dorm) | 3 x 60 s | 3 x 30 s | 3 trials kept; push begins about 6-8 s in. |
| Map against tape (dorm) | 20 obstacles, 180 s | 90 s run; fewer than 20 obstacles is a PARTIAL number | Tool header: >= 80 % of >= 20 obstacles. |
| Sweet-spot (dorm) | 5 of 5 | 5 starts of 45 s | 5 kept; scoring needs a selector runner that does not exist yet. |
| C9 (dorm) | 5 x 3 min | 3 x 90 s | 12-11 plan: 3 x 90 s is reported as PARTIAL. |

## Task details
Each task: purpose and ledger row, people, setup, commands (copy with Y in the UI), protocol, pass criteria and what is recorded, and the failure rule. Phases of a protocol run on a clock started with G (the lunge and lock runs follow the run time of `data/pursuit/live_status.json` instead).

### 1 Setup (SETUP, MUST, DQK, 15 min)
Needs: Sentry and Tower. Commands: `python -m tools.jetbot_status auto`; `python -m tools.sentry_ui --ip auto` (press T, register the 4 Tower faces; it writes `calib/camera_pose_tower_<date>_<n>.json`, the newest file is used by every `--camera-pose` in the UI). Arm the e-stop (hold Start 1.5 s; the strip says ARMED). Pass: voltage logged, pose file exists. Fails: charge and wait; Tower faces fail -> Tower 30 cm in front, one face at a time.

### 2 C5 uplink + min_pwm (SOLO, SHOULD, DQK alone, issue #159, ledger C5)
Sentry on the table, not driven for the uplink. Commands: `python -m tools.log_latency --ip auto --seconds 120 --out data/session_1215/latency_hotspot_<n>.csv` (n = 1, 2; same for `latency_school_<n>` only if the school Wi-Fi is the demo network); `python -m tools.min_pwm_probe --label mp_1215 --ip auto --repeats 1 --wheels-on-ground-ack` (window B: wheels on a surface, pivots in place, 0.3 m clear, e-stop armed, R1 held for each ramp). Pass: p95 and p50 per network written down (12-10: p95 90.5 and 95.6 ms, NOT MET against < 50 ms); min_pwm per wheel with floor and battery V (`calib/motion.json` only if both wheels are known; 12-10 table value 0.12 kept). If p95 is still > 50 ms report the figure; if a ramp is not clean repeat once and keep 0.12.

### 3 C12 e-pulse heading (SOLO, SHOULD, DQK alone, issue #166)
Floor, 1 m clear, a tape arrow under the Sentry front. Command (window B): `python -m tools.pursue_live --label e_1215 --ip auto --camera-pose <pose> --evade-only --seconds 70 --out data/session_1215/pursuit`; press `e` while R1 is held. Protocol `pulse4`: 4 pulses, each 4 s to press, 8 s to measure. Record per pulse: heading, back move of the front centre, battery V (12-12: 45 deg right and 0.13-0.14 m at 11.5-11.7 V; 11-28: 72-90 deg and 11-14.5 cm). Compare with the min_pwm per-wheel result of task 2 (an asymmetry would explain a lower heading). Fails: heading stays about 45 deg -> that is the finding, no code change today.

### 4 Door: DQK enrol + 8 entries (DOOR, MUST, Tower needed)
Relay running in window A: `python -m tools.esp_mjpeg_relay`. Enrol (face recipe, synthetic variants): `python -m tools.enroll_door --url http://127.0.0.1:81/stream --person-id P01 --out-dir data/session_1215/wl_dqk --seconds 120 --display --synthetic --face-model adaface_ir50`. Entries: `python -m tools.monitor_door --url http://127.0.0.1:81/stream --whitelist data/session_1215/wl_dqk --out-dir data/session_1215/door_dqk --seconds 150 --display --save-overlay --diagnostics --face-model adaface_ir50 --synthetic-enrol --decision-frames 6`. Protocol `door_dqk`: 8 entries, jacket change after entry 4 (a different colour). Pass: 8 entries logged, accepts per entry in the monitor_door log (no threshold change on the spot). Fails: face never found -> Tower height (head and chest, face 2 m away), relay; all rejected -> note and keep the diagnostics.

### 5 Door: volunteer as stranger, 10 entries (DOOR, MUST, Tower needed, volunteer NOT enrolled)
`python -m tools.monitor_door ... --whitelist data/session_1215/wl_dqk --out-dir data/session_1215/door_stranger --seconds 140 ...` (same recipe flags as task 4). Protocol `door_stranger`. Pass: 0 of 10 accepted as DQK (FAR 0/10). Any accept: note the entry number, keep the folder for HNHL on Saturday.

### 6 Door: volunteer enrolled as 2nd identity, 8 + 8 entries (DOOR, MUST, Tower needed)
Enrol: `python -m tools.enroll_door ... --person-id P02 --out-dir data/session_1215/wl_vol --seconds 120 --display --synthetic --face-model adaface_ir50`. Both identities in one folder: `New-Item -ItemType Directory -Force data/session_1215/wl_both | Out-Null; Copy-Item data/session_1215/wl_dqk/P01.npz, data/session_1215/wl_vol/P02.npz data/session_1215/wl_both`. Entries: `python -m tools.monitor_door ... --whitelist data/session_1215/wl_both --out-dir data/session_1215/door_both --seconds 220 ...`; protocol `door_both`: 8 volunteer entries then 8 DQK entries. Each person is the impostor for the other: a swap (taken for the other identity) counts as an impostor accept. Pass: right identity every time; swaps counted and noted.

### 7 Volunteer body gallery (DOOR, MUST, Tower needed)
The lock recipe compares against body galleries in `data/galleries/body_1215/` (DQK, HNHL, KR exist since 12-14). Volunteer stands at the door and turns slowly 1.5-2.5 m from the Tower. Commands: relay running; grab 30 frames (UI step 2, a one-line OpenCV capture of the relay stream into `data/session_1215/vol_frames`: unverified on the relay, if it fails use the frames folder written by a door run); `python -m tools.build_body_gallery --frames data/session_1215/vol_frames --person VOL --out data/galleries/body_1215 --n 20`. Pass: `VOL.npz` with 20 vectors. The lock tasks (8, 9, B) cannot be started in the UI until this task is passed, failed or skipped.

### 8 Lock runs 45 s x 4, volunteer = target (ROBOT, MUST, Sentry needed, issue #168, ledger C3)
Floor 3 x 4 m clear, volunteer 1.5 m in front, DQK holds R1 (no walking). Window B, runs 1-4: `python -m tools.pursue_live --label lock_1215_<n> --ip auto --camera-pose <pose> --seconds 45 --search --lost-end-s 30 --reid-similarity 0.65 --jump-gate --probe-top 0.45 --relative-score --enrolled-dir data/galleries/body_1215 --enrolled-target VOL --out data/session_1215/pursuit`. (`--enrolled-dir` implies the re-ID gate; `--jump-gate` is passed explicitly.) Protocol `lock45`: stand, walk away, stop 3 s, curve, out of view and back. Pass: pooled identity switches per minute over the 4 runs (`python -m tools.reid_passes`) <= 1, target kept (12-10: 2.67 per minute, NOT MET). Fails: a wrong lock -> release R1, keep the run, write the second of the switch.

### 9 Crossing 2 + 2 (ROBOT, MUST, Sentry needed, issue #168)
DQK walks while holding the pad (R1 held all the time), volunteer = target. Runs 1-2: gallery folder as it is (DQK enrolled). Then park DQK: `New-Item -ItemType Directory -Force data/session_1215/gallery_parked | Out-Null; Move-Item data/galleries/body_1215/DQK.npz data/session_1215/gallery_parked/`, runs 3-4 (DQK not enrolled), then **put it back**: `Move-Item data/session_1215/gallery_parked/DQK.npz data/galleries/body_1215/`. Run command as in task 8 with labels `cross_enr_1215_<n>` / `cross_not_1215_<n>`; protocol `cross45` (two crossings per run, side by side at the end). Pass: pooled switches per minute for each pair; a switch to DQK in an enrolled run is a result, not a failure of the session.

### A Padded lunge x 6 (ROBOT, MUST, Sentry needed, issue #166, ledger C12 / Strike)
Padding on the Sentry front (foam, nothing hard near the camera), 3 x 3 m clear, volunteer lunges with a foam pad. Window B: `python -m tools.pursue_live --label lunge_1215 --ip auto --camera-pose <pose> --evade --evade-pose --seconds 100 --out data/session_1215/pursuit`; protocol `lunge6` (6 trials of 15 s, follows the run time). Record per trial in the note: STRIKE fired y/n, pulse executed, Sentry moved back, contact y/n. Key `e` is the manual fallback. Pass: reported as the first live number (6/6 would be needed for 90 %); stop the task at any contact with the camera or anything hard. No fire in 6 is a result.

### B Demo: search and re-acquire (DEMO, MUST, Sentry needed, issue #170, ledger Search and re-acquire)
Two takes of 40 s with the lock command of task 8 (`--label search_1215_<n> --seconds 40`), protocol `search40` (walk away, hide, Sentry searches, step back into view). Raw frames saved by default. Pass: footage plus a note which take re-acquired. No re-lock: keep the take, it is the limit to report.

### C Demo: full loop, volunteer as intruder (DEMO, MUST, Tower + Sentry needed, issue #170, ledger Full loop / C14)
Relay running, Tower at the door, door about 3 m from the Sentry. Window B: `python -m tools.session_run --label loop_1215 --camera-pose <pose> -- --handshake data/handshake/class_door_front --handshake-from-robot --tower-place --wait 120 --aim-deg -7 --out data/session_1215/deploy` (12-12 command; `--aim-deg -7` was for that door, check the sign once). After STANDBY press `p` for the pursuit; start the `intruder` protocol with G when STANDBY is reached (outside, enter, lead the Sentry, hide 5 s). Pass: one recorded loop with STANDBY reached and the intruder followed; time of each stage in the note. Find-door failed 1 of 5 on 12-12: repeat once and keep the failed take.

### J Wrap (WRAP, MUST, DQK, 15 min)
`python -m tools.jetbot_status auto`; `robocopy data\session_1215 D:\CS532\classroom_1215_backup /E` (also back up `data\galleries\body_1215`); clean shutdown (`sudo shutdown -h now` over SSH through `tools.jetbot_ssh`, UI step 3; wait for the lights). Power mode 5 W; check the return checklist in `docs/JetBot Notes.md` and add any file or setting changed today (nothing is installed on the Sentry by this plan).

## Dorm session (no door, no volunteer): D, E, H, I
These need only the floor, furniture and a wall, so they are planned for the user's dorm (similar flooring and furniture). They stay in the UI as the DORM group (block SLACK) and are done tomorrow only if the clock allows and the floor check passes; they are the first to be dropped.
**Room conditions to check there:** (1) a floor where obstacle distances resolve: on the 12-12 classroom floor (glossy) every chair was `reflection_unresolved` and `--floor matte` gave 1.65 m for a chair at least 2.2 m away, so C9 could not start. Test: 2 chairs at 1.2 m and 2.4 m, `python -m tools.explore_live --label floorchk_1215 --floor <setting> --camera-pose <pose> --seconds 20 --dry-run` (task E step 2); it must not abort at the start check ("an obstacle is within 0.80 m") and the printed distances must match the tape within about 0.3 m. (2) The `--floor` setting (constant `OBST_FLOOR` in `tools/session_ui.py`, default `matte`): `glossy` on a reflective floor, `matte` on carpet or a dull floor; pick the one that passes the check, never `unknown` (every obstacle unresolved). (3) Tape on the floor: a 0.6 m tile grid, obstacles at tile multiples, start pose = origin (tape file layout: `reports/DoanQuocKien/week-10/robot_day_1212/chairs_tape_1212.csv`). (4) A free 3 m path (`--box 3` for the hug test, explore box 1.5 m half-width default for the others) and a padded wall about 1.3 m ahead for the hug test.
- **D C6 hug stuck test** (issue #160): `python -m tools.explore_live --label hug_1215_<n> --floor glossy --camera-pose <pose> --box 3 --seconds 30 --stuck-margin 1.5 --out data/session_1215/explore`, 3 trials, protocol `hug30`. Margin 1.5 keeps the threshold (noise 1.06 + 1.5 = 2.56) just under the slowest free driving score (2.6) of 12-12; the push scored 3.99-5.55, so a miss is expected and is a result (record the push score and any false stuck). Needs only a padded wall: the one dorm task that may run in the classroom tomorrow.
- **E C6 map against tape + floor check**: write `data/session_1215/obstacles_tape.csv`, floor check, `python -m tools.explore_live --label map_1215_1 ...` (90 s, `--carve-free`), then `python -m tools.evaluate_map_tape --map data/session_1215/explore/map_1215_1_1/grid.npz --tape data/session_1215/obstacles_tape.csv --pose 0,0,0 --out data/session_1215/map_vs_tape_1215.json` (the run folder is `<label>_<n>`: check the name). Acceptance: >= 80 % of >= 20 obstacles within 0.20 m; fewer obstacles = PARTIAL. If the floor check fails mark E as FAIL and skip H and I.
- **H sweet-spot 5 starts**: 5 explore runs of 45 s from 5 different start spots with `--carve-free` (label `sweet_1215_<n>`), same furniture as E. Scoring needs the vantage selector on each grid and no command line for a live grid exists (12-12: 0 of 2401 doors got a spot without carving), so today only the grids are collected; the 5/5 count is done at home once a runner exists.
- **I C9 exploration with repulsion** (ledger C9 / Obstacle repulsion; D5 wire session `tools.record_d5` is not wired into the UI): 3 runs of 90 s with furniture at 0.6 m tile multiples, repulsion 0.6 m from config, collisions typed at the end of each run; pass 0 collisions, reported as 3 of 5 (PARTIAL).

## Saturday 2026-12-19 (all teammates)
Only what strictly still needs HNHL and/or KR (the Tower, a second and third known person, the Jetson models):
- HNHL: review of the volunteer door and stranger logs (`diagnostics`) and the face threshold decision at the new recipe; any accepted stranger entry.
- HNHL + KR + DQK: the lock and crossing runs with three known people (issue #168 asked for 2-3 moving runs with 3 people; tomorrow has one volunteer only, so the HNHL/KR galleries already in `body_1215` are tested with them as target and distractor).
- KR + HNHL as lunger and spotter for 10+ padded lunges and the walking false-trigger count (6 trials tomorrow do not meet the strike row).
- Demo footage retake with the team in frame if tomorrow's loop failed (find-door was 4 of 5).
- The final data and report merge (`docs/Task Status.md`, `docs/Implementation Plan.md` tags, issue comments #159, #160, #166, #168, #170).

## Deferred (cut from tomorrow, no teammate needed)
D5 obstacle layer / wire session (no floor where distances resolve yet, see the dorm conditions), sweet-spot scoring (runner missing), the 360 deg scan and path following (#158, no tool), strike recording (offline study says no rule variant meets the row), C15, C11, redeploy of `obstacle_layer.py` / `espcam.py`, a 5 h session (not recommended).

## After the session (home)
Update `docs/Task Status.md` rows C3, C3b, C5, C6, C9, C12 and the Strike / Search / Full loop / C14 rows with the evidence paths (the session log lists start time, outcome, note and battery V per task), tag finished parts in `docs/Implementation Plan.md`, comment on #159, #160, #166, #168, #170, and keep the return checklist in `docs/JetBot Notes.md` true.
