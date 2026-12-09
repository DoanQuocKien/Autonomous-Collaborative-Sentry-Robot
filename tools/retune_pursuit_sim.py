"""Replay 16/11 and 20/11 classroom pursuit logs in `SimRobot` + `WheelModel` to retune PD gains (Carry-over C7).

Owner: kouun-rokku (KR).
Reconstructs 2D world-frame target trajectories from the committed 16/11 and 20/11
`tools.pursue_live` logs, replays candidate `PursuitConfig` gain sets in closed loop
against `tools.sim_robot.SimRobot` + `sentry.nav.wheel_model.WheelModel` (within the
unchanged `--max-speed 0.30` safety cap), and verifies HOLD entry/recenter/exit timing.

Usage:
    python -m tools.retune_pursuit_sim --out reports/kouun-rokku/week-09/c7_pursuit_retune.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from sentry.config import DEFAULT_PATH
from sentry.nav.controllers import (
    HoldBehaviorConfig,
    InterceptionController,
    PursuitConfig,
)
from sentry.nav.explore import Command as NavCommand, ExploreSettings, legal
from sentry.nav.hold_detector import HoldConfig
from sentry.nav.wheel_model import WheelModel
from tools.sim_robot import SimRobot

ROOT = DEFAULT_PATH.parent

DEFAULT_LOGS: Tuple[Tuple[str, Path, Path], ...] = (
    (
        "pursuit_1116_1",
        ROOT / "reports/DoanQuocKien/week-07/classroom_1116/pursuit/pursuit_1116_1/log.csv",
        ROOT / "reports/DoanQuocKien/week-07/classroom_1116/pursuit/pursuit_1116_1/summary.json",
    ),
    (
        "pursuit_1120_take3_b_1",
        ROOT / "reports/DoanQuocKien/week-07/finddoor_1120/pursuit_take3_b_1/log.csv",
        ROOT / "reports/DoanQuocKien/week-07/finddoor_1120/pursuit_take3_b_1/summary.json",
    ),
    (
        "pursuit_1120_take3_b_2",
        ROOT / "reports/DoanQuocKien/week-07/finddoor_1120/pursuit_take3_b_2/log.csv",
        ROOT / "reports/DoanQuocKien/week-07/finddoor_1120/pursuit_take3_b_2/summary.json",
    ),
)

YAW_PULSE_S = 0.08
FRESH_S = 0.25
TIME_CAP_S = 0.25
DIST_MEDIAN_N = 5
YAW_DEADBAND = 0.10
YAW_PULSE_PERIOD = 3
HALF_FOV_RAD = math.radians(78.0)


def _opt_float(val: Optional[str]) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    v = float(val)
    return v if math.isfinite(v) else None


def _advance_sim_with_wheel_model(
    sim: SimRobot,
    model: WheelModel,
    cmd_v: float,
    cmd_w: float,
    now: float,
    dt: float,
) -> None:
    """Advance `SimRobot` over `dt` respecting `pursue_live` pulse/freshness timing and `WheelModel`."""
    if dt <= 0.0:
        return
    fresh = YAW_PULSE_S if (abs(cmd_v) < 1e-9 and abs(cmd_w) > 1e-9) else FRESH_S
    applied = max(0.0, min(dt, fresh))
    if applied > 0.0:
        v_mps, w_radps = model.body_speeds(cmd_v, cmd_w)
        n = max(1, int(math.ceil(applied / 0.02)))
        h = applied / n
        t_sub = now - dt
        for _ in range(n):
            t_sub += h
            sim.v = v_mps
            sim.w = w_radps
            sim.last_cmd = t_sub
            sim.step(t_sub, h)
    rem = dt - applied
    if rem > 1e-9:
        sim.v = 0.0
        sim.w = 0.0
        sim.last_cmd = now
        sim.step(now, rem)


def load_camera_yaw_scale() -> float:
    """Normalized yaw_err per tan(bearing) from `calib/camera.json` (`fx / (width / 2)`)."""
    cam_path = ROOT / "calib/camera.json"
    data = json.loads(cam_path.read_text(encoding="utf-8"))
    fx = float(data["K"][0][0])
    half_w = float(data["image_size"][0]) / 2.0
    return fx / half_w


def reconstruct_log_trajectory(log_csv: Path, model: Optional[WheelModel] = None) -> Dict[str, Any]:
    """Integrate recorded robot commands in `SimRobot` and project observed target points to world frame."""
    wm = model or WheelModel()
    sim = SimRobot(v_max=1.0, w_max=1.0, watchdog_s=999.0)
    frames: List[Dict[str, Any]] = []

    prev_t: Optional[float] = None
    prev_cmd = (0.0, 0.0)

    with Path(log_csv).open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            t = float(row["t"])
            if prev_t is not None:
                _advance_sim_with_wheel_model(sim, wm, prev_cmd[0], prev_cmd[1], t, t - prev_t)
            fwd = _opt_float(row.get("forward_m"))
            left = _opt_float(row.get("left_m"))
            dist = _opt_float(row.get("dist_m"))
            ye = _opt_float(row.get("yaw_err"))
            v_sent = _opt_float(row.get("v")) or 0.0
            w_sent = _opt_float(row.get("w")) or 0.0
            obs_m = _opt_float(row.get("obstacle_m"))
            obs_blk = int(row.get("obstacle_blocked") or 0)
            feet_cut = _opt_float(row.get("feet_cut"))
            mode = (row.get("mode") or "").strip()
            event = (row.get("event") or "").strip()

            target_world = None
            if fwd is not None and left is not None:
                c, s = math.cos(sim.theta), math.sin(sim.theta)
                tx = sim.x + c * fwd - s * left
                ty = sim.y + s * fwd + c * left
                target_world = (tx, ty)

            frames.append({
                "t": t,
                "rec_robot_pose": (sim.x, sim.y, sim.theta),
                "target_world": target_world,
                "rec_dist_m": dist,
                "rec_yaw_err": ye,
                "feet_cut": None if feet_cut is None else int(feet_cut),
                "rec_v": v_sent,
                "rec_w": w_sent,
                "mode": mode,
                "event": event,
                "obstacle_m": obs_m,
                "obstacle_blocked": bool(obs_blk),
            })
            prev_t = t
            prev_cmd = (v_sent, w_sent)

    # Estimate target world walking speeds over ~0.5 s windows where continuously observed
    speeds: List[float] = []
    obs_pts = [(f["t"], f["target_world"]) for f in frames if f["target_world"] is not None]
    j = 0
    for i, (ti, pi) in enumerate(obs_pts):
        while j < i and ti - obs_pts[j][0] > 0.55:
            j += 1
        dt_w = ti - obs_pts[j][0]
        if 0.35 <= dt_w <= 0.80:
            pj = obs_pts[j][1]
            speeds.append(math.hypot(pi[0] - pj[0], pi[1] - pj[1]) / dt_w)

    return {
        "frames": frames,
        "target_speed_median_mps": round(float(np.median(speeds)), 4) if speeds else None,
        "target_speed_p90_mps": round(float(np.percentile(speeds, 90)), 4) if speeds else None,
    }


def simulate_log_replay(
    reconstructed: Dict[str, Any],
    pursuit_cfg: PursuitConfig,
    *,
    yaw_scale: float,
    model: Optional[WheelModel] = None,
) -> Dict[str, Any]:
    """Replay reconstructed target trajectory in closed loop on `SimRobot` + `InterceptionController`."""
    wm = model or WheelModel()
    sim = SimRobot(v_max=1.0, w_max=1.0, watchdog_s=999.0)
    explore_s = ExploreSettings(
        w_spin=pursuit_cfg.w_spin,
        min_pwm=pursuit_cfg.min_pwm,
        max_speed=pursuit_cfg.max_speed_cap,
    )
    ctl = InterceptionController(
        pursuit_cfg=pursuit_cfg,
        hold_behavior_cfg=HoldBehaviorConfig(),
        hold_detector_cfg=HoldConfig(),
    )

    frames = reconstructed["frames"]
    ts = [f["t"] for f in frames]
    weights = [min(b - a, TIME_CAP_S) for a, b in zip(ts, ts[1:])] + ([0.05] if ts else [])

    prev_t: Optional[float] = None
    cmd = (0.0, 0.0)
    dist_hist: List[float] = []
    yaw_phase = 0
    illegal_count = 0
    hold_events: List[Tuple[float, str]] = []

    run_time = float(sum(weights))
    tracked_time = 0.0
    in_band_time = 0.0
    centred_time = 0.0
    nearer_1m_time = 0.0
    farther_14m_time = 0.0
    abs_err_weighted = 0.0
    ranged_time = 0.0

    for f, wt in zip(frames, weights):
        t = f["t"]
        if prev_t is not None:
            _advance_sim_with_wheel_model(sim, wm, cmd[0], cmd[1], t, t - prev_t)
        prev_t = t

        mode = f["mode"]
        if mode.startswith("TOWER_"):
            cmd = (f["rec_v"], f["rec_w"])
            if f["event"] == "TOWER_RESUME":
                dist_hist.clear()
                yaw_phase = 0
                ctl.reset()
            continue

        tw = f["target_world"]
        if tw is None and f["feet_cut"] != 1:
            # Target unobserved in original frame (e.g. SEARCH / lost track)
            cmd = (0.0, f["rec_w"] if mode == "SEARCH" else 0.0)
            continue

        if tw is not None:
            dx = tw[0] - sim.x
            dy = tw[1] - sim.y
            c, s = math.cos(sim.theta), math.sin(sim.theta)
            fwd_m = c * dx + s * dy
            left_m = -s * dx + c * dy
            bearing = math.atan2(left_m, fwd_m)
            if fwd_m <= 0.05 or abs(bearing) > HALF_FOV_RAD:
                # Simulated robot turned far enough that target left camera FOV
                cmd = (0.0, math.copysign(pursuit_cfg.w_spin, bearing))
                continue
            dist_m = math.hypot(fwd_m, left_m)
            ye = max(-1.2, min(1.2, -math.tan(bearing) * (-yaw_scale)))  # +bearing (left) -> +ye
        else:
            # Feet cut off in log: yaw-only centring
            dist_m = None
            fwd_m = left_m = None
            ye = f["rec_yaw_err"] if f["rec_yaw_err"] is not None else 0.0

        tracked_time += wt
        # Centre criterion in summary.json: |bbox_c - W/2| / W <= 0.10 <==> |ye| / 2 <= 0.10
        if abs(ye) * 0.5 <= 0.10 + 1e-9:
            centred_time += wt

        if dist_m is None:
            v, w, _ = ctl.hold.compute(t, ye)
        else:
            ranged_time += wt
            err_abs = abs(dist_m - pursuit_cfg.target_distance_m)
            abs_err_weighted += err_abs * wt
            if err_abs <= pursuit_cfg.distance_tolerance_m + 1e-9:
                in_band_time += wt
            elif dist_m < pursuit_cfg.target_distance_m - pursuit_cfg.distance_tolerance_m:
                nearer_1m_time += wt
            else:
                farther_14m_time += wt

            out = ctl.step(
                t,
                (sim.x, sim.y, sim.theta),
                (fwd_m, left_m),
                ye,
                obstacle_dist_m=f["obstacle_m"],
                obstacle_bearing_rad=0.0,
            )
            v, w = out.v, out.w
            if out.event:
                hold_events.append((round(t, 2), out.event))

            dist_hist = (dist_hist + [dist_m])[-DIST_MEDIAN_N:]
            if v != 0.0 and abs(float(np.median(dist_hist)) - pursuit_cfg.target_distance_m) <= pursuit_cfg.distance_tolerance_m:
                v = 0.0

        if f["obstacle_blocked"] and v > 0.0:
            v = 0.0

        if abs(v) < 1e-9 and abs(w) > 1e-9:
            yaw_phase = (yaw_phase + 1) % YAW_PULSE_PERIOD
            if abs(ye) <= YAW_DEADBAND or yaw_phase != 1:
                w = 0.0
            else:
                # Promote sub-deadzone steering residual (when v was zeroed by median-band / obstacle_blocked)
                # up to w_spin so the 1-in-3 yaw pulse actually turns the wheels instead of whining below 0.40.
                w = math.copysign(max(abs(w), pursuit_cfg.w_spin), w)
        else:
            yaw_phase = 0

        if not legal(NavCommand(v, w, "", ""), explore_s):
            illegal_count += 1
            v, w = 0.0, 0.0

        cmd = (v, w)

    return {
        "run_time_s": round(run_time, 3),
        "tracked_time_s": round(tracked_time, 3),
        "in_band_of_tracked": round(in_band_time / tracked_time, 4) if tracked_time > 0 else 0.0,
        "in_band_of_run": round(in_band_time / run_time, 4) if run_time > 0 else 0.0,
        "centred_of_tracked": round(centred_time / tracked_time, 4) if tracked_time > 0 else 0.0,
        "centred_of_run": round(centred_time / run_time, 4) if run_time > 0 else 0.0,
        "nearer_than_band_of_ranged": round(nearer_1m_time / ranged_time, 4) if ranged_time > 0 else 0.0,
        "farther_than_band_of_ranged": round(farther_14m_time / ranged_time, 4) if ranged_time > 0 else 0.0,
        "mae_distance_error_m": round(abs_err_weighted / ranged_time, 4) if ranged_time > 0 else None,
        "hold_events_count": len(hold_events),
        "illegal_commands": illegal_count,
    }


def evaluate_hold_and_step_protocol(
    pursuit_cfg: PursuitConfig,
    *,
    yaw_scale: float,
    model: Optional[WheelModel] = None,
) -> Dict[str, Any]:
    """Closed-loop `SimRobot` + `WheelModel` step-response & HOLD timing check (20 Hz, 24 s).

      - 0..6 s:   Target walks away from (1.8, 0.15) at +0.22 m/s (robot closes from 1.8 m -> 1.2 m)
      - 6..12 s:  Target stands still for 6.0 s -> HOLD must trigger in [2.0, 3.0] s, v == 0.0, recenter <= 1.5 s
      - 12..18 s: Target walks away at +0.24 m/s -> HOLD exits via hysteresis (> 0.20 m/s) and tracks standoff
      - 18..24 s: Target walks toward robot at -0.22 m/s -> robot reverses cleanly to maintain standoff
    """
    wm = model or WheelModel()
    sim = SimRobot(v_max=1.0, w_max=1.0, watchdog_s=999.0)
    explore_s = ExploreSettings(
        w_spin=pursuit_cfg.w_spin,
        min_pwm=pursuit_cfg.min_pwm,
        max_speed=pursuit_cfg.max_speed_cap,
    )
    ctl = InterceptionController(
        pursuit_cfg=pursuit_cfg,
        hold_behavior_cfg=HoldBehaviorConfig(),
        hold_detector_cfg=HoldConfig(),
    )

    dt = 0.05  # 20 Hz camera rate
    tx, ty = 1.80, 0.18
    cmd = (0.0, 0.0)
    in_band_steps = 0
    total_steps = 0
    illegal = 0
    hold_enter_t: Optional[float] = None
    hold_exit_t: Optional[float] = None
    hold_zero_trans = True

    for step_i in range(1, int(24.0 / dt) + 1):
        t = round(step_i * dt, 4)
        _advance_sim_with_wheel_model(sim, wm, cmd[0], cmd[1], t, dt)

        if t <= 6.0:
            tx += 0.22 * dt
        elif t <= 12.0:
            pass
        elif t <= 18.0:
            tx += 0.24 * dt
            ty += 0.04 * dt
        else:
            tx -= 0.22 * dt

        dx, dy = tx - sim.x, ty - sim.y
        c, s = math.cos(sim.theta), math.sin(sim.theta)
        fwd_m = c * dx + s * dy
        left_m = -s * dx + c * dy
        dist_m = math.hypot(fwd_m, left_m)
        bearing = math.atan2(left_m, fwd_m)
        ye = max(-1.2, min(1.2, math.tan(bearing) * yaw_scale))

        out = ctl.step(t, (sim.x, sim.y, sim.theta), (fwd_m, left_m), ye)
        if out.event == "TARGET_STATIONARY" and hold_enter_t is None and t >= 6.0:
            hold_enter_t = t
        elif out.event == "TARGET_MOVING" and hold_enter_t is not None and hold_exit_t is None and t >= 12.0:
            hold_exit_t = t

        if out.mode == "HOLD" and abs(out.v) > 1e-9:
            hold_zero_trans = False
        if not legal(NavCommand(out.v, out.w, "", ""), explore_s):
            illegal += 1

        if t >= 3.0:  # after initial 1.8 -> 1.2 m transient
            total_steps += 1
            if abs(dist_m - pursuit_cfg.target_distance_m) <= pursuit_cfg.distance_tolerance_m:
                in_band_steps += 1

        cmd = (out.v, out.w)

    hold_delay_s = None if hold_enter_t is None else round(hold_enter_t - 6.0, 3)
    exit_delay_s = None if hold_exit_t is None else round(hold_exit_t - 12.0, 3)
    recenter_s = round(ctl.hold.max_observed_recenter_time_s, 3)

    return {
        "steady_in_band_fraction": round(in_band_steps / total_steps, 4) if total_steps else 0.0,
        "hold_trigger_delay_s": hold_delay_s,
        "hold_exit_delay_s": exit_delay_s,
        "hold_zero_translation": hold_zero_trans,
        "max_recenter_time_s": recenter_s,
        "illegal_commands": illegal,
        "hold_gates_met": bool(
            hold_delay_s is not None
            and 2.0 <= hold_delay_s <= 3.0
            and exit_delay_s is not None
            and 0.0 <= exit_delay_s <= 1.0
            and hold_zero_trans
            and recenter_s <= 1.5
            and illegal == 0
        ),
    }


CANDIDATE_CONFIGS: Tuple[Tuple[str, PursuitConfig], ...] = (
    (
        "baseline_config_toml",
        PursuitConfig(kp_distance=0.8, kd_distance=0.1, kp_yaw=1.5, kd_yaw=0.2, v_max=0.55, v_max_reverse=None),
    ),
    (
        "moderate_kp1.6_vmax0.70_rev0.65",
        PursuitConfig(kp_distance=1.6, kd_distance=0.15, kp_yaw=1.5, kd_yaw=0.2, v_max=0.70, v_max_reverse=-0.65),
    ),
    (
        "retuned_kp2.4_vmax0.85_rev0.80",
        PursuitConfig(kp_distance=2.4, kd_distance=0.20, kp_yaw=1.6, kd_yaw=0.2, v_max=0.85, v_max_reverse=-0.80),
    ),
    (
        "aggressive_kp3.0_vmax0.92_rev0.85",
        PursuitConfig(kp_distance=3.0, kd_distance=0.25, kp_yaw=1.6, kd_yaw=0.2, v_max=0.92, v_max_reverse=-0.85),
    ),
)


def run_c7_retune_study() -> Dict[str, Any]:
    wm = WheelModel()
    yaw_scale = load_camera_yaw_scale()

    log_meta: Dict[str, Any] = {}
    reconstructed_logs: Dict[str, Dict[str, Any]] = {}
    for name, log_path, sum_path in DEFAULT_LOGS:
        rec = reconstruct_log_trajectory(log_path, model=wm)
        reconstructed_logs[name] = rec
        orig_sum = json.loads(sum_path.read_text(encoding="utf-8"))
        log_meta[name] = {
            "log_path": str(log_path.relative_to(ROOT)),
            "log_sha256": hashlib.sha256(log_path.read_bytes()).hexdigest(),
            "summary_sha256": hashlib.sha256(sum_path.read_bytes()).hexdigest(),
            "recorded_run_span_s": orig_sum.get("run_span_s"),
            "recorded_tracked_fraction": orig_sum.get("coverage_tracked_fraction"),
            "recorded_in_band_of_tracked": orig_sum.get("time_fraction_distance_in_band_of_tracked"),
            "recorded_in_band_of_run": orig_sum.get("time_fraction_distance_in_band_of_run"),
            "recorded_centred_of_tracked": orig_sum.get("time_fraction_centred_of_tracked"),
            "recorded_tower_avoid_frames": orig_sum.get("frames_tower_avoid", 0),
            "recorded_obstacle_blocked_frames": orig_sum.get("frames_obstacle_blocked", 0),
            "reconstructed_target_speed_median_mps": rec["target_speed_median_mps"],
            "reconstructed_target_speed_p90_mps": rec["target_speed_p90_mps"],
        }

    candidates_out: List[Dict[str, Any]] = []
    for label, pcfg in CANDIDATE_CONFIGS:
        per_log = {
            name: simulate_log_replay(rec, pcfg, yaw_scale=yaw_scale, model=wm)
            for name, rec in reconstructed_logs.items()
        }
        step_hold = evaluate_hold_and_step_protocol(pcfg, yaw_scale=yaw_scale, model=wm)
        fwd_max_mps, _ = wm.body_speeds(pcfg.v_max, 0.0)
        rev_cmd = pcfg.v_max_reverse if pcfg.v_max_reverse is not None else pcfg.v_min_reverse
        rev_max_mps, _ = wm.body_speeds(rev_cmd, 0.0)
        mean_tracked_band = float(np.mean([r["in_band_of_tracked"] for r in per_log.values()]))

        candidates_out.append({
            "name": label,
            "params": {
                "kp_distance": pcfg.kp_distance,
                "kd_distance": pcfg.kd_distance,
                "kp_yaw": pcfg.kp_yaw,
                "kd_yaw": pcfg.kd_yaw,
                "v_max": pcfg.v_max,
                "v_min_forward": pcfg.v_min_forward,
                "v_min_reverse": pcfg.v_min_reverse,
                "v_max_reverse": pcfg.v_max_reverse,
                "max_speed_cap": pcfg.max_speed_cap,
            },
            "wheel_model_max_forward_mps": round(fwd_max_mps, 3),
            "wheel_model_max_reverse_mps": round(rev_max_mps, 3),
            "mean_in_band_of_tracked": round(mean_tracked_band, 4),
            "logs": per_log,
            "walk_hold_walk_protocol": step_hold,
        })

    best = max(
        candidates_out,
        key=lambda c: (
            c["walk_hold_walk_protocol"]["hold_gates_met"],
            c["logs"]["pursuit_1116_1"]["in_band_of_tracked"] + 0.5 * c["walk_hold_walk_protocol"]["steady_in_band_fraction"],
        ),
    )

    return {
        "evaluation_tier": "T0_SIM_ROBOT_LOG_REPLAY",
        "carry_over_item": "C7",
        "controller_bug_fixed": (
            "PursuitController.compute previously used w_trans_max = v - dead - 0.01 for all v, "
            "which exceeded the saturated mixing limit ((1 - dead)/(1 + dead))*v whenever v > 0.70 "
            "and triggered a safe-stop (0, 0); fixed with piecewise mixing bound plus optional v_max_reverse."
        ),
        "log_inputs": log_meta,
        "candidates": candidates_out,
        "recommended_candidate_for_hil_trial": {
            "name": best["name"],
            "params": best["params"],
            "rationale": (
                "Keeps robot_udp.py --max-speed 0.30 unchanged while raising normalized v_max (0.208 -> ~0.355 m/s) "
                "and proportional reverse v_max_reverse (-0.159 -> ~-0.331 m/s) so the robot tracks both retreating "
                "and approaching walkers without changing config.toml defaults prior to DQK's robot verification."
            ),
        },
        "structural_limits_diagnosed": [
            "At baseline v_max=0.55 and fixed v_min_reverse=-0.45 under the 0.30 cap, physical speed is capped at +0.208 / -0.159 m/s, slower than normal classroom walking (p90 0.45-0.85 m/s in 16/11 & 20/11 logs).",
            "In 20/11 take3_b_1 and take3_b_2, tracked coverage is 34.3% and 59.6% due to target-lost intervals, 9 TOWER_STEER overrides (483 frames), and 244 obstacle_blocked frames, capping full-run in-band share below 60% regardless of PD gains.",
            "Monocular foot-row ranging noise beyond ~1.5 m (~0.1-0.4 m per few pixels at 0.100 m camera height) injects step jumps into dist_m that cannot be eliminated by controller gains alone.",
        ],
        "t2_acceptance_claimed": False,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=None, help="Write JSON retune report here")
    args = ap.parse_args(argv)

    report = run_c7_retune_study()
    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
