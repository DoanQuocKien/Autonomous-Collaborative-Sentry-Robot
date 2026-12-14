# Health check 2026-12-12 (no robot access)

Branch `worktree-agent-ace52bef73839dd96`, fast-forwarded to `DoanQuocKien/w10-audit-fixes` (4db05b7) first: the worktree started 51 commits behind and lacked `trial_ui`, the 12-11 plan and the tower pose.

## Tests
`PYTHONPATH=. pytest -q tests`: 1196 passed, 5 skipped, 0 failed (before the fixes: 1189 passed, 8 skipped on the stale base). `python tools/check_env.py`: ALL GOOD (py 3.12.14, torch 2.9.1+cu128 RTX 4050, onnxruntime-gpu on CUDA, cv2 5.0.0, ultralytics 8.4.172, insightface, torchreid, aruco).

## Tools and commands
| Tool / command | Status | Note |
|---|---|---|
| all 170 `tools/*.py` `--help` | OK except 4 | `esp_serial`, `fetch_esp_jpeg`, `fetch_models`, `find_jetbot` have no argparse: `--help` runs the tool (find_jetbot scanned the LAN for a moment, esp_serial treats `--help` as a port, the two fetchers wait on the network). Not in today's plan; left as is (BROKEN-needs-decision only if wanted: add argparse) |
| docs flags (Session Plan 12-11, Session Record 12-10, JetBot Notes, ESP32-CAM, Setup): every `python -m tools.X --flag` checked against `--help` | OK | only `calibrate_motion --apply-trim` is absent from the top-level help: it belongs to a sub-command, valid. `tools.reid_passes` exists |
| tools.jetbot_status | FIXED | unreachable robot / wrong password gave a paramiko stack trace; now one `ABORT:` line (fix 3) |
| tools.sentry_ui (key T) | OK | `TowerWizard` -> `tower_register.save_pose` writes `calib/camera_pose_tower_<mmdd>_<n>.json` with an exclusive-create loop, number from existing files; read for crashes, none found; `tests/test_sentry_ui.py`, `test_tower_register.py` pass. Path `calib` is relative to the cwd: start it from the repo root |
| tools.deploy_live --find-door --dry-run | OK offline only | `--help` and tests pass; a real dry run needs SSH, not tried. End-of-run battery read crashed the run when SSH was lost (fix 2) |
| tools.session_run | FIXED | `--camera-pose` was used only by stage 2; stage 1 had no obstacle stop unless repeated after `--` (fix 1). Splitting before/after `--`, `--no-pursuit`, `--label` override verified by tests |
| sentry/app/find_door_runner.py | OK | covered by `test_find_door.py`, `test_deploy_runner.py` |
| tools.pursue_live `--evade-only`, `--evade --evade-pose`, `--dry-run`, `--replay` | OK | `--replay` run on 100 frames of `d3_1211_1` (frames 600-699) with `calib/camera_pose_tower_1210_1.json`: both `--evade --evade-pose` and `--evade-only` finish, summary written (target visible 3 % of the slice, only a smoke test). `--dry-run` needs the robot, not run. Needs `--pose-weights` when `data/models/yolov8n-pose.pt` is missing (gitignored; the worktree has none) |
| tools.explore_live (`--box`, `--floor glossy`, collisions entry) | FIXED | see fixes 2 and 4 |
| tools.evaluate_map_tape, tools.trial_ui | OK | `--help` and tests |
| config.toml keys | OK | `[pursuit] reid_gate, reid_gate_similarity, reid_gate_margin, reid_gate_enrol_frames`, `[tower_place]` (5 keys), `[find_door]` (2 keys) parse; scan of `["section"]["key"]` literals in sentry/, tools/, common/ finds only 3 report-builder scripts with absent keys (not robot path) |

## Fixes
1. `tools/session_run.py` (about line 41): stage 1 now gets `--camera-pose <same file>` unless the operator gives their own after `--`. Test `test_stage1_gets_camera_pose_once`. Behaviour change on the robot: stage 1 now loads the obstacle detector (warm-up a few seconds) and stops on a blocker while driving forward. If it false-stops near the tower or furniture, put `--camera-pose` back out by editing this line.
2. `tools/explore_live.py` (about line 279) and `tools/deploy_live.py` (about line 621): the end-of-run voltage read over SSH was unguarded. When the run ended with "lost the SSH link", it raised and `log.csv`, `grid.npz`, `summary.json` were never written. Now `volts1 = None` (as `pursue_live` already did).
3. `tools/jetbot_ssh.py` (`RobotSSHError`, `connect`, `sys.excepthook`): connection timeout, no route, bad password or wrong host key now print `ABORT: cannot SSH to the robot at <ip>: ...` instead of a stack trace. It is an `OSError`, so the reconnect loops in `find_door`/`approach_door` still catch it. Test `test_unreachable_robot_gives_a_clear_error_not_a_stack_trace`. An unset `JETBOT_PASSWORD` still prompts via getpass (needs a terminal).
4. `tools/explore_live.py` (about line 286): a mistyped collision count (for example `two`) was silently stored as null in `collisions_reported_by_operator`; now asked again up to 3 times. Ctrl+C / EOF still skips.

## Not verified (needs the robot)
Live `deploy_live --find-door --dry-run`, `pursue_live --dry-run`, `jetbot_status` against a real robot, e-stop gating (read: R1 latch polled every 0.2 s, two failed polls stop the run, unchanged), ESP32 tower-place stage (unit tests only), stuck detector (unit tests; calibrates the noise floor for 2.5 s with the robot still, aborts if fewer than 5 frames).
