"""Pursuit and Standoff Hold Controllers (Week 5, DoanQuocKien & kouun-rokku).

Specification (§4.5) & Implementation Plan (§4.3):
- PursuitController:
  * Proportional-Derivative (PD) control maintaining 1.2 m standoff distance from target
    and centering target bounding box / bearing in camera FOV.
  * Motor dead zone enforcement: commands either stop cleanly (0, 0) or drive/spin with both
    wheels at or above the dead zone threshold (0.40) to prevent motor whining/stalling.
  * Obstacle Override: when d_obs < 0.5 m, applies repulsive yaw deflection offset to bypass
    obstacle without losing target line-of-sight.
- HoldController:
  * Zero translation (v = 0.0 strictly) and yaw-only rotation maintaining target bbox centering.
  * Active yaw commands overcome motor dead zone (w >= 0.45), centering bbox within +/- 10%
    of frame width within 1.5 s without orbiting.
  * Measures recentering duration and verifies against max_recenter_time_s = 1.5 s.
- InterceptionController:
  * Combines PursuitController, HoldController, and HoldDetector for closed-loop Phase 3 execution.
  * Standardizes mode states strictly as 'PURSUE' and 'HOLD' (matching sentry.app.state_machine.State).
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from typing import Any, Optional, Tuple, Union

logger = logging.getLogger(__name__)

from sentry.config import DEFAULT_PATH, load
from sentry.nav.explore import Command, ExploreSettings, legal
from sentry.nav.hold_detector import HoldConfig, HoldDetector, HoldState
from sentry.nav.wheel_model import MAX_SPEED, MIN_PWM


def _is_num(x: Any) -> bool:
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(float(x))


@dataclass(frozen=True)
class PursuitConfig:
    """Tunable parameters for pursuit and obstacle avoidance."""
    target_distance_m: float = 1.2             # Nominal standoff distance in meters
    distance_tolerance_m: float = 0.2          # Acceptable band: 1.2 +/- 0.2 m
    kp_distance: float = 0.8                   # Proportional gain on distance error
    kd_distance: float = 0.1                   # Derivative gain on distance error
    kp_yaw: float = 1.5                        # Proportional gain on centering error (rad or norm)
    kd_yaw: float = 0.2                        # Derivative gain on centering error
    v_max: float = 0.55                        # Maximum forward linear command
    v_min_forward: float = 0.45                # Slowest forward command (both wheels above the dead zone 0.40 at w = 0)
    spin_first_yaw: float = 0.5                # |yaw_err| above this: turn in place before driving (same units as yaw_err)
    spin_first_exit_yaw: float = 0.35          # ...and keep turning until |yaw_err| is below this (hysteresis: no spin/drive flicker)
    v_min_reverse: float = -0.45               # Slowest reverse linear command (exceeds dead zone)
    v_max_reverse: Optional[float] = None      # Optional stronger reverse cap (e.g. -0.80); None keeps fixed v_min_reverse
    w_max: float = 1.0                         # Maximum angular velocity command
    w_spin: float = 0.45                       # In-place spin command (exceeds dead zone 0.40)
    min_pwm: float = MIN_PWM                   # Motor dead-zone threshold (calib/motion.json)
    max_speed_cap: float = MAX_SPEED           # Speed cap on the robot (calib/motion.json)
    obstacle_threshold_m: float = 0.5          # Override active when obstacle closer than this
    obstacle_critical_m: float = 0.35          # Forward speed cut when obstacle closer than this
    obstacle_avoid_w: float = 0.45             # Yaw deflection offset when obstacle detected
    center_tolerance_norm: float = 0.10        # Centering threshold (+/- 10% of frame width)

    def __post_init__(self) -> None:
        nums = (
            self.target_distance_m, self.distance_tolerance_m, self.kp_distance, self.kd_distance,
            self.kp_yaw, self.kd_yaw, self.v_max, self.v_min_forward, self.spin_first_yaw,
            self.spin_first_exit_yaw, self.v_min_reverse, self.w_max, self.w_spin,
            self.min_pwm, self.max_speed_cap, self.obstacle_threshold_m, self.obstacle_critical_m,
            self.obstacle_avoid_w, self.center_tolerance_norm,
        )
        if not all(_is_num(v) for v in nums):
            raise ValueError("PursuitConfig numeric fields must be finite numbers")
        if self.v_max_reverse is not None and (not _is_num(self.v_max_reverse) or not -1.0 <= self.v_max_reverse < 0.0):
            raise ValueError("v_max_reverse must be None or in [-1.0, 0.0)")
        if self.target_distance_m <= 0.0 or self.distance_tolerance_m < 0.0:
            raise ValueError("target_distance_m must be > 0 and distance_tolerance_m >= 0")
        if not (0.0 <= self.min_pwm < self.max_speed_cap <= 1.0):
            raise ValueError("need 0 <= min_pwm < max_speed_cap <= 1")
        if not (self.dead_zone <= self.v_min_forward <= self.v_max <= 1.0):
            raise ValueError("need dead_zone <= v_min_forward <= v_max <= 1.0")
        if not (-1.0 <= self.v_min_reverse <= -self.dead_zone):
            raise ValueError("need -1.0 <= v_min_reverse <= -dead_zone")
        if not (self.dead_zone <= self.w_spin <= self.w_max <= 1.0):
            raise ValueError("need dead_zone <= w_spin <= w_max <= 1.0")

    @property
    def dead_zone(self) -> float:
        """Normalized command dead-zone: below this motors only whine."""
        return self.min_pwm / self.max_speed_cap if self.max_speed_cap > 0 else 0.4

    @classmethod
    def from_toml(cls, config_path=DEFAULT_PATH) -> PursuitConfig:
        raw = load(config_path)
        p = raw.get("pursuit", {})
        t = raw.get("thresholds", {})
        return cls(
            target_distance_m=float(t.get("standoff_m", 1.2)),
            distance_tolerance_m=float(t.get("standoff_tolerance_m", 0.2)),
            obstacle_threshold_m=float(t.get("obstacle_pursuit_m", 0.5)),
            kp_distance=float(p.get("kp_distance", 0.8)),
            kd_distance=float(p.get("kd_distance", 0.1)),
            kp_yaw=float(p.get("kp_yaw", 1.5)),
            kd_yaw=float(p.get("kd_yaw", 0.2)),
            v_max=float(p.get("v_max", 0.55)),
            v_min_forward=float(p.get("v_min_forward", 0.45)),
            spin_first_yaw=float(p.get("spin_first_yaw", 0.5)),
            spin_first_exit_yaw=float(p.get("spin_first_exit_yaw", 0.35)),
            v_min_reverse=float(p.get("v_min_reverse", -0.45)),
            v_max_reverse=(None if p.get("v_max_reverse") is None else float(p["v_max_reverse"])),
            w_max=float(p.get("w_max", 1.0)),
            w_spin=float(p.get("w_spin", 0.45)),
            obstacle_critical_m=float(p.get("obstacle_critical_m", 0.35)),
            obstacle_avoid_w=float(p.get("obstacle_avoid_w", 0.45)),
            center_tolerance_norm=float(p.get("center_tolerance_norm", 0.10)),
        )


@dataclass(frozen=True)
class HoldBehaviorConfig:
    """Tunable parameters for standoff hold behavior."""
    kp_yaw: float = 1.5                        # Yaw centering proportional gain
    kd_yaw: float = 0.2                        # Yaw centering derivative gain
    w_max: float = 0.8                         # Max angular speed during hold
    w_spin: float = 0.45                       # In-place spin command (exceeds dead zone 0.40)
    min_pwm: float = MIN_PWM                   # Motor dead-zone threshold (calib/motion.json)
    max_speed_cap: float = MAX_SPEED           # Speed cap on the robot (calib/motion.json)
    center_tolerance_norm: float = 0.10        # Centering requirement: within +/- 10% width
    max_recenter_time_s: float = 1.5           # Required to re-center within 1.5 s

    def __post_init__(self) -> None:
        nums = (
            self.kp_yaw, self.kd_yaw, self.w_max, self.w_spin,
            self.min_pwm, self.max_speed_cap, self.center_tolerance_norm, self.max_recenter_time_s,
        )
        if not all(_is_num(v) for v in nums):
            raise ValueError("HoldBehaviorConfig numeric fields must be finite numbers")
        if not (0.0 <= self.min_pwm < self.max_speed_cap <= 1.0):
            raise ValueError("need 0 <= min_pwm < max_speed_cap <= 1")
        if not (self.dead_zone <= self.w_spin <= self.w_max <= 1.0):
            raise ValueError("need dead_zone <= w_spin <= w_max <= 1.0")
        if self.center_tolerance_norm < 0.0 or self.max_recenter_time_s <= 0.0:
            raise ValueError("center_tolerance_norm >= 0 and max_recenter_time_s > 0 required")

    @property
    def dead_zone(self) -> float:
        """Normalized command dead-zone: below this motors only whine."""
        return self.min_pwm / self.max_speed_cap if self.max_speed_cap > 0 else 0.4

    @classmethod
    def from_toml(cls, config_path=DEFAULT_PATH) -> HoldBehaviorConfig:
        raw = load(config_path)
        h = raw.get("hold", {})
        return cls(
            kp_yaw=float(h.get("kp_yaw", 1.5)),
            kd_yaw=float(h.get("kd_yaw", 0.2)),
            w_max=float(h.get("w_max", 0.8)),
            w_spin=float(h.get("w_spin", 0.45)),
            center_tolerance_norm=float(h.get("center_tolerance_norm", 0.10)),
            max_recenter_time_s=float(h.get("max_recenter_time_s", 1.5)),
        )


@dataclass(frozen=True)
class ControllerOutput:
    """Motor commands and telemetry emitted by controllers."""
    t: float
    v: float                                   # Linear command in [-1, 1]
    w: float                                   # Angular command in [-1, 1] (positive = left)
    mode: str                                  # 'PURSUE' or 'HOLD'
    distance_error_m: float
    yaw_error: float
    is_centered: bool
    obstacle_override: bool
    event: Optional[str] = None                # 'TARGET_STATIONARY', 'TARGET_MOVING', or None


class PursuitController:
    """PD controller for target pursuit maintaining 1.2 m standoff and centering."""

    def __init__(self, config: Optional[PursuitConfig] = None):
        self.cfg = config or PursuitConfig()
        self._prev_t: Optional[float] = None
        self._prev_dist_err: Optional[float] = None
        self._prev_yaw_err: Optional[float] = None
        self._spinning = False                 # inside the spin-first band (case 4a)

    def reset(self) -> None:
        self._prev_t = None
        self._prev_dist_err = None
        self._prev_yaw_err = None
        self._spinning = False

    def compute(
        self,
        t: float,
        target_dist_m: float,
        yaw_err: float,
        obstacle_dist_m: Optional[float] = None,
        obstacle_bearing_rad: float = 0.0,
    ) -> Tuple[float, float, bool, bool]:
        """Compute (v, w, is_centered, obstacle_active).

        `target_dist_m`: measured ground distance to intruder (meters).
        `yaw_err`: centering error (positive if intruder is to the LEFT, requiring left turn w > 0).
                   Can be bearing in radians or normalized image offset (u_center - u_target)/(W/2).
        `obstacle_dist_m`: distance to closest obstacle in forward sector, or None.
        `obstacle_bearing_rad`: bearing of the obstacle (left positive).
        """
        if not _is_num(t):
            raise ValueError("timestamp must be finite")
        t = float(t)
        if self._prev_t is not None and t <= self._prev_t:
            raise ValueError(f"timestamp t={t} must be strictly greater than prev_t={self._prev_t}")
        if not (_is_num(target_dist_m) and float(target_dist_m) >= 0.0):
            raise ValueError(f"target_dist_m must be a finite non-negative number, got {target_dist_m!r}")
        if not _is_num(yaw_err):
            raise ValueError(f"yaw_err must be a finite number, got {yaw_err!r}")
        if obstacle_dist_m is not None:
            if not (_is_num(obstacle_dist_m) and float(obstacle_dist_m) >= 0.0):
                raise ValueError(f"obstacle_dist_m must be a finite non-negative number or None, got {obstacle_dist_m!r}")
        if not _is_num(obstacle_bearing_rad):
            raise ValueError(f"obstacle_bearing_rad must be a finite number, got {obstacle_bearing_rad!r}")

        target_dist_m = float(target_dist_m)
        yaw_err = float(yaw_err)
        obstacle_dist_m = None if obstacle_dist_m is None else float(obstacle_dist_m)
        obstacle_bearing_rad = float(obstacle_bearing_rad)

        dt = (t - self._prev_t) if self._prev_t is not None else 0.0
        self._prev_t = t

        # Distance error: positive means target is farther than target_distance_m -> move forward
        dist_err = target_dist_m - self.cfg.target_distance_m

        # Gate derivative term to physical camera/control intervals [0.01, 0.20] s to prevent burst spikes & gap kicks
        if 0.01 <= dt <= 0.2 and self._prev_dist_err is not None:
            d_dist = (dist_err - self._prev_dist_err) / dt
        else:
            d_dist = 0.0
        self._prev_dist_err = dist_err

        # Centering error derivative
        if 0.01 <= dt <= 0.2 and self._prev_yaw_err is not None:
            d_yaw = (yaw_err - self._prev_yaw_err) / dt
        else:
            d_yaw = 0.0
        self._prev_yaw_err = yaw_err

        # PD control
        v_raw = self.cfg.kp_distance * dist_err + self.cfg.kd_distance * d_dist
        w_raw = self.cfg.kp_yaw * yaw_err + self.cfg.kd_yaw * d_yaw

        # Obstacle override
        obstacle_active = False
        avoid_dir = -1.0 if obstacle_bearing_rad >= 0.0 else 1.0
        if obstacle_dist_m is not None and obstacle_dist_m < self.cfg.obstacle_threshold_m:
            obstacle_active = True
            w_raw += avoid_dir * self.cfg.obstacle_avoid_w

            if obstacle_dist_m < self.cfg.obstacle_critical_m:
                v_raw = min(0.0, v_raw)

        is_centered = abs(yaw_err) <= self.cfg.center_tolerance_norm
        in_standoff_band = abs(dist_err) <= self.cfg.distance_tolerance_m
        too_close = dist_err < -self.cfg.distance_tolerance_m

        # Dead zone handling for differential-drive wheel mixing:
        # Every motion command must satisfy legal(Command(v, w), ExploreSettings())
        was_spinning, self._spinning = self._spinning, False
        if in_standoff_band and is_centered and not obstacle_active:
            # 1. Standoff deadband: in band, centered, no obstacle -> stop cleanly
            v, w = 0.0, 0.0
        elif obstacle_active and obstacle_dist_m is not None and obstacle_dist_m < self.cfg.obstacle_critical_m:
            # 2. Critical obstacle (< 0.35 m): forward translation forbidden; spin strictly away from obstacle
            v = 0.0
            w_mag = max(abs(w_raw), self.cfg.w_spin)
            w = math.copysign(min(self.cfg.w_max, w_mag), avoid_dir)
        elif in_standoff_band:
            # 3. In standoff distance band (uncentered and/or non-critical obstacle): zero translation, yaw-only
            v = 0.0
            if abs(w_raw) <= 1e-6 and is_centered and not obstacle_active:
                w = 0.0
            else:
                w_mag = max(abs(w_raw), self.cfg.w_spin)
                sign_src = w_raw if abs(w_raw) > 1e-6 else (avoid_dir if obstacle_active else yaw_err)
                w = math.copysign(min(self.cfg.w_max, w_mag), sign_src)
        elif too_close:
            # 4. Target closer than standoff band (< 1.0 m): back up if v_raw < 0, else brake (never drive forward!)
            if v_raw < 0.0:
                if self.cfg.v_max_reverse is not None:
                    lo_rev = min(float(self.cfg.v_max_reverse), float(self.cfg.v_min_reverse))
                    v = max(lo_rev, min(self.cfg.v_min_reverse, v_raw))
                else:
                    v = self.cfg.v_min_reverse
                w = 0.0
            elif not is_centered:
                v = 0.0
                w_mag = max(abs(w_raw), self.cfg.w_spin)
                w = math.copysign(min(self.cfg.w_max, w_mag), w_raw if abs(w_raw) > 1e-6 else yaw_err)
            else:
                v, w = 0.0, 0.0
        elif abs(yaw_err) > (self.cfg.spin_first_exit_yaw if was_spinning else self.cfg.spin_first_yaw) and not obstacle_active:
            # 4a. Target far off-centre beyond standoff: turn in place first (no translation, no orbit)
            self._spinning = True
            v = 0.0
            w_mag = max(abs(w_raw), self.cfg.w_spin)
            w = math.copysign(min(self.cfg.w_max, w_mag), w_raw if abs(w_raw) > 1e-6 else yaw_err)
        elif v_raw <= 0.0:
            # 4b. Target beyond standoff (> 1.4 m) with derivative braking (v_raw <= 0): brake cleanly (never reverse!)
            v = 0.0
            if not is_centered or obstacle_active:
                w_mag = max(abs(w_raw), self.cfg.w_spin)
                sign_src = w_raw if abs(w_raw) > 1e-6 else (avoid_dir if obstacle_active else yaw_err)
                w = math.copysign(min(self.cfg.w_max, w_mag), sign_src)
            else:
                w = 0.0
        else:
            # 5. Translating forward: saturate within [v_min_forward, v_max]
            v = max(self.cfg.v_min_forward, min(self.cfg.v_max, v_raw))
            # Piecewise steering limit across unscaled (v + |w| <= 1) and saturated (v + |w| > 1)
            # differential-drive mixing regimes so the slower wheel stays strictly >= dead_zone:
            dead = self.cfg.dead_zone
            boundary = (1.0 + dead) / 2.0
            if v <= boundary:
                w_trans_max = max(0.0, v - dead - 0.01)
            else:
                w_trans_max = max(0.0, ((1.0 - dead) / (1.0 + dead)) * v - 0.01)
            w = math.copysign(min(abs(w_raw), w_trans_max), w_raw if abs(w_raw) > 1e-6 else yaw_err)

        # Enforce legal wheel commands for JetBot differential drive:
        # If an illegal command is ever generated, fail-safe to stop (0, 0) and log warning.
        explore_s = ExploreSettings(w_spin=self.cfg.w_spin, min_pwm=self.cfg.min_pwm, max_speed=self.cfg.max_speed_cap)
        if not legal(Command(v, w, "", ""), explore_s):
            logger.warning(
                "PursuitController generated illegal command (v=%.3f, w=%.3f); safe stop (0, 0) applied",
                v, w,
            )
            return 0.0, 0.0, is_centered, obstacle_active

        return v, w, is_centered, obstacle_active


class HoldController:
    """Standoff hold controller: strictly zero translation, yaw-only recentering overcoming dead zone."""

    def __init__(self, config: Optional[HoldBehaviorConfig] = None):
        self.cfg = config or HoldBehaviorConfig()
        self._prev_t: Optional[float] = None
        self._prev_yaw_err: Optional[float] = None
        self._entered_t: Optional[float] = None
        self._first_centered_t: Optional[float] = None
        self._uncentered_start_t: Optional[float] = None
        self._max_observed_recenter_s: float = 0.0
        self._last_recenter_duration_s: float = 0.0

    def reset(self) -> None:
        self._prev_t = None
        self._prev_yaw_err = None
        self._entered_t = None
        self._first_centered_t = None
        self._uncentered_start_t = None
        self._max_observed_recenter_s = 0.0
        self._last_recenter_duration_s = 0.0

    @property
    def max_observed_recenter_time_s(self) -> float:
        return self._max_observed_recenter_s

    @property
    def time_to_first_center_s(self) -> Optional[float]:
        if self._entered_t is not None and self._first_centered_t is not None:
            return self._first_centered_t - self._entered_t
        return None

    def compute(self, t: float, yaw_err: float) -> Tuple[float, float, bool]:
        """Compute (v, w, is_centered).

        v is ALWAYS 0.0 (strictly no translation / orbiting).
        w centers the target bbox using yaw-only rotation with dead zone compensation.
        """
        if not _is_num(t):
            raise ValueError("timestamp must be finite")
        t = float(t)
        if self._prev_t is not None and t <= self._prev_t:
            raise ValueError(f"timestamp t={t} must be strictly greater than prev_t={self._prev_t}")
        if not _is_num(yaw_err):
            raise ValueError(f"yaw_err must be a finite number, got {yaw_err!r}")
        yaw_err = float(yaw_err)

        if self._entered_t is None:
            self._entered_t = t

        dt = (t - self._prev_t) if self._prev_t is not None else 0.0
        self._prev_t = t

        # Gate derivative term to physical camera/control intervals [0.01, 0.20] s to prevent burst spikes & gap kicks
        if 0.01 <= dt <= 0.2 and self._prev_yaw_err is not None:
            d_yaw = (yaw_err - self._prev_yaw_err) / dt
        else:
            d_yaw = 0.0
        self._prev_yaw_err = yaw_err

        # Translation strictly zero
        v = 0.0

        is_centered = abs(yaw_err) <= self.cfg.center_tolerance_norm

        if is_centered:
            # Stopped: both wheels 0, strictly legal
            w = 0.0
            if self._first_centered_t is None:
                self._first_centered_t = t
            if self._uncentered_start_t is not None:
                duration = t - self._uncentered_start_t
                self._max_observed_recenter_s = max(self._max_observed_recenter_s, duration)
                self._last_recenter_duration_s = duration
                self._uncentered_start_t = None
        else:
            # Active recentering
            if self._uncentered_start_t is None:
                self._uncentered_start_t = t
            current_duration = t - self._uncentered_start_t
            self._max_observed_recenter_s = max(self._max_observed_recenter_s, current_duration)

            # Raw PD output
            w_raw = self.cfg.kp_yaw * yaw_err + self.cfg.kd_yaw * d_yaw
            # Overcome motor dead zone (0.40): commands below 0.40 only whine on JetBot
            w_mag = max(abs(w_raw), self.cfg.w_spin)
            w = math.copysign(min(self.cfg.w_max, w_mag), w_raw if abs(w_raw) > 1e-6 else yaw_err)

        explore_s = ExploreSettings(w_spin=self.cfg.w_spin, min_pwm=self.cfg.min_pwm, max_speed=self.cfg.max_speed_cap)
        if not legal(Command(v, w, "", ""), explore_s):
            logger.warning(
                "HoldController generated illegal command (v=%.3f, w=%.3f); safe stop (0, 0) applied",
                v, w,
            )
            return 0.0, 0.0, is_centered

        return v, w, is_centered


class InterceptionController:
    """Complete Phase 3 closed-loop pursuit, hold detector, and standoff hold controller."""

    def __init__(
        self,
        pursuit_cfg: Optional[PursuitConfig] = None,
        hold_behavior_cfg: Optional[HoldBehaviorConfig] = None,
        hold_detector_cfg: Optional[HoldConfig] = None,
    ):
        self.pursuit = PursuitController(pursuit_cfg)
        self.hold = HoldController(hold_behavior_cfg)
        self.detector = HoldDetector(hold_detector_cfg)
        self._mode = "PURSUE"

    @property
    def mode(self) -> str:
        return self._mode

    def reset(self) -> None:
        self.pursuit.reset()
        self.hold.reset()
        self.detector.reset()
        self._mode = "PURSUE"

    def step(
        self,
        t: float,
        robot_pose: Union[Tuple[float, float, float], Any],
        target_local_pos: Union[Tuple[float, float], Any],
        yaw_err: float,
        obstacle_dist_m: Optional[float] = None,
        obstacle_bearing_rad: float = 0.0,
    ) -> ControllerOutput:
        """Execute one control step at timestamp t."""
        if not _is_num(t):
            raise ValueError("timestamp must be finite")
        if not _is_num(yaw_err):
            raise ValueError(f"yaw_err must be a finite number, got {yaw_err!r}")
        if obstacle_dist_m is not None and (not _is_num(obstacle_dist_m) or float(obstacle_dist_m) < 0.0):
            raise ValueError(f"obstacle_dist_m must be a finite non-negative number or None, got {obstacle_dist_m!r}")
        if not _is_num(obstacle_bearing_rad):
            raise ValueError(f"obstacle_bearing_rad must be a finite number, got {obstacle_bearing_rad!r}")

        # Update ground-speed hold detector with world compensation
        hstate = self.detector.update(t, robot_pose, target_local_pos)

        # Handle mode switching based on hold detector state
        event = hstate.event
        if event == "TARGET_STATIONARY":
            self._mode = "HOLD"
            self.hold.reset()
        elif event in ("TARGET_MOVING", "TARGET_LOST") or (self._mode == "HOLD" and not hstate.in_hold):
            self._mode = "PURSUE"
            self.pursuit.reset()

        if hasattr(target_local_pos, "distance_m"):
            dist_m = float(target_local_pos.distance_m)
        elif hasattr(target_local_pos, "forward_m"):
            dist_m = math.hypot(float(target_local_pos.forward_m), float(target_local_pos.left_m))
        else:
            dist_m = math.hypot(float(target_local_pos[0]), float(target_local_pos[1]))

        dist_err = dist_m - self.pursuit.cfg.target_distance_m

        if self._mode == "HOLD":
            v, w, is_centered = self.hold.compute(t, yaw_err)
            obs_active = False
        else:
            v, w, is_centered, obs_active = self.pursuit.compute(
                t, dist_m, yaw_err, obstacle_dist_m, obstacle_bearing_rad
            )

        return ControllerOutput(
            t=t,
            v=v,
            w=w,
            mode=self._mode,
            distance_error_m=dist_err,
            yaw_error=yaw_err,
            is_centered=is_centered,
            obstacle_override=obs_active,
            event=event,
        )
