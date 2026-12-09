# Issue #155 — Live LungeDetector -> STRIKE -> EVADE Wiring

**Owner:** `kouun-rokku` (KR)  
**Branch:** `kouun-rokku/w09-live-lunge-evade`  
**Scope:** CPU-only orchestration, live/replay loop integration, urgent UDP pulse dispatch, per-strike latency logging, and T0/replay verification. Hardware wheels-off and floor T2 trials remain with DQK on the JetBot kit.

## 1. Summary of Changes

1. **Live pursuit/evasion loop (`tools/pursue_live.py`):**
   - When `--evade` is passed, `Pursuit` instantiates `LungeDetector()` (`LungeSettings.from_config()` from `config.toml` `[thresholds]` + `[strike]`), `StateMachine(initial_state=State.PURSUE)` (`sentry/app/state_machine.py`), `EvasionOverride.from_toml()` (`sentry/nav/evasion.py`), and `AudioPromptPlayer` (`alarm.wav`).
   - Feeds the locked target's bounding box (`valid[self.target_id][0]`, or `None` when absent to clear baseline history), `track_id`, stream `epoch`, `frame_size=(640, 480)` (`edge_cut` guard), capture timestamp `t_cap` (falling back to run clock `t`), and optional YOLOv8-pose keypoints (`--evade-pose` or when `[strike] ankle_rise_fraction > 0`) into `LungeDetector.update(...)` on every processed frame.
   - Resets `LungeDetector` on tower-avoidance entry/exit (`avoid_step`, `resume_after_avoid`), missing-target frames, ByteTrack reacquisition (`track_id` key change), and camera publisher restarts (`epoch` increment on `seq` / `t_cap` rollback).
   - Emits `STRIKE` (with nearer obstacle side from `obstacle_input`) to both `EvasionOverride` and `StateMachine`, commanding `(v=-1.0, w=+-0.8)` away from the nearer obstacle for `0.40 s` followed by `1.0 s` cooldown, then automatically resuming `PURSUE`.
   - Keeps manual keypress `e` (`source="manual_key"`) and adds `--no-auto-strike` for isolated manual wheels-off checks.
   - Extends `--replay` to natively read `tools.record` directories (`jetbot_meta.jsonl` + `jetbot/*.jpg`), preserving recorded `t_cap`, `seq`, `epoch`, and `t_local` timestamps.
   - Note: `tools/deploy_live.py` handles Phase 1 door search / tower placement / handshake / standby retract only and has no person pursuit loop, so it is intentionally unchanged; `tools/session_run.py` gains `--evade` to forward `--evade` into Stage 2 (`tools.pursue_live`).

2. **Immediate wire dispatch & latency telemetry (`sentry/net/udp_tx.py`, `tools/pursue_live.py`):**
   - Added `UDPSender.send_urgent(v, w)` to bypass the 30 Hz rate limiter for the initial `STRIKE` packet while keeping single-thread socket ownership inside `sender()`.
   - `on_strike_accepted` wakes `sender()` immediately via `strike_wakeup` (`threading.Event`) instead of waiting up to `33.3 ms` on `sleep(1/30)`.
   - Writes `strikes.json` in each `--evade` run directory (`data/pursuit/<label>_<n>/strikes.json`) and aggregates max latencies in `summary.json["evasion"]`:
     - `t_det_in_wall`, `t_det_in_perf`, `t_det_out_perf`, `t_cmd_ready_perf`, `t_cmd_sent_wall`, `t_cmd_sent_perf`
     - `det_in_to_ready_ms`, `det_in_to_cmd_ms`, `perceive_to_cmd_ms`, `rx_to_cmd_ms`
     - Cristian-synced `capture_to_cmd_ms` and `capture_to_cmd_upper_ms` (adding `RTT / 2` bound when `sentry.net.clock_sync.synchronize` succeeds at startup) for the Spec §5 `<= 150 ms` frame-to-command acceptance row.

3. **Pure-CPU `Phase3Runner` (`sentry/app/phase3_runner.py`):**
   - Added optional `lunge_detector` / `enable_lunge_detector=True` and camera-frame keyword inputs (`target_bbox`, `target_keypoints_xy`, `target_keypoints_conf`, `frame_size`, `t_cap`, `track_id`, `epoch`, `t_det_in`) to `Phase3Runner.step(...)`, recording per-strike timing in `runner.strike_log` and resetting `LungeDetector` on FIFO target handoff.

## 2. Safety Interlocks Verified

- `jetson/robot_udp.py --max-speed` (`0.3`), gamepad dead-man (`R1`), and armed `ESTOP` latch (`/home/jetbot/sentry/ESTOP` polled every `0.2 s` over SSH) remain strictly enforced.
- Releasing `R1` sets `end["reason"]`, immediately halts `evasion.step(...)` in `sender()`, and sends a zero stop via `UDPSender.close(stop=True)`.
- `--no-estop` does NOT exist on `tools/pursue_live.py` (verified by `test_pursue_live_never_accepts_no_estop_flag`).

## 3. Trial & Replay Commands (for HNHL / DQK)

```bash
# Offline D4 recording replay (no robot, writes log.csv + summary.json + strikes.json):
python -m tools.pursue_live --label d4_check --camera-pose calib/camera_pose_nowedge.json --replay data/D4/<session> --evade

# Live wheels-off / supervised floor trial (arm Start 1.5 s, hold R1):
python -m tools.pursue_live --label w09_evade --camera-pose calib/camera_pose_self_<today>.json --evade --search

# Full Stage 1 (deploy) -> Stage 2 (pursuit + live lunge evasion):
python -m tools.session_run --label take1 --camera-pose calib/camera_pose_self_<today>.json --evade -- --handshake data/handshake/class_door_1120 --tower-place
```

## 4. CPU & Replay Test Verification

- `python -m pytest tests/test_live_lunge_evade.py -v`: 7 passed (recorded normal walking -> 0 strikes; recorded lunge -> `STRIKE` -> `EVADE` `(-1.0, -0.8)` away from left obstacle -> `PURSUE`; live ZMQ/UDP `send_urgent` latency `< 150 ms` + R1 release stop; `UDPSender.send_urgent` loopback; discontinuity resets; ankle-rise pose cue).
- `python -m tools.run_cpu_tests`: `1117 passed, 3 skipped, 4 deselected` (0 failures).
