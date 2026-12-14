"""Phase 3 Interception Runner: connects StateMachine with HoldDetector, Pursuit/Hold controllers, and TargetQueue.

Owner: kouun-rokku (KR).
Week 6 deliverable: wires PURSUE and HOLD states to the closed-loop controllers
and hold detector, managing the transition chain from Phase 2 monitoring
(INTRUDER_QUEUED) to Phase 3 deployment, target pursuit, standoff hold,
evasion pulse, and target queue handoff.

Pure CPU logic (no sockets or hardware dependencies).
Motor command output (v, w) strictly obeys JetBot physical motor dead-zone rules:
  dead = min_pwm / max_speed = 0.40 (below which wheels stall and whine).
In HOLD: translation is strictly zero (v = 0.0), yaw-only recentering (|w| >= 0.45 or (0, 0)).
In PURSUE: forward capped at 0.55, reverse capped at -0.45, obstacle repulsion applied.
"""
from dataclasses import dataclass, field
import logging
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from sentry.app.state_machine import Command, Phase, State, StateMachine, TransitionResult
from sentry.app.target_queue import IntruderRecord, TargetQueue
from sentry.nav.controllers import (
    ControllerOutput,
    HoldBehaviorConfig,
    HoldController,
    InterceptionController,
    PursuitConfig,
    PursuitController,
)
from sentry.nav.explore import Command as NavCommand, ExploreSettings, legal
from sentry.nav.hold_detector import HoldConfig, HoldDetector, HoldState

logger = logging.getLogger("sentry.phase3")

_UNSET = object()


def _is_finite_num(x: Any) -> bool:
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(float(x))


@dataclass(frozen=True)
class Phase3Settings:
    """Configuration settings for Phase 3 runner."""
    obs_freshness_timeout_s: float = 0.25      # Commands stop if observation is older than this
    target_lost_timeout_s: float = 1.0         # Release target / exit HOLD when no observation for > 1.0 s
    evade_turn_sign_default: float = 1.0
    min_track_confidence: float = 0.30


def project_legal_command(v: float, w: float, s: ExploreSettings) -> Tuple[float, float]:
    """Project (v, w) onto the legal set satisfying ExploreSettings dead-zone constraints.

    Uses the differential-drive mix(v, w) contract from common.mixing:
    - Saturated regime (|v| + |w| > 1.0): |w| <= ((1 - dead) / (1 + dead)) * |v|
    - Unscaled regime (|v| + |w| <= 1.0): |w| <= |v| - dead
    The continuous transition between regimes occurs at |v| = (1 + dead) / 2.
    Rechecks legality and fails safe to (0.0, 0.0) if still invalid.
    """
    v, w = float(v), float(w)
    if not (math.isfinite(v) and math.isfinite(w)):
        return 0.0, 0.0
    v = max(-1.0, min(1.0, v))
    w = max(-1.0, min(1.0, w))

    cmd = NavCommand(v, w, "", "")
    if legal(cmd, s):
        return v, w

    dead = s.dead
    abs_v = abs(v)
    abs_w = abs(w)

    if abs_v < dead:
        # Cannot translate legally; either spin in place or stop cleanly
        if abs_w < dead:
            return 0.0, 0.0
        w_spin = math.copysign(max(abs_w, s.w_spin), w)
        w_spin = max(-1.0, min(1.0, w_spin))
        if legal(NavCommand(0.0, w_spin, "", ""), s):
            return 0.0, w_spin
        return 0.0, 0.0

    # Translating with abs_v >= dead
    boundary = (1.0 + dead) / 2.0
    if abs_v <= boundary:
        max_w = max(0.0, abs_v - dead)
    else:
        max_w = ((1.0 - dead) / (1.0 + dead)) * abs_v

    w_proj = math.copysign(min(abs_w, max_w), w)
    w_proj = max(-1.0, min(1.0, w_proj))

    if legal(NavCommand(v, w_proj, "", ""), s):
        return v, w_proj

    # Fallback to zero steering if numerical edge case
    if legal(NavCommand(v, 0.0, "", ""), s):
        return v, 0.0

    # Ultimate fail safe to clean stop
    return 0.0, 0.0


@dataclass
class Phase3StepResult:
    """Output summary of a single Phase 3 control tick."""
    t: float
    v: float
    w: float
    state: State
    mode: str
    active_target: Optional[str] = None
    controller_output: Optional[ControllerOutput] = None
    state_machine_transition: Optional[TransitionResult] = None
    cmd_legal: bool = True
    event_dispatched: Optional[str] = None


class Phase3Runner:
    """Coordinates StateMachine, InterceptionController, and TargetQueue in Phase 3."""

    def __init__(
        self,
        sm: Optional[StateMachine] = None,
        controller: Optional[InterceptionController] = None,
        queue: Optional[TargetQueue] = None,
        speaker: Optional[Any] = None,
        explore_settings: Optional[ExploreSettings] = None,
        settings: Optional[Phase3Settings] = None,
        target_tracker: Optional[Any] = None,
        lunge_detector: Optional[Any] = None,
        enable_lunge_detector: bool = False,
    ):
        self.sm = sm if sm is not None else StateMachine(initial_state=State.STANDBY)
        self.controller = controller if controller is not None else InterceptionController()
        self.queue = queue if queue is not None else TargetQueue()
        self.speaker = speaker
        self.explore_settings = explore_settings if explore_settings is not None else ExploreSettings()
        self.s = settings if settings is not None else Phase3Settings()
        self.target_tracker = target_tracker
        if lunge_detector is None and enable_lunge_detector:
            from sentry.perception.pose import LungeDetector
            lunge_detector = LungeDetector()
        self.lunge_detector = lunge_detector

        # Telemetry and logging
        self.prompts: List[str] = []
        self.log: List[Tuple[float, str]] = []
        self.events: List[Tuple[float, str, Any]] = []
        self.strike_log: List[Dict[str, Any]] = []

        # Internal tracking caches & identity management
        self._active_target_id: Optional[str] = None
        self._active_record: Optional[IntruderRecord] = None
        self._target_started_t = self.sm.t
        self._last_target_obs: Optional[Tuple[float, float]] = None
        self._last_target_t: Optional[float] = None
        self._last_obs_target_id: Optional[str] = None
        self._consumed_target_t: Optional[float] = None
        self._last_ctrl_v: float = 0.0
        self._last_ctrl_w: float = 0.0
        self._last_ctrl_t: Optional[float] = None
        self._last_obs_dist: Optional[float] = None
        self._last_obs_bearing: float = 0.0
        self._last_obs_t: Optional[float] = None
        self._evade_w: float = self.sm.cfg.evade_w
        if self.target_tracker is not None:
            self.target_tracker.clear_target()
        self._sync_active_target()

    def _reset_target_tracking(self) -> None:
        """Reset observation caches, dwell timer, filter history, and controllers on target identity change."""
        self._last_target_obs = None
        self._last_target_t = None
        self._last_obs_target_id = None
        self._consumed_target_t = None
        self._last_ctrl_v = 0.0
        self._last_ctrl_w = 0.0
        self._last_ctrl_t = None
        self._target_started_t = self.sm.t
        self.controller.reset()
        if self.lunge_detector is not None:
            self.lunge_detector.reset()

    def _sync_active_target(self) -> None:
        """Follow the shared machine's queue, then adopt the matching target record.

        Call from one application-owner thread, on the same clock as Phase 2.
        """
        self.queue.sync_with(self.sm, t=self.sm.t)
        curr_id = self.sm.active_target
        curr_rec = self.queue.active_target
        if curr_id != self._active_target_id or (curr_rec is not None and curr_rec is not self._active_record):
            if self.target_tracker is not None:
                self.target_tracker.clear_target()
                if curr_id is not None:
                    if curr_rec is None or curr_rec.id != curr_id:
                        raise ValueError("active target requires a matching queue record")
                    self.target_tracker.set_target_record(curr_rec)
            logger.info("Target identity handoff: %r -> %r. Clearing tracking caches.", self._active_target_id, curr_id)
            self._active_target_id = curr_id
            self._active_record = curr_rec
            self._reset_target_tracking()

    @property
    def state(self) -> State:
        return self.sm.state

    @property
    def active_target(self) -> Optional[str]:
        return self.sm.active_target

    @property
    def mode(self) -> str:
        return self.controller.mode

    def _play(self, clip: Optional[str]) -> None:
        if clip:
            self.prompts.append(clip)
            if self.speaker is not None:
                try:
                    self.speaker.play(clip)
                except Exception as e:
                    logger.warning("Failed playing audio clip %r: %s", clip, e)

    def _dispatch_event(self, name: str, t: float, data: Any = None) -> TransitionResult:
        prev = self.sm.state
        res = self.sm.handle_event(name, data=data, t=t)
        self.events.append((t, name, data))
        if res.command and res.command.play:
            self._play(res.command.play)
        if self.sm.state != prev:
            self.log.append((t, self.sm.state.value))
            logger.info("Phase 3 transition at t=%.3f: %s -> %s (event: %s)", t, prev.value, self.sm.state.value, name)
            if self.sm.state == State.EVADE:
                self.controller.reset()
            elif self.sm.state == State.PURSUE and prev in (State.SEARCH, State.STANDBY):
                self._target_started_t = float(t)
                self._consumed_target_t = None
                self._last_ctrl_v = 0.0
                self._last_ctrl_w = 0.0
                self._last_ctrl_t = None
                self.controller.reset()
        self._sync_active_target()
        return res

    def start(self, t: float = 0.0, target_id: Optional[str] = None) -> None:
        """Initialize runner and optionally start pursuing a given target."""
        if target_id is not None:
            self.enqueue_intruder(target_id, t=t)

    def enqueue_intruder(self, record_or_id: Union[IntruderRecord, Dict[str, Any], str], t: Optional[float] = None) -> TransitionResult:
        """Push a newly detected intruder from Phase 2 monitoring into TargetQueue and notify StateMachine."""
        if t is not None and not _is_finite_num(t):
            raise ValueError("enqueue timestamp must be finite")
        now = self.sm.t if t is None else float(t)
        can_accept = self.sm.phase in (Phase.MONITOR, Phase.INTERCEPT)

        if isinstance(record_or_id, IntruderRecord):
            record = record_or_id
            data = record.to_dict()
        elif isinstance(record_or_id, dict):
            raw_id = None
            for k in ("id", "target_id", "intruder_id"):
                val = record_or_id.get(k)
                if val is not None and not isinstance(val, bool) and str(val).strip() != "":
                    raw_id = str(val)
                    break
            rec_id = raw_id if raw_id is not None else ("intruder_%d" % (self.sm._target_seq + 1))
            app_vec = record_or_id.get("appearance_vector")
            data = dict(record_or_id, id=rec_id)
            record = IntruderRecord(
                id=rec_id,
                appearance_vector=app_vec,
                sector=record_or_id.get("sector", "unknown"),
                timestamp=now,
                enqueued_at=now,
                metadata=data,
            )
        else:
            if isinstance(record_or_id, bool) or not str(record_or_id).strip():
                raise ValueError("intruder id must be a non-empty string or int")
            rec_id = str(record_or_id)
            record = IntruderRecord(
                id=rec_id,
                appearance_vector=None,
                sector="unknown",
                timestamp=now,
                enqueued_at=now,
            )
            data = {"id": rec_id}

        if can_accept:
            self.queue.push(record, t=now)
        res = self._dispatch_event("INTRUDER_QUEUED", now, data=data)
        if res.ignored:                     # e.g. WAIT_CAMERA or RETRACT: nobody will serve the record, so it must not sit in the queue
            self.queue.discard(record)
            logger.warning("INTRUDER_QUEUED for %r ignored in state %s: record removed", record.id, self.sm.state.value)
        return res

    def observe_target(self, target_obs: Union[Tuple[float, float], Any], t: float, target_id: Optional[str] = None) -> None:
        """Cache fresh target position in local robot coordinates (forward_m, left_m)."""
        self._sync_active_target()
        if target_obs is None:
            self._last_target_obs = None
            self._last_target_t = None
            self._last_obs_target_id = None
            return

        if isinstance(target_id, bool) or (isinstance(target_id, str) and not target_id.strip()):
            raise ValueError("target_id must be non-empty")
        tid = target_id if target_id is not None else self.sm.active_target
        # If an observation arrives for a different target than the active target, ignore
        if tid is not None and self.sm.active_target is not None and tid != self.sm.active_target:
            return

        if not _is_finite_num(t):
            raise ValueError("observation timestamp must be finite")
        measurement_t = float(t)
        # Ignore duplicate/out-of-order measurements, including already consumed ones.
        latest_t = self._last_target_t
        if self._consumed_target_t is not None:
            latest_t = max(latest_t, self._consumed_target_t) if latest_t is not None else self._consumed_target_t
        if latest_t is not None and measurement_t <= latest_t:
            return

        if hasattr(target_obs, "forward_m") and hasattr(target_obs, "left_m"):
            raw_f, raw_l = target_obs.forward_m, target_obs.left_m
            if not (_is_finite_num(raw_f) and _is_finite_num(raw_l)):
                raise ValueError("target coordinates must be finite")
            coords = (float(raw_f), float(raw_l))
        elif hasattr(target_obs, "distance_m") and hasattr(target_obs, "bearing_rad"):
            raw_d, raw_b = target_obs.distance_m, target_obs.bearing_rad
            if not (_is_finite_num(raw_d) and _is_finite_num(raw_b)):
                raise ValueError("target distance and bearing must be finite")
            d, b = float(raw_d), float(raw_b)
            coords = (d * math.cos(b), d * math.sin(b))
        elif isinstance(target_obs, (tuple, list)) and len(target_obs) == 2:
            if not (_is_finite_num(target_obs[0]) and _is_finite_num(target_obs[1])):
                raise ValueError("target coordinates must be finite")
            coords = (float(target_obs[0]), float(target_obs[1]))
        else:
            raise ValueError(f"Unrecognized target observation format: {target_obs!r}")

        self._last_target_obs = coords
        self._last_target_t = measurement_t
        self._last_obs_target_id = tid

    def observe_obstacle(self, dist_m: Optional[float], bearing_rad: float = 0.0, t: Optional[float] = None) -> None:
        """Cache the nearest obstacle; step() uses it for obs_freshness_timeout_s after t (no t: from the next step), then forgets it."""
        if dist_m is not None and (not _is_finite_num(dist_m) or float(dist_m) < 0.0):
            raise ValueError("obstacle_dist_m must be finite and >= 0")
        if not _is_finite_num(bearing_rad):
            raise ValueError("obstacle_bearing_rad must be finite")
        if t is not None and not _is_finite_num(t):
            raise ValueError("obstacle timestamp must be finite")
        self._last_obs_dist = None if dist_m is None else float(dist_m)
        self._last_obs_bearing = float(bearing_rad)
        self._last_obs_t = None if t is None else float(t)

    def trigger_strike(self, t: float, obstacle_side: Optional[str] = None, turn_sign: Optional[float] = None) -> TransitionResult:
        """Dispatch preemptive STRIKE event triggering evasive reverse and yaw away from obstacle."""
        data = {}
        if obstacle_side is not None:
            data["obstacle_side"] = obstacle_side
        if turn_sign is not None:
            data["turn_sign"] = turn_sign
        res = self._dispatch_event("STRIKE", t, data=data)
        if not res.ignored and res.transitioned and res.command and abs(res.command.w) > 1e-3:
            self._evade_w = res.command.w
        return res

    def notify_target_exited(self, t: float, target_id: Optional[str] = None) -> TransitionResult:
        """Dispatch TARGET_EXITED event. If FIFO queue has more intruders, resumes pursuit; else searches."""
        data = {"id": target_id or self.sm.active_target}
        res = self._dispatch_event("TARGET_EXITED", t, data=data)

        return res

    def step(
        self,
        t: float,
        robot_pose: Tuple[float, float, float],
        target_pos: Optional[Union[Tuple[float, float], Any]] = None,
        obstacle_dist_m: Optional[float] = None,
        obstacle_bearing_rad: float = 0.0,
        *,
        target_bbox: Any = _UNSET,
        target_keypoints_xy: Optional[Any] = None,
        target_keypoints_conf: Optional[Any] = None,
        frame_size: Optional[Tuple[int, int]] = None,
        t_cap: Optional[float] = None,
        track_id: int = 0,
        epoch: int = 0,
        t_det_in: Optional[float] = None,
    ) -> Tuple[float, float]:
        """Execute one control step at timestamp t -> (v, w) legal motor command."""
        if not _is_finite_num(t):
            raise ValueError("step timestamp must be finite")
        t = float(t)
        # 1. Synchronize target identity & update StateMachine ticks
        self._sync_active_target()
        prev_sm_state = self.sm.state
        tick_res = self.sm.tick(t)
        if tick_res.command and tick_res.command.play:
            self._play(tick_res.command.play)
        if self.sm.state != prev_sm_state:
            self.log.append((t, self.sm.state.value))
            if self.sm.state == State.PURSUE and prev_sm_state in (State.SEARCH, State.STANDBY):
                self._target_started_t = t
                self._consumed_target_t = None
                self.controller.reset()

        self._sync_active_target()
        curr_state = self.sm.state

        # 2. Update observations: track observation arrival explicitly
        if target_pos is not None:
            self.observe_target(target_pos, t)
        if obstacle_dist_m is not None:
            self.observe_obstacle(obstacle_dist_m, obstacle_bearing_rad, t)
        elif not _is_finite_num(obstacle_bearing_rad):
            raise ValueError("obstacle_bearing_rad must be finite")

        # A cached obstacle expires like a target observation does: one close obstacle frame used to stop pursuit for the rest of the run.
        if self._last_obs_dist is not None:
            if self._last_obs_t is None:
                self._last_obs_t = t
            if not 0.0 <= t - self._last_obs_t <= self.s.obs_freshness_timeout_s:
                self._last_obs_dist, self._last_obs_bearing, self._last_obs_t = None, 0.0, None

        obs_dist = self._last_obs_dist if obstacle_dist_m is None else float(obstacle_dist_m)
        obs_bearing = self._last_obs_bearing if obstacle_dist_m is None else float(obstacle_bearing_rad)

        # If in SEARCH and a fresh new target observation arrived for active_target, promote SEARCH -> PURSUE
        if curr_state == State.SEARCH and self.active_target is not None and self._last_target_obs is not None:
            search_obs_age = (t - self._last_target_t) if self._last_target_t is not None else float("inf")
            if (self._last_obs_target_id == self.active_target
                    and 0.0 <= search_obs_age <= self.s.obs_freshness_timeout_s
                    and (self._consumed_target_t is None or self._last_target_t > self._consumed_target_t)):
                self._dispatch_event("TARGET_FOUND", t, data={"target_id": self.active_target})
                curr_state = self.sm.state

        # 2b. Evaluate kinematic lunge cue when a camera frame observation is supplied
        pending_strike_entry: Optional[Dict[str, Any]] = None
        if self.lunge_detector is not None and target_bbox is not _UNSET:
            if t_cap is not None and not _is_finite_num(t_cap):
                raise ValueError("t_cap must be finite")
            if t_det_in is not None and not _is_finite_num(t_det_in):
                raise ValueError("t_det_in must be finite")
            cue_t = float(t_cap) if t_cap is not None else t
            det_in = float(t_det_in) if t_det_in is not None else t
            tid_key = (self.active_target, int(track_id)) if self.active_target is not None else int(track_id)
            lunge_res = self.lunge_detector.update(
                cue_t,
                target_bbox,
                track_id=tid_key,
                epoch=int(epoch),
                frame_size=frame_size,
                keypoints_xy=target_keypoints_xy,
                keypoints_conf=target_keypoints_conf,
            )
            if lunge_res.strike:
                if self.sm.state == State.SEARCH and self.active_target is not None:
                    self._dispatch_event("TARGET_FOUND", t, data={"target_id": self.active_target})
                side = None
                if obs_dist is not None:
                    side = "left" if obs_bearing > 0.0 else ("right" if obs_bearing < 0.0 else None)
                tr = self.trigger_strike(t=t, obstacle_side=side)
                curr_state = self.sm.state
                pending_strike_entry = {
                    "t": t,
                    "t_cap": cue_t,
                    "t_det_in": det_in,
                    "epoch": int(epoch),
                    "track_id": int(track_id),
                    "active_target": self.active_target,
                    "area_growth": round(float(lunge_res.area_growth), 4),
                    "interval_s": lunge_res.interval_s,
                    "ankle_rise_fraction": round(float(lunge_res.ankle_rise_fraction), 4),
                    "reason": lunge_res.reason,
                    "accepted": bool(not tr.ignored and tr.transitioned and tr.state == State.EVADE),
                    "ignored_reason": self.sm.ignored_events[-1].reason if (tr.ignored and self.sm.ignored_events) else None,
                    "state": curr_state.value,
                }

        # 3. State-specific motor execution
        v, w = 0.0, 0.0

        if curr_state == State.STANDBY:
            # Standby mode: stationary monitoring
            v, w = 0.0, 0.0

        elif curr_state == State.EVADE:
            # Evasion pulse: reverse at max speed and yaw away from obstacle
            v = self.sm.cfg.evade_v
            w = self._evade_w

        elif curr_state in (State.PURSUE, State.HOLD):
            target_obs = self._last_target_obs
            obs_age = (
                (t - self._last_target_t)
                if (self._last_target_t is not None and target_obs is not None)
                else float("inf")
            )
            target_is_fresh = (
                target_obs is not None
                and self._last_obs_target_id == self.active_target
                and 0.0 <= obs_age <= self.s.obs_freshness_timeout_s
            )

            is_new_obs = (
                target_is_fresh
                and (self._consumed_target_t is None or self._last_target_t > self._consumed_target_t)
            )
            # Check the previous consumed sample before the new one can hide a gap.
            previous_age = t - (self._consumed_target_t if self._consumed_target_t is not None else self._target_started_t)
            lost_to_search = False
            if (curr_state == State.PURSUE and not target_is_fresh
                    and previous_age > self.s.target_lost_timeout_s):
                self._dispatch_event("TRACK_LOST", t)
                self.controller.reset()
                v, w = 0.0, 0.0
                lost_to_search = True
            elif curr_state == State.HOLD and previous_age > self.s.target_lost_timeout_s:
                logger.info(
                    "Target %r lost while in HOLD (age=%.2fs > %.2fs); releasing HOLD -> PURSUE",
                    self.active_target, previous_age, self.s.target_lost_timeout_s,
                )
                self._dispatch_event("TARGET_MOVING", t)
                curr_state = self.sm.state
                self.controller.reset()

            if not lost_to_search:
                if is_new_obs and target_obs is not None:
                    # Genuinely new target observation: step closed-loop controller & update HoldDetector
                    fwd_m, left_m = target_obs
                    yaw_err = math.atan2(left_m, max(1e-6, fwd_m))

                    ctrl_out = self.controller.step(
                        t=self._last_target_t,
                        robot_pose=robot_pose,
                        target_local_pos=(fwd_m, left_m),
                        yaw_err=yaw_err,
                        obstacle_dist_m=obs_dist,
                        obstacle_bearing_rad=obs_bearing,
                    )

                    self._consumed_target_t = self._last_target_t

                    # Check if hold detector triggered mode changes
                    if ctrl_out.event == "TARGET_STATIONARY" and curr_state == State.PURSUE:
                        self._dispatch_event("TARGET_STATIONARY", t)
                        curr_state = self.sm.state

                    elif (ctrl_out.event in ("TARGET_MOVING", "TARGET_LOST") or ctrl_out.mode == "PURSUE") and curr_state == State.HOLD:
                        self._dispatch_event("TARGET_MOVING", t)
                        curr_state = self.sm.state

                    # Emitted command depending on resolved state:
                    if curr_state == State.HOLD:
                        v = 0.0
                        w = ctrl_out.w
                    else:
                        v = ctrl_out.v
                        w = ctrl_out.w

                    self._last_ctrl_v = v
                    self._last_ctrl_w = w
                    self._last_ctrl_t = t

                elif target_is_fresh:
                    # No new observation this tick, but recent observation is still fresh (<= 0.25s).
                    # Do NOT call HoldDetector (prevents false stationary dwell accumulation).
                    # Coast with the latest valid controller command.
                    if curr_state == State.HOLD:
                        v = 0.0
                        w = self._last_ctrl_w
                    else:
                        v = self._last_ctrl_v
                        w = self._last_ctrl_w
                else:
                    # Target is not observed or observation has become stale: stop cleanly
                    v, w = 0.0, 0.0

        elif curr_state == State.SEARCH:
            steady = self.sm._steady_command()
            v, w = steady.v, steady.w
            if v > 0.0 and obs_dist is not None:
                pcfg = self.controller.pursuit.cfg
                avoid_dir = -1.0 if obs_bearing >= 0.0 else 1.0
                if obs_dist < pcfg.obstacle_critical_m:
                    v = 0.0
                    w = avoid_dir * self.explore_settings.w_spin
                elif obs_dist < pcfg.obstacle_threshold_m:
                    w = avoid_dir * pcfg.obstacle_avoid_w

        # 4. Enforce JetBot motor dead-zone legality
        v, w = project_legal_command(v, w, self.explore_settings)
        if pending_strike_entry is not None:
            pending_strike_entry["t_cmd"] = float(t)
            pending_strike_entry["det_in_to_cmd_ms"] = round((float(t) - pending_strike_entry["t_det_in"]) * 1000.0, 3)
            pending_strike_entry["cmd_v"] = round(v, 4)
            pending_strike_entry["cmd_w"] = round(w, 4)
            self.strike_log.append(pending_strike_entry)
        return v, w
