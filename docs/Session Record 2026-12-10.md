# Session record 2026-12-10 / 12-11 (DQK; HNHL and KR present in the classroom part)

Single place to retrieve what was done, where the data is, which commit holds what, and what is open. Written 2026-12-11. Source of truth for task state stays `docs/Task Status.md`; this file is the map. Raw data is local only (gitignored, faces in frames).

## 1. Night session on the robot (2026-12-10, DQK alone, robot on a table)
| Item | Result | Evidence |
| :-- | :-- | :-- |
| Laptop Wi-Fi Leisure Power Save (Realtek RTL8852BE) was Auto, now Low | video back to 20 fps; may revert after a Windows or driver update | `docs/Setup.md` known-problems table; memory `project-laptop-wifi-power-save-fix-1210` |
| C2 link-loss stop | PARTIAL: watchdog 307-316 ms in 10 of 10 trials; video bound 0.51-0.85 s, median 0.63 s | `reports/DoanQuocKien/week-10/c2_1210_summary.json` |
| C5 uplink | NOT MET: p95 90.5 and 95.6 ms, p50 21 and 23 ms, 19.7 and 19.3 fps, 31 and 88 sequence gaps | `week-10/c5_uplink_1210_run{1,2}.*`, `uplink_diagnosis_1209.md` |
| min_pwm per wheel (table, wheels down, video probe `tools/min_pwm_probe.py`) | left fwd 0.10/0.08, left rev 0.06/0.08, right fwd 0.14/0.10, right rev 0.08/0.12 (step 0.02); the robot's 0.12 kept; recheck on the floor | `week-10/min_pwm_1210/` |
| Jetson load bench (person in view, 1.57 people per frame) | 19.78 fps, compute 40.9 ms mean / p95 65.6, capture to result p95 73.3 ms, door pipeline 68.3 ms, RAM 2.07 GB, GPU 47 % mean, 32.5 C | `week-10/jetson_bench_1210/` |
| New robot code deployed | 18 files, backup `/home/jetbot/sentry/backup_1210_pre`, `robot_udp.py` md5 4e58560108ee96521041a610556ef11b, 3 services active. NOT deployed: newer `jetson/espcam.py` and `jetson/obstacle_layer.py` from main (the robot lacks them) | ledger, `docs/JetBot Notes.md` return checklist row |

## 2. Classroom session (2026-12-10 morning, DQK + HNHL + KR)
Camera pitch changes whenever the robot moves (memory `project-camera-tilt-changes-when-robot-moves`). The saved pose `camera_pose_tower_1202_1.json` (-2.02 deg) read a person at 1.8 m as 0.49 m. Fresh tower registration in `tools.sentry_ui` (key T): `calib/camera_pose_tower_1210_1.json`, pitch -9.86 deg (committed `fd9100c`). Use it, or re-register after the robot moves.

| Task | Result | Data (all under `data/`, local) |
| :-- | :-- | :-- |
| Strike (dry run, no robot motion, HNHL lunges at about 1.8 m) | live: 0 fires on the lunge run; walking run 0 fires BUT it ran at 8.6 fps so it proves nothing. Cause found afterwards: the detector was fed the ByteTrack Kalman box (smooths the width growth). Same frames: 0 fires with the tracker box, 39 with the raw box, 25 with the pose box. My first trial sheet was partly wrong (rows 10-12 not lunges, row 6 time 1.7 s late, 3 real lunges missing): corrected onsets `reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv`, note `pursuit/strike_1211_lunge_1/trial_sheet_NOTE.txt` | `pursuit/strike_1211_lunge_1` (2514 frames), `strike_1211_walk_1` (1034 frames), checks `strike_1211_chk_1..4` |
| Pose-box change applied in `tools/pursue_live.py` (commit `d0b123d`, needs `--evade-pose`) | replay on the corrected run clock (the first replay used the old out-of-order `--replay` and is void): 11 of 12 reviewed lunges fire, 3 more strikes outside the lunge windows in 126 s (all after the lunges stopped); walking run replays with 0 strikes but was recorded at 8.6 fps (weak evidence) | `pursuit/replay_posebox_lunge_1_1`, `replay_posebox_walk_1_1` |
| D3 following run (HNHL blue polo target, KR dark jacket distractor, 90 s, robot following, no strikes) | lock stayed on HNHL 0-66 s incl. both crossings; went to KR at 66.7 s (side by side), back on HNHL at 72.26 s; a second wrong lock at 39.44-39.90 s; 4 identity switches in 90 s (2.67 per minute) live, NOT MET; 13 tracker ids. The room was tight | `pursuit/d3_1211_1` (1789 frames, `lock_check.jpg` montage), summary in `reports/DoanQuocKien/week-10/d3_1211/` |
| ESP32 handshake | DONE by DQK decision: `class_door_low2` 10/10 and 10/10 (low placement, camera 3 cm above the tower top); the rejects and the sweep are reused from 10-30 (chest height); offline check on saved non-door sweeps (`low2`, `1114`, `1116`, `1120`, 111 frames each, threshold 27): 0 of 444 false in view. Not covered: a look-alike (second door, window) at floor height. `class_door_low3` (cross-placement) 1/10 and 10/10 | `handshake/*`, ledger row |
| Not run | find-door, C9 exploration with repulsion, map against tape (3b), hug test (3a), sweet-spot (3c), the `e` pulse check with the new robot code | Saturday solo list in `docs/Session Plan 2026-12-11.md` |
| New UI protocol | `tools.trial_ui --protocol d3` (90 s, per-person instructions) | `tools/trial_ui.py` |

## 3. Opus research agents (explicit user request, 2026-12-11), reports in the repo on PR #164
| Agent | Result | Where |
| :-- | :-- | :-- |
| Strike rule offline study | no variant meets the plan row on held-out data; best rule 6/12 at 1.25 per 5 min; current rule on the pose box 9/12 at 3.5-7 per 5 min; latency 250-400 ms (low confidence). Data needed: >= 35 lunges with one protocol, >= 18.5 min walking at >= 15 fps with the robot pursuing | `reports/DoanQuocKien/week-10/strike_rule_1211.{md,json}`, `tools/strike_rule_1211.py`, `tests/test_strike_rule_1211.py`; branch `DoanQuocKien/w10-strike-rule-1211` (commit `5be83b7`, cherry-picked as `ea35845`) |
| Live camera tilt | prototype pitch from the person in view (`sentry/perception/person_tilt.py`, not wired): static 11-11 reference 7 of 9 sets, RMS 0.23 deg; moving run estimates in 61 % of frames, stable within 0.8 deg, no reference. Real pitch on 12-10 was about -10 deg; HNHL reads 2.04 m there, not 1.47 m (his "1.8 m" had no defined origin). Rejected: vanishing line, floor-motion homography | `reports/DoanQuocKien/week-10/live_tilt_1211.md`; branch `DoanQuocKien/w10-live-tilt` (commit `cc6c252`, cherry-picked as `1cc8e8b`) |
| D3 wrong lock | cause: the geometric re-acquire rule (one person near the last position) took the single box that covered KR and HNHL; `pursue_live` has no re-ID and does not use the 0.70/0.38 thresholds. Replay fixed to use the run clock (it had replayed out of order at 10 fps). New optional `--reid-gate` (`[pursuit] reid_gate*` in config.toml, off by default; OSNet cosine >= 0.65 and a 0.05 margin): replay 4.0 to 1.33 switches per minute; D3b and D4 stay 0 but do not test the gate; one moving run. Left: the 39.4 s id transfer (OSNet cannot separate the two on leg crops) | `reports/DoanQuocKien/week-10/d3_lock_1211.md`, `tests/test_pursue_reid_gate.py`; commit `31b4ed1` on `DoanQuocKien/w10-d3-lock-gate`, cherry-picked here |

## 4. Repo state
- Working branch `DoanQuocKien/w10-audit-fixes` (PR #164, stacked on PR #152, retargeted to main). Last pushed commit when this was written: `6760611`; see `git log` for the current head (f824b9b on 2026-12-12). Both #152 and #164 are OPEN with HNHL's CHANGES_REQUESTED; main requires an approving review, so nothing is merged. Main was merged into both branches on 12-10 (conflicts resolved, full suite 1182 passed, 8 skipped on #164).
- Commits of this session on the branch: `9038b8a` D3 ledger + `d3` protocol, `d696fa2` handshake ledger + D3 record, `ecb39f6` Thursday outcome + Saturday list, `fd9100c` tower pose, `984e2c9` stale ledger rows + plan tags + Setup + return checklist, `ea35845` strike study, `8129eb5` strike corrections, `d0b123d` pose-box change, `1cc8e8b` tilt prototype, `6760611` tilt ledger row.
- Issue comments posted: #159 (C5, min_pwm), #161 (C2, strike status, correction), #157 (r_det 2.4 m, left open until #164 merges).
- Local leftovers (not part of the repo history): agent worktrees under `.claude/worktrees/` and branches `DoanQuocKien/w10-strike-rule-1211`, `DoanQuocKien/w10-live-tilt`, `worktree-agent-*`, `w09fix`; also `D:/CS532/wt113`, `wt132`. Prune with `git worktree remove` once the D3 agent is done.

## 5. Robot state at the end
Battery 11.80 V at the last check (12.59 V in the morning): charge before Saturday. Wi-Fi power save on the robot still NO IPS / NO LPS. Robot idles in 5 W mode (`nvpmodel -m 1`), e-stop engaged. Power-down is up to the user. Control packets are unsigned (`data/control.key` missing, C15 gap).

## 6. Corrections made on the way (so nobody repeats them)
- Fisheye recalibration and other setup blocks are NOT needed (same robot, same camera).
- Edge load with a person in view was already recorded (10-24, 11-13, 12-10): do not plan it again.
- `tools.reid_passes` only cues people; it does not compute ID switches. Count them from `log.csv` and the frames.
- The 12-10 "nobody in view" Jetson bench wording was wrong (1.57 people per frame).
- A fixed pose is wrong after the robot moves: check the range against tiles of 0.6 m, or re-register the tower.

## 7. Saturday solo session (nothing needs a teammate)
1. 10-minute tilt ground truth with the robot still: tower registration; person on tape marks measured from the lens (1.8 m and 2.4 m at centre, 1.8 m at 0.6 m left and right); push the robot 0.6 m; register again; repeat 1.8 m centre.
2. Strike recording at the live frame rate: >= 35 lunges with one protocol (onsets by frame review), >= 18.5 min walking with the robot pursuing; `--evade --evade-pose`.
3. Find-door, 3 to 5 runs: `python -m tools.session_run --label fd_1211 --camera-pose calib/camera_pose_tower_1210_1.json -- --handshake data/handshake/class_door_low2 --tower-place --wait 120` (check the handshake folder name, `ref_range_m` 1.96 is in `data/entrance/class_door/entrance.json`).
4. C9 exploration with repulsion: `python -m tools.explore_live --label rep_1211 --floor glossy --camera-pose calib/camera_pose_tower_1210_1.json --seconds 90` (3 runs in a small room, report as PARTIAL).
5. Map against tape (3b): tape-measured obstacle sheet, then `tools.evaluate_map_tape`; the camera pitch error affects it.
6. Hug test (3a, `--box 3`, soft wall), sweet-spot on the built map (3c), the `e` pulse check with the new robot code.
7. Charge the battery; run `python -m tools.jetbot_status auto` first and last.
Launch recipe: `export JETBOT_PASSWORD=jetbot PYTHONPATH=.` and `/c/Users/admin/miniconda3/envs/sentry/python.exe -m tools.<name>` from the repo root; hold Start 1.5 s to arm the e-stop, hold R1 to move.

## 8. Open decisions for DQK
- Redeploy newer `jetson/obstacle_layer.py` and `espcam.py` to the robot (not needed for Saturday: only the edge fallback and bench tools import them, checked 2026-12-12).
- Wire the person-based tilt estimate into pursuit and exploration only after the Saturday ground truth.
- HNHL must re-review #152 and #164 before anything merges.

## 9. Saturday 12-12 solo session: what happened (DQK alone; report `reports/DoanQuocKien/week-10/robot_day_1212.md`)
- Find-door -> STANDBY: 4 of 5 (acceptance 3 of 5 met). Sentry-frame handshake reference, `--aim-deg -7` for the stop offset; run 3 failed (time limit), cause not found.
- `e` pulse on the floor: 0.14 / 0.13 m back, 45 deg right (11-28 record: 72-90 deg), 2 pulses.
- Hug test, 3 trials on the padded wall: stuck detector missed the head-on push each time, caught side contacts later.
- C9 exploration with chairs: not run; the start check blocks on any visible distance-less chair on the glossy floor.
- Strike recording: stopped by decision, no new data.
- Not done / dropped: C9 repulsion runs, map against tape (no map), sweet-spot, strike data, D3 live re-run, C5 re-run.
- Robot state at the end: battery 11.38 V (charge), 5 W mode, clean shutdown; only its own run logs changed.
- Uncommitted at the end of the session: `sentry/perception/virtual_view.py`, `tests/test_virtual_view.py`, `tools/deploy_live.py` (`--handshake-from-robot`, `--aim-deg`, Tower frames saved per run), `calib/camera_pose_tower_1212_1.json`, this report folder.

