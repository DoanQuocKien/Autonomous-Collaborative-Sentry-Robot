# Autonomous Collaborative Sentry Robot (CS532)

Spec: `docs/Project Specification.md` (source of truth). Plan: `docs/Implementation Plan.md` (owners, interfaces, tests, acceptance thresholds). 13 weeks from 2026-10-05 (restructured 2026-10-12); Mid-Term Report (10-15 pages, with the code; the demo video is optional) due Mon 2026-11-23, internal draft Wed 2026-11-18, see `docs/Mid-Term Report Plan.md`; final submission window 2026-12-28..2027-01-02, target Mon 2026-12-28.

Task state (done / partial / open / not met, with evidence): `docs/Task Status.md`. Check it before asking or guessing; update it in the same commit that finishes or changes a task.

## Environment
- Laptop environments use Python 3.12 and torch 2.9.1+cu128. DQK uses Conda `sentry` cloned from UITRacingCar (never modify the original); HNHL uses the repo-local `.venv` and runs `.venv\Scripts\python.exe`. Follow `docs/Setup.md` for other machines; do not assume DQK's absolute interpreter path exists locally. Extra deps are in `requirements.txt`.
- Install steps for every machine (GPU laptop, CPU laptop, Jetson) and known problems: `docs/Setup.md`. Verify with `python tools/check_env.py`. Tests: `pytest`.
- `common/` and `jetson/` must stay Python 3.6-compatible (no dataclasses, walrus, `capture_output`); `common/` is stdlib-only.
- Target laptop: Windows 11, RTX 4050 6GB. HNHL's laptop has RTX 5060 8GB; label its measurements separately from the target baseline. Jetson Nano: Ubuntu 18.04, Python 3.6, so Jetson code lives in `jetson/` with its own minimal requirements; never share laptop environments with it.

## Architecture
- Until the Mid-Term submission (2026-11-23) the laptop runs ALL models (YOLOv8, YOLOv8-pose, InsightFace, OSNet, XFeat + DINOv2 for the entrance) and the state machine; the Jetson only captures frames and drives motors. Team decision (recorded 2026-11-21): after the submission all neural models migrate to the Jetson through ONNX to TensorRT 7.1 FP16, each checked against ONNX Runtime, and the laptop becomes the companion app and the backup for any model that cannot run on the Nano; Stage A (obstacle layer on the robot) moves into W8 (23-29/11), see `docs/Implementation Plan.md` section 5. Assumption: one entrance door per room (`sentry/perception/entrance.py`, enrolment per room).
- One 2.4 GHz hotspot for robot, ESP32 and laptop (plan risk 16, closed 2026-11-14). JetBot -> laptop: ZeroMQ, JPEG q60. Laptop -> JetBot: non-blocking UDP (v, omega). ESP32-CAM: OV2640 -> HTTP MJPEG VGA; our GC2145 boards (no JPEG) -> `esp32/tile_stream` UDP tile stream via `sentry.espcam.TileReceiver`, see `docs/ESP32-CAM.md`.
- No encoders; an MPU6050 gyro was installed 2026-11-01 but is faulty and still being fixed on 2026-11-15 and not expected to work before the mid-term submission (2026-11-23) (not used; see the plan): pose = dead reckoning from calibrated (v, omega) + ArUco corrections until it is wired. Camera is a 160deg fisheye: calibrate and undistort before the ground-distance formula.
- Audio: no speaker on the robot (dropped 2026-10-26 to cut cost). The laptop plays the pre-generated WAV prompts / alarm sound (offline TTS) through its own speakers, triggered by the state machine.

## Constants (keep in one config, never hardcode; hardware needs tuning)
- Obstacle repulsion: 0.6 m (exploration), 0.5 m (pursuit override)
- Whitelist cosine sim threshold 0.45; entrance distance 1.5-3.0 m
- Standoff 1.2 m. Target ground speed <0.1 m/s for >2 s -> HOLD (stop, yaw to re-center, never orbit); exit above 0.2 m/s
- After T1 exits: coverage-path search on the saved room map (r_det placeholder 3.0 m, 90 % coverage); unfound targets are dropped from the queue
- Strike: bbox area growth dA/A > 0.40 in 100 ms -> v=-1.0, omega=+-0.8 for 400 ms

## Conventions
- Team: DoanQuocKien (CUDA, holds the JetBot kit and the ESP32-CAM + MB base), HuynhNguyenHoaiLoc (CUDA, perception), kouun-rokku (no CUDA, CPU logic/tooling). Branch `<handle>/wNN-topic`, PR + 1 review.
- Tests: T0 unit (no marker, CPU), `replay`, `gpu`, `hil` markers. Evidence goes to `reports/<handle>/week-NN/`.
- Safety: `jetson/robot_udp.py` refuses to drive unless `jetson/estop.py` (gamepad dead-man + e-stop, host) is running, armed (hold Start 1.5 s) and R1 is held; releasing R1 or pressing any other button stops it. Never use `--no-estop` with real motors. Motor tests only with wheels off the ground.
- Find-door (2026-11-20): `tools.deploy_live --find-door` (`sentry/app/find_door_runner.py`) needs `ref_range_m` in `data/entrance/class_door/entrance.json` (gitignored; one calibrated door range per room); tower/stand-off constants are in `config.toml` `[tower_place]` / `[find_door]`; `tools.session_run` chains it with the pursuit. Details: `docs/ESP32-CAM.md`.
- Camera pose (decided 2026-11-27, confirmed 2026-12-02): register the ESP32 tower faces in `python -m tools.sentry_ui` (key T) and pass `calib/camera_pose_tower_<date>_<n>.json` as `--camera-pose`; no board and no `tools.self_pose`. Roll is not measured (stored 0.0). Interactive UI windows replace beep prompts. The board-based `motion_check` fit stays stopped (2026-11-23).
- Robot sessions: run `python -m tools.jetbot_status <ip>` at start/end and between long tests; battery >= 11.1 V OK, < 10.5 V stop and charge (see `docs/JetBot Notes.md`). The robot is school property: keep the return checklist there up to date.
- Keep seeds, logging and calibration knobs in research code. One small `test_*.py` for non-trivial logic.
- Serena (1.7): `.serena/project.yml` has `language_servers:` with `- python` (verified 2026-11-14: the standalone `serena` MCP connects; the duplicate Serena plugin is disabled in user settings because it fails); check with `PYTHONIOENCODING=utf-8 serena project health-check`. The code base is small (about 7.6 k lines in `sentry/`, 43 k tracked Python lines with tools and tests, 2026-11-14), so grep/Read are enough; graphify only for broad cross-file questions. `.serena/` and `graphify-out/` are gitignored.
- Context hygiene (user settings, 2026-11-14): `autoCompactWindow` 300000 (30 % of 1M); PreCompact hook sets the summary focus, PostCompact hook saves each summary to `~/.claude/compact-summaries/<session_id>.md`. `/clear` between unrelated tasks, delegate big reads to subagents, keep MCP servers few (Firecrawl, Context7, HF, Serena; `gh` instead of a GitHub MCP).
