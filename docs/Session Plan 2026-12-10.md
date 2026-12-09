# Robot session Thursday 2026-12-10 (DQK, assumed 120 min; adjust the minutes to the real slot)

Written 2026-12-09 from `docs/Task Status.md`, `reports/DoanQuocKien/week-10/gap_analysis.md` and issues #156-#161. Only items that are ready (a tool exists, no teammate code is missing) are in the plan. Not in the plan because nothing exists to run: 360 deg scan and path following (#158, no tool), live strike (#155 waits for KR's PR #162), search on the robot (coverage planner is on unmerged PR #154), full loop with two intruders.

## Decide before the session (DQK, 5 min, no robot)
| # | Decision | Recommendation | Why |
| :-- | :-- | :-- | :-- |
| D1 | Walking speed for the pursuit runs | 0.15 m/s, written in the run label | at 0.20 m/s the 1-D sim stays at 0.31, so the 80 % target is only reachable slower; state it as a limit |
| D2 | Pursuit gains in `config.toml` `[pursuit]` | `kp_distance` 3.0, `kd_distance` 0.25, `v_max` 0.80 (KR's replay used 0.92 and a reverse limit of -0.85, check the key name against PR #154's `tools/retune_pursuit_sim.py` before copying) | the old gains (0.8 / 0.55) do not change with the hysteresis; the cap on the robot is `--max-speed 0.30` |
| D3 | Record G3 as not passed (the 12-07 decision was never written down) | yes | needs G2 (not met 11-29) |
| D4 | buffalo_s face threshold 0.45 to about 0.38 in `config.toml` | yes, after a re-run of `tools.evaluate_face_roc` | IR50 meets 95 % at 0.329-0.387 on the 12-05 walk-ins; buffalo_s only 0.934-0.943 |

## Blocks
| Min | Block | Command / tool | Pass criterion | Issue |
| :-- | :-- | :-- | :-- | :-- |
| 0-15 | Setup: charge >= 11.1 V (stop < 10.5), hotspot 2.4 GHz, `python -m tools.jetbot_status auto`, camera pose from `python -m tools.sentry_ui` key T, copy the new `jetson/robot_udp.py` to the robot (it prints the watchdog silence; not tested on the robot's Python 3.6 yet, so run `python3 -m py_compile` there first) | - | robot up, battery logged | - |
| 15-35 | C2 link loss, 10 trials, wheels off the ground | `python -m tools.link_cut_test --label c2_1210 --trials 10` and read `watchdog stop: N ms` from the robot log | every stop <= 350 ms (report p95 and max) | #161, plan C2 |
| 35-55 | C5 uplink, two 120 s runs per network (hotspot; school Wi-Fi only if it is the demo network), clocks synced first | `python -m tools.log_latency --ip auto --seconds 120` | p95 < 50 ms; if the clocks cannot be synced say the figure is a spread, not a latency | #159 |
| 55-75 | C5 min_pwm per wheel on the new robot (wheels off): smallest value that turns each wheel | `python -m tools.send_cmd` steps, record in `calib/motion.json` only after both wheels are known | min_pwm per wheel written with the date | #159 |
| 75-110 | C7 pursuit, 3 runs of 60 s with the hysteresis and the D2 gains, walker at D1 speed, tape marks laid, `--camera-pose` from today's tower file | `python -m tools.pursue_live --label c7_1210_N --camera-pose calib/camera_pose_tower_1210_1.json --seconds 60` | in band (1.2 +/- 0.2 m) >= 80 %; report the result whatever it is | #156 |
| 110-120 | Wrap-up: battery, `jetbot_status`, antenna line, return checklist in `docs/JetBot Notes.md`, copy `data/` evidence | - | ledger updated the same day | - |

Record every run (frames and per-frame logs under `data/`, faces stay local). Beep when the user must act.

## Cut order if time runs short
Drop min_pwm first (home work), then the third pursuit run; keep C2 and C7 (both gate G3 and the plan rows).

## After the session (home, no robot)
Update `docs/Task Status.md` rows C2, C5, C7, Stage B; comment on #156, #159, #161.
