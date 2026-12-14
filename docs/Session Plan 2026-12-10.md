# Robot session Thursday 2026-12-10 (DQK alone, no floor, assumed 120 min; adjust the minutes to the real slot)

Written 2026-12-09 from `docs/Task Status.md`, `reports/DoanQuocKien/week-10/gap_analysis.md` and issues #156-#161. Only items that are ready (a tool exists, no teammate code is missing) are in the plan. Not in the plan because nothing exists to run: 360 deg scan and path following (#158, no tool), live strike (#155 waits for KR's PR #162), search on the robot (coverage planner is on unmerged PR #154), full loop with two intruders.

## Decisions taken 2026-12-09 (DQK)
Face threshold 0.38 and `detection_radius_m` 2.4 m written in `config.toml`; G3 not passed; C7 abandoned (no pursuit runs). Constraints today: DQK alone (no walker, no second person), robot on the bench or desk, no usable floor. So nothing below needs a person, a floor or driving.

## Blocks
| Min | Block | Command / tool | Pass criterion | Issue |
| :-- | :-- | :-- | :-- | :-- |
| 0-15 | Setup: charge >= 11.1 V (stop < 10.5), hotspot 2.4 GHz, `python -m tools.jetbot_status auto`, copy the new `jetson/robot_udp.py` (it prints the watchdog silence and now reads a session id in the control packets, so the laptop code of PR #164 must be on the laptop too; run `python3 -m py_compile` on the robot first, Python 3.6 untested) | - | robot up, battery logged | - |
| 15-40 | C2 link loss, 10 trials, wheels off the ground | `python -m tools.link_cut_test --label c2_1210 --trials 10`, read `watchdog stop: N ms` from the robot log | every stop <= 350 ms (report p95 and max) | #161, plan C2 |
| 40-65 | C5 uplink, two 120 s runs per network (hotspot; school Wi-Fi only if it is the demo network), clocks synced first | `python -m tools.log_latency --ip auto --seconds 120` | p95 < 50 ms; if the clocks cannot be synced say the figure is a spread | #159 |
| 65-85 | C5 min_pwm per wheel on the new robot, wheels off | `python -m tools.send_cmd` steps; write `calib/motion.json` only when both wheels are known | min_pwm per wheel with the date | #159 |
| 85-105 | ESP32 tower handshake references at the final tower position (one person is enough: the robot's marker is what the tower sees); keep the tower where it will stay | `python -m tools.handshake_test --name ref_1210` | references stored; the 10/10 + 10/10 trials need the robot placed at several spots, so only the references today | C8 |
| 105-120 | Jetson load, robot on the desk: MAXN bench with all models running (laptop streaming), then wrap-up: battery, `jetbot_status`, antenna line, return checklist, copy `data/` | - | numbers logged in `reports/DoanQuocKien/week-10/` | - |

Record every task (raw frames, per-frame logs; faces stay local). Beep when you must act.

## Cut order
Jetson load first, then the handshake references; keep C2, C5 uplink and min_pwm.

## Cannot be done alone or without a floor (leave for a team and floor session)
Strike and lunge trials (need a person, #155), re-ID data (people), the handshake 10/10 trials (robot moved around), stuck-detector hug test, map against tape, sweet-spot, path following, search, full loop, dead-reckoning run.

## After the session (home)
Update `docs/Task Status.md` rows C2, C5, C8, Stage B; comment on #159, #161. Re-run `tools.evaluate_face_roc` at the new threshold 0.38.
