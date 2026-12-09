"""Tests for Phase 3 Interception Runner and Phase 2 -> Phase 3 event chain.

Owner: kouun-rokku (KR).
Week 6 deliverable (Implementation Plan §5):
- Tests T0 for the Phase 2 -> Phase 3 event chain.
- PURSUE/HOLD wired to HoldDetector and closed-loop controllers.
- Multi-target FIFO queue handoff upon TARGET_EXITED.
- STRIKE evasion preempting PURSUE/HOLD and auto-resuming.
- 100% legal motor commands satisfying JetBot motor dead zone.
"""
import math
import pytest

from sentry.app.phase3_runner import Phase3Runner, Phase3Settings
from sentry.app.state_machine import State, StateMachine
from sentry.app.target_queue import IntruderRecord, TargetQueue
from sentry.nav.controllers import (
    HoldBehaviorConfig,
    InterceptionController,
    PursuitConfig,
)
from sentry.nav.explore import Command as NavCommand, ExploreSettings, legal
from sentry.nav.hold_detector import HoldConfig


class MockSpeaker:
    def __init__(self):
        self.played = []

    def play(self, clip: str):
        self.played.append(clip)


@pytest.fixture
def explore_settings():
    return ExploreSettings()


@pytest.fixture
def runner():
    speaker = MockSpeaker()
    sm = StateMachine(initial_state=State.STANDBY, t0=0.0)
    queue = TargetQueue()
    ctrl = InterceptionController(
        pursuit_cfg=PursuitConfig(target_distance_m=1.2, kp_distance=1.0, kp_yaw=2.0),
        hold_behavior_cfg=HoldBehaviorConfig(kp_yaw=2.0, w_max=0.8, max_recenter_time_s=1.5),
        hold_detector_cfg=HoldConfig(speed_threshold_mps=0.1, dwell_time_s=2.0, exit_speed_mps=0.2, min_samples=5, min_window_span_s=0.2),
    )
    return Phase3Runner(
        sm=sm,
        controller=ctrl,
        queue=queue,
        speaker=speaker,
    )


def test_standby_stationary_monitoring(runner, explore_settings):
    """In STANDBY without active intruder, robot stays stationary with zero commands."""
    assert runner.state == State.STANDBY
    v, w = runner.step(t=1.0, robot_pose=(0.0, 0.0, 0.0))
    assert v == 0.0 and w == 0.0
    assert legal(NavCommand(v, w, "", ""), explore_settings)


def test_phase2_to_phase3_intruder_queued_activates_pursue(runner, explore_settings):
    """Phase 2 INTRUDER_QUEUED event triggers deploy -> PURSUE and audio prompt."""
    res = runner.enqueue_intruder("intruder_alpha", t=1.0)
    assert res.state == State.PURSUE
    assert runner.state == State.PURSUE
    assert runner.active_target == "intruder_alpha"
    assert "intruder_detected" in runner.prompts

    # Target walking ahead at 2.5 m (beyond 1.2 m standoff) -> positive forward velocity
    v, w = runner.step(t=1.05, robot_pose=(0.0, 0.0, 0.0), target_pos=(2.5, 0.0))
    assert v > 0.40
    assert abs(w) < 0.1
    assert legal(NavCommand(v, w, "", ""), explore_settings)


def test_pursuit_to_standoff_hold_on_stationary_dwell(runner, explore_settings):
    """When target stops for > 2.0s, HoldDetector dispatches TARGET_STATIONARY -> HOLD with v=0."""
    runner.enqueue_intruder("target_1", t=0.0)
    assert runner.state == State.PURSUE

    t = 0.0
    dt = 0.05
    # Target moving forward from (1.5, 0.0)
    target_x = 1.5
    for _ in range(20): # 1.0 s moving at 0.3 m/s
        t += dt
        target_x += 0.3 * dt
        v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(target_x, 0.0))
        assert runner.state == State.PURSUE
        assert legal(NavCommand(v, w, "", ""), explore_settings)

    # Target stops at target_x for 2.5 s
    hold_entered = False
    for _ in range(50): # 2.5 s stopped
        t += dt
        v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(target_x, 0.0))
        assert legal(NavCommand(v, w, "", ""), explore_settings)
        if runner.state == State.HOLD:
            hold_entered = True
            # In HOLD: translation must be strictly 0.0 (no orbit)
            assert v == 0.0

    assert hold_entered
    assert runner.state == State.HOLD
    assert "hold_position" in runner.prompts


def test_standoff_hold_yaw_recentering_within_tolerance(runner, explore_settings):
    """In HOLD, yaw-only commands recenter target without translation."""
    runner.enqueue_intruder("target_offset", t=0.0)
    t = 0.0
    dt = 0.05

    # Target stationary with an angular offset (+Y is left, bearing > 0)
    target_pos = (1.5, 0.3)
    for _ in range(50): # 2.5 s dwell to trigger HOLD
        t += dt
        v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=target_pos)
        assert legal(NavCommand(v, w, "", ""), explore_settings)

    assert runner.state == State.HOLD
    # Translation must be zero
    assert v == 0.0
    # Yaw command should turn left (positive w) or stop cleanly if centered
    if w != 0.0:
        assert w >= 0.40 # overcomes dead zone


def test_hold_hysteresis_resumes_pursue_when_target_moves(runner, explore_settings):
    """When target accelerates past 0.2 m/s, HoldDetector emits TARGET_MOVING -> resumes PURSUE."""
    runner.enqueue_intruder("target_1", t=0.0)
    t = 0.0
    dt = 0.05
    target_x = 1.5

    # 1. Drive into HOLD (stationary for 2.2 s)
    for _ in range(45):
        t += dt
        runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(target_x, 0.0))

    assert runner.state == State.HOLD

    # 2. Creep at 0.12 m/s in hysteresis band [0.1, 0.2]: should stay in HOLD
    for _ in range(15):
        t += dt
        target_x += 0.12 * dt
        v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(target_x, 0.0))
        assert runner.state == State.HOLD
        assert v == 0.0

    # 3. Accelerate past 0.25 m/s: should trigger TARGET_MOVING -> PURSUE
    pursue_resumed = False
    for _ in range(20):
        t += dt
        target_x += 0.35 * dt
        v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(target_x, 0.0))
        assert legal(NavCommand(v, w, "", ""), explore_settings)
        if runner.state == State.PURSUE:
            pursue_resumed = True
            assert v > 0.40

    assert pursue_resumed
    assert runner.state == State.PURSUE


def test_multi_target_fifo_queue_and_exit_handoff(runner, explore_settings):
    """Multiple intruders: T1 pursued while T2 waits in FIFO; upon T1 exit, T2 is engaged."""
    runner.enqueue_intruder("intruder_T1", t=1.0)
    assert runner.state == State.PURSUE
    assert runner.active_target == "intruder_T1"

    # Second intruder arrives at door while T1 is active
    res2 = runner.enqueue_intruder("intruder_T2", t=2.0)
    assert runner.state == State.PURSUE # Still pursuing T1
    assert runner.active_target == "intruder_T1"
    assert len(runner.queue) == 1

    # T1 exits the room -> StateMachine transitions to SEARCH for next target in queue (T2)
    res_exit = runner.notify_target_exited(t=5.0)
    assert runner.state == State.SEARCH
    assert runner.active_target == "intruder_T2"

    # Vision re-acquires T2 in the room -> transitions back to PURSUE
    res_found = runner._dispatch_event("TARGET_FOUND", t=6.0)
    assert runner.state == State.PURSUE
    assert runner.active_target == "intruder_T2"

    # T2 exits with no remaining queued targets -> transitions to STANDBY (Spec §4.6)
    res_exit2 = runner.notify_target_exited(t=10.0)
    assert runner.state == State.STANDBY
    assert runner.active_target is None


def test_strike_event_preempts_to_evade_and_resumes_pursuit(runner, explore_settings):
    """Preemptive strike trigger causes reverse/yaw evade pulse (400 ms) and returns to PURSUE."""
    runner.enqueue_intruder("target_strike", t=0.0)
    assert runner.state == State.PURSUE

    # Step at t=1.0 s
    v, w = runner.step(t=1.0, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.5, 0.0))
    assert runner.state == State.PURSUE

    # Lunge attack detected at t=1.2 s, obstacle on the left -> yaw right (negative w)
    res_strike = runner.trigger_strike(t=1.2, obstacle_side="left")
    assert runner.state == State.EVADE

    # During evasion: reverse velocity (-1.0) and turn away from obstacle
    v_ev, w_ev = runner.step(t=1.25, robot_pose=(0.0, 0.0, 0.0))
    assert runner.state == State.EVADE
    assert v_ev == -1.0
    assert w_ev < 0.0 # turned right away from left obstacle
    assert legal(NavCommand(v_ev, w_ev, "", ""), explore_settings)

    # 400 ms duration expires at t=1.65 s -> auto-resumes PURSUE
    runner.step(t=1.65, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.5, 0.0))
    assert runner.state == State.PURSUE


def test_obstacle_repulsion_during_pursuit(runner, explore_settings):
    """Foreground obstacle at 0.45 m deflects pursuit path away from obstacle."""
    runner.enqueue_intruder("target_obs", t=0.0)
    # Obstacle on the right (-0.2 rad bearing, since left is positive) at 0.45 m (< 0.5 m threshold)
    v, w = runner.step(
        t=1.0,
        robot_pose=(0.0, 0.0, 0.0),
        target_pos=(2.0, 0.0),
        obstacle_dist_m=0.45,
        obstacle_bearing_rad=-0.2,
    )
    assert legal(NavCommand(v, w, "", ""), explore_settings)
    # Should steer left (positive deflection offset) away from right obstacle
    assert w > 0.0


def test_target_disappearance_after_single_sample_does_not_hold_or_keep_driving(runner, explore_settings):
    """Regression test for Review Item 1 (HNHL):
    Enqueue A at t=0, observe (2,0) once at t=0.1, then step t=0.2..2.8 with no further observations.
    Runner must stop when observation becomes stale (t=1.0) and must NOT promote cached observation
    to trigger TARGET_STATIONARY/HOLD at t=2.5.
    """
    runner.enqueue_intruder("intruder_A", t=0.0)
    assert runner.state == State.PURSUE

    # Single real observation at t=0.1
    v_first, w_first = runner.step(t=0.1, robot_pose=(0.0, 0.0, 0.0), target_pos=(2.0, 0.0))
    assert v_first > 0.40  # Initial pursuit drive

    # Step without further observations:
    # At t=1.0 s (> 0.25 s freshness timeout), runner must stop cleanly (0, 0), not drive forward 0.55
    v_1s, w_1s = runner.step(t=1.0, robot_pose=(0.0, 0.0, 0.0), target_pos=None)
    assert v_1s == 0.0 and w_1s == 0.0
    assert runner.state == State.PURSUE

    # Continue stepping up to t=2.8 s: HoldDetector must never trigger TARGET_STATIONARY / HOLD
    t = 1.0
    while t < 2.85:
        t = round(t + 0.1, 2)
        v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=None)
        assert v == 0.0 and w == 0.0
        assert runner.state != State.HOLD, f"HOLD was falsely triggered at t={t} from a single observation!"
        assert legal(NavCommand(v, w, "", ""), explore_settings)

    assert "hold_position" not in runner.prompts


def test_fifo_handoff_clears_caches_and_requires_fresh_observation_for_new_target(runner, explore_settings):
    """Regression test for Review Item 2 (HNHL):
    After observing A at (2,0), enqueue B, exit A, dispatch TARGET_FOUND for B, then step without B observation.
    Active target is B, but output must be clean stop (0,0) instead of (0.55,0) using A's cached (2,0).
    """
    runner.enqueue_intruder("target_A", t=0.0)
    runner.step(t=0.1, robot_pose=(0.0, 0.0, 0.0), target_pos=(2.0, 0.0))
    runner.enqueue_intruder("target_B", t=0.2)
    assert runner.active_target == "target_A"

    # Exit A -> SEARCH for B
    runner.notify_target_exited(t=0.3)
    assert runner.state == State.SEARCH
    assert runner.active_target == "target_B"

    # Vision dispatches TARGET_FOUND for B -> PURSUE
    runner._dispatch_event("TARGET_FOUND", t=0.4, data={"target_id": "target_B"})
    assert runner.state == State.PURSUE
    assert runner.active_target == "target_B"

    # Step at t=0.5 without observation for target B
    v, w = runner.step(t=0.5, robot_pose=(0.0, 0.0, 0.0), target_pos=None)
    # Output must NOT use A's cached (2,0) position; must stop safely
    assert v == 0.0 and w == 0.0
    assert legal(NavCommand(v, w, "", ""), explore_settings)

    # Now observe B fresh at (1.8, 0.1) -> pursuit engages normally
    v_b, w_b = runner.step(t=0.6, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.8, 0.1))
    assert v_b > 0.40
    assert legal(NavCommand(v_b, w_b, "", ""), explore_settings)


def test_fifo_handoff_while_t1_in_hold(runner, explore_settings):
    """Regression test for Review Item 2 (HNHL):
    Target T1 enters HOLD. T2 is enqueued. T1 exits. T2 becomes active while unseen.
    Ensures controllers/hold state are reset and unseen T2 does not inherit T1's hold state.
    """
    runner.enqueue_intruder("T1", t=0.0)
    t = 0.0
    dt = 0.05
    for _ in range(50):  # 2.5 s stationary -> HOLD
        t += dt
        runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.5, 0.0))

    assert runner.state == State.HOLD

    # T2 enqueued while T1 in HOLD
    t += dt
    runner.enqueue_intruder("T2", t=t)

    # T1 exits
    t += dt
    runner.notify_target_exited(t=t)
    assert runner.state == State.SEARCH
    assert runner.active_target == "T2"

    # T2 found -> transitions to PURSUE
    t += dt
    runner._dispatch_event("TARGET_FOUND", t=t, data={"target_id": "T2"})
    assert runner.state == State.PURSUE

    # Step without T2 observation: robot must stop, not move
    t += dt
    v, w = runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=None)
    assert v == 0.0 and w == 0.0
    assert legal(NavCommand(v, w, "", ""), explore_settings)


def test_command_projection_recovers_known_case_v055_w03():
    """Regression test for Review Item 3 (HNHL):
    v = 0.55, w = 0.3 with standard ExploreSettings (dead=0.40).
    Previous formula projected to w=0.235714 (for which legal() was False).
    New projector must produce legal output with inner wheel >= dead zone.
    """
    from sentry.app.phase3_runner import project_legal_command
    s = ExploreSettings()
    v_proj, w_proj = project_legal_command(0.55, 0.3, s)
    cmd = NavCommand(v_proj, w_proj, "", "")
    assert legal(cmd, s), f"Projected command (v={v_proj}, w={w_proj}) failed legal check!"
    # Unscaled regime: |w| <= |v| - dead = 0.55 - 0.40 = 0.15
    assert abs(w_proj) <= 0.15 + 1e-6


def test_motor_command_projector_legality_sweep():
    """Regression test for Review Item 3 (HNHL):
    Exhaustively sweep (v, w) across forward, reverse, spin, and custom settings.
    Guarantees 100% legal output regardless of controller input.
    """
    from sentry.app.phase3_runner import project_legal_command
    settings_configs = [
        ExploreSettings(),  # default: dead=0.40, w_spin=0.45
        ExploreSettings(min_pwm=0.15, max_speed=0.30),  # dead=0.50
        ExploreSettings(min_pwm=0.09, max_speed=0.30),  # dead=0.30
        ExploreSettings(min_pwm=0.10, max_speed=0.25),  # dead=0.40
    ]

    for s in settings_configs:
        for v_int in range(-10, 11):
            for w_int in range(-10, 11):
                v_in = v_int / 10.0
                w_in = w_int / 10.0
                v_out, w_out = project_legal_command(v_in, w_in, s)
                cmd = NavCommand(v_out, w_out, "", "")
                assert legal(cmd, s), (
                    f"Failed legality with s.dead={s.dead:.3f}: input ({v_in}, {w_in}) "
                    f"projected to ({v_out}, {w_out})"
                )


@pytest.mark.parametrize('external', [False, True])
def test_hold_reacquisition_after_no_tick_gap(runner, external):
    runner.enqueue_intruder('A', t=0.0)
    for i in range(1, 61):
        runner.step(i * .05, (0, 0, 0), (1.5, 0))
    assert runner.state == State.HOLD
    assert runner.mode == 'HOLD'

    if external:
        runner.observe_target((3, 0), t=5, target_id='A')
        command = runner.step(5, (0, 0, 0))
    else:
        command = runner.step(5, (0, 0, 0), (3, 0))
    assert runner.state == State.PURSUE
    assert runner.mode == 'PURSUE'
    assert command[0] > .4
    for i in range(1, 20):
        runner.step(5 + i * .05, (0, 0, 0), (3 + i * .02, 0))
        assert runner.state == State.PURSUE
        assert runner.mode == 'PURSUE'


def test_external_observation_consumed_once_at_measurement_time(runner, monkeypatch):
    runner.enqueue_intruder('A', t=0)
    calls = []
    original = runner.controller.step

    def record(**kwargs):
        calls.append(kwargs['t'])
        return original(**kwargs)

    monkeypatch.setattr(runner.controller, 'step', record)
    runner.observe_target((2, 0), t=.1, target_id='A')
    assert runner.step(.15, (0, 0, 0))[0] > .4
    runner.step(.2, (0, 0, 0))
    # Re-delivery and out-of-order frames cannot restart dwell or change the command.
    runner.observe_target((1, 0), t=.1, target_id='A')
    runner.observe_target((1, 0), t=.05, target_id='A')
    runner.observe_target((1, 0), t=.25, target_id='B')
    runner.step(.25, (0, 0, 0))
    assert calls == [.1]
    runner.observe_target((2, 0), t=.3, target_id='A')
    assert runner.step(.35, (0, 0, 0))[0] > .4
    assert calls == [.1, .3]
    assert runner.step(.6, (0, 0, 0)) == (0, 0)


def test_external_observations_can_enter_hold(runner):
    runner.enqueue_intruder('A', t=0)
    for i in range(1, 61):
        runner.observe_target((1.5, 0), t=i * .05, target_id='A')
        runner.step(i * .05 + .01, (0, 0, 0))
    assert runner.state == State.HOLD
    assert runner.mode == 'HOLD'


@pytest.mark.parametrize('measurement_t', [.1, 1.1])
def test_stale_or_future_external_observation_cannot_drive(runner, measurement_t):
    runner.enqueue_intruder('A', t=0)
    runner.observe_target((2, 0), t=measurement_t, target_id='A')
    assert runner.step(1, (0, 0, 0)) == (0, 0)
    assert runner.controller.detector._last_t is None


@pytest.mark.parametrize('bad', [float('nan'), float('inf'), -float('inf')])
@pytest.mark.parametrize('axis', [0, 1])
def test_nonfinite_motor_command_stops_before_saturation(bad, axis):
    from sentry.app.phase3_runner import project_legal_command
    command = [.55, .3]
    command[axis] = bad
    assert project_legal_command(*command, ExploreSettings()) == (0, 0)


def test_detector_gap_release_reconciles_runner_mode(runner):
    # The detector may have a shorter gap timeout than the runner's HOLD policy.
    runner.s = Phase3Settings(target_lost_timeout_s=10)
    runner.enqueue_intruder('A', t=0)
    for i in range(1, 61):
        runner.step(i * .05, (0, 0, 0), (1.5, 0))
    assert runner.state == State.HOLD
    runner.step(5, (0, 0, 0), (3, 0))
    assert runner.mode == 'PURSUE'
    assert runner.state == State.PURSUE


def test_one_obstacle_frame_does_not_stop_pursuit_forever(runner):
    """Audit 2026-11-15: the cached obstacle never expired, so one frame at 0.30 m held v = 0 for the rest of the run."""
    runner.enqueue_intruder("t_block", t=0.0)
    v, _ = runner.step(t=1.0, robot_pose=(0.0, 0.0, 0.0), target_pos=(3.0, 0.0), obstacle_dist_m=0.30)
    assert v <= 0.0
    v, _ = runner.step(t=1.1, robot_pose=(0.0, 0.0, 0.0), target_pos=(3.0, 0.0))
    assert v <= 0.0                                   # still fresh (0.25 s): a detector that skips one frame does not release it
    for i in range(2, 8):
        v, _ = runner.step(t=1.0 + 0.1 * i, robot_pose=(0.0, 0.0, 0.0), target_pos=(3.0, 0.0))
    assert v > 0.0 and runner._last_obs_dist is None
    runner.observe_obstacle(0.30)                     # no timestamp: counted from the next step
    v, _ = runner.step(t=2.0, robot_pose=(0.0, 0.0, 0.0), target_pos=(3.0, 0.0))
    assert v <= 0.0


@pytest.mark.parametrize("has_observation", [True, False])
def test_lost_pursuit_dispatches_search_once_and_preserves_active_record(runner, has_observation):
    runner.enqueue_intruder("A", t=0.)
    if has_observation:
        assert runner.step(.1, (0, 0, 0), (3, 0))[0] > 0
    assert runner.step(.4, (0, 0, 0)) == (0, 0)
    assert runner.state == State.PURSUE
    assert runner.step(1.2, (0, 0, 0)) == (0, 0)
    assert runner.state == State.SEARCH and runner.queue.active.id == "A"
    assert runner.sm.history[-1].command.actions == ("target_lost", "plan_search")
    runner.step(1.3, (0, 0, 0))
    assert [e[1] for e in runner.events].count("TRACK_LOST") == 1


def test_fresh_late_reacquisition_does_not_trigger_search(runner):
    runner.enqueue_intruder("A", t=0.)
    runner.step(.1, (0, 0, 0), (3, 0))
    assert runner.step(3., (0, 0, 0), (4, 0))[0] > 0
    assert runner.state == State.PURSUE


def test_search_timeout_tick_advances_record_queue_and_clears_target_cache(runner):
    from dataclasses import replace
    runner.sm.cfg = replace(runner.sm.cfg, search_timeout_s=.5)
    runner.enqueue_intruder("A", t=0.)
    runner.enqueue_intruder("B", t=.1)
    runner.step(.2, (0, 0, 0), (3, 0))
    runner.step(1.3, (0, 0, 0))
    assert runner.state == State.SEARCH and runner.queue.active.id == "A"
    assert runner.step(1.9, (0, 0, 0)) == (0, 0)
    assert runner.active_target == runner.queue.active.id == "B"
    assert [r.id for r in runner.queue.all_dropped()] == ["A"]
    assert runner._last_target_obs is None and len(runner.queue.all_history()) == 2


def test_strike_preempts_hold_resets_controller_and_enforces_cooldown(runner, explore_settings):
    """STRIKE during HOLD enters EVADE, resets HoldDetector, resumes PURSUE after 0.4 s, and enforces 1.0 s cooldown."""
    runner.enqueue_intruder("T1", t=0.0)
    t = 0.0
    for _ in range(50):  # 2.5 s stationary -> HOLD
        t = round(t + 0.05, 3)
        runner.step(t=t, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.5, 0.0))
    assert runner.state == State.HOLD and runner.mode == "HOLD"

    # Strike from HOLD with obstacle on left -> yaw right (w < 0)
    t_strike = round(t + 0.05, 3)
    res1 = runner.trigger_strike(t=t_strike, obstacle_side="left")
    assert res1.state == State.EVADE and not res1.ignored

    # Ignored strike during EVADE (with opposite side) must NOT flip _evade_w or extend EVADE
    res_mid = runner.trigger_strike(t=round(t_strike + 0.15, 3), obstacle_side="right")
    assert res_mid.ignored and res_mid.state == State.EVADE
    v_ev, w_ev = runner.step(t=round(t_strike + 0.25, 3), robot_pose=(0.0, 0.0, 0.0))
    assert v_ev == -1.0 and w_ev < 0.0
    assert legal(NavCommand(v_ev, w_ev, "", ""), explore_settings)

    # Complete 0.40 s evade pulse -> PURSUE with reset controller (not stuck in HOLD)
    t_end = round(t_strike + 0.45, 3)
    v_res, w_res = runner.step(t=t_end, robot_pose=(0.0, 0.0, 0.0), target_pos=(2.2, 0.0))
    assert runner.state == State.PURSUE and runner.mode == "PURSUE"
    assert v_res > 0.40
    assert legal(NavCommand(v_res, w_res, "", ""), explore_settings)

    # Strike inside 1.0 s cooldown is ignored and leaves PURSUE uninterrupted
    res_cool = runner.trigger_strike(t=round(t_end + 0.50, 3), obstacle_side="right")
    assert res_cool.ignored and runner.state == State.PURSUE

    # Strike after 1.0 s cooldown succeeds
    res_ok = runner.trigger_strike(t=round(t_end + 1.05, 3), obstacle_side="right")
    assert not res_ok.ignored and runner.state == State.EVADE
    v_ev2, w_ev2 = runner.step(t=round(t_end + 1.10, 3), robot_pose=(0.0, 0.0, 0.0))
    assert v_ev2 == -1.0 and w_ev2 > 0.0


def test_intruder_refused_by_the_machine_leaves_no_orphan_record(runner):
    """Audit 2026-12-09 Q1: INTRUDER_QUEUED is ignored outside STANDBY/Phase 3 (here RETRACT); the record must not stay queued."""
    runner.sm._enter(State.RETRACT, 0.0)
    res = runner.enqueue_intruder("late_intruder", t=1.0)
    assert res.ignored and len(runner.queue) == 0 and runner.queue.active_target is None
    runner.sm._enter(State.STANDBY, 2.0)
    runner.enqueue_intruder("ok_intruder", t=3.0)
    assert runner.sm.active_target == "ok_intruder" and runner.queue.active_target.id == "ok_intruder"


def test_refused_reentry_leaves_the_earlier_record(runner):
    """A WAIT_CAMERA machine refuses INTRUDER_QUEUED: only the new submission is rolled back (HNHL review of #164)."""
    runner.queue.push(IntruderRecord(id="X", appearance_vector=None, sector="unknown", timestamp=1.0, enqueued_at=1.0), t=1.0)
    runner.sm.state = State.WAIT_CAMERA
    res = runner.enqueue_intruder("X", t=2.0)
    assert res.ignored
    assert [r.timestamp for r in runner.queue.all_history()] == [1.0]
    assert runner.queue.peek().timestamp == 1.0


def test_phase3_runner_lunge_detector_triggers_evade_on_lunge_not_walking(explore_settings):
    """Phase3Runner(enable_lunge_detector=True) dispatches STRIKE -> EVADE on lunge bbox growth,
    ignores normal walking, preserves history across non-camera 50 Hz ticks, and resets on target handoff."""
    speaker = MockSpeaker()
    sm = StateMachine(initial_state=State.STANDBY, t0=0.0)
    r = Phase3Runner(sm=sm, speaker=speaker, enable_lunge_detector=True)
    r.enqueue_intruder("T1", t=0.0)
    assert r.state == State.PURSUE

    frame_sz = (640, 480)
    # 1. Normal walking frames (50 ms camera frames interleaved with 20 ms control ticks without target_bbox)
    walk_boxes = [
        (0.05, (280.0, 180.0, 360.0, 340.0), 2.4),  # area = 80 * 160 = 12,800
        (0.10, (277.0, 175.0, 363.0, 345.0), 2.2),  # area = 86 * 170 = 14,620 (+14%)
        (0.15, (274.0, 170.0, 366.0, 350.0), 2.0),  # area = 92 * 180 = 16,560 (+29% over 0.10 s, < 40%)
    ]
    for t_cam, bbox, dist in walk_boxes:
        v, w = r.step(t=t_cam, robot_pose=(0.0, 0.0, 0.0), target_pos=(dist, 0.0),
                      target_bbox=bbox, frame_size=frame_sz, t_cap=t_cam, track_id=1)
        assert r.state == State.PURSUE and v > 0.0
        assert legal(NavCommand(v, w, "", ""), explore_settings)
        # Non-camera control tick 20 ms later (target_bbox omitted -> _UNSET, must NOT wipe LungeDetector baseline)
        v2, w2 = r.step(t=round(t_cam + 0.02, 3), robot_pose=(0.0, 0.0, 0.0))
        assert r.state == State.PURSUE
        assert legal(NavCommand(v2, w2, "", ""), explore_settings)
    assert r.strike_log == []

    # 2. Target handoff T1 -> T2 resets LungeDetector so T2's initial larger box cannot trigger a false strike
    r.enqueue_intruder("T2", t=0.18)
    r.notify_target_exited(t=0.20)
    r._dispatch_event("TARGET_FOUND", t=0.21, data={"target_id": "T2"})
    assert r.active_target == "T2" and r.state == State.PURSUE
    r.step(t=0.22, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.5, 0.0),
           target_bbox=(240.0, 120.0, 400.0, 420.0), frame_size=frame_sz, t_cap=0.22, track_id=2)
    assert r.state == State.PURSUE and r.strike_log == []

    # 3. Genuine lunge on T2 (>40% area growth within 100 ms, even with an interleaved non-camera tick!)
    r.step(t=0.40, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.9, 0.0),
           target_bbox=(280.0, 180.0, 360.0, 340.0), frame_size=frame_sz, t_cap=0.40, track_id=2)
    r.step(t=0.43, robot_pose=(0.0, 0.0, 0.0))  # non-camera tick preserves 0.40 s baseline
    v_ev, w_ev = r.step(
        t=0.48, robot_pose=(0.0, 0.0, 0.0), target_pos=(1.3, 0.0),
        obstacle_dist_m=0.42, obstacle_bearing_rad=0.25,  # left obstacle -> yaw right (w < 0)
        target_bbox=(260.0, 140.0, 380.0, 380.0),         # area = 120 * 240 = 28,800 (+125% in 80 ms)
        frame_size=frame_sz, t_cap=0.48, track_id=2, t_det_in=0.475,
    )
    assert r.state == State.EVADE
    assert "alarm" in speaker.played
    assert v_ev == -1.0 and w_ev < 0.0
    assert legal(NavCommand(v_ev, w_ev, "", ""), explore_settings)
    assert len(r.strike_log) == 1
    entry = r.strike_log[0]
    assert entry["accepted"] is True
    assert entry["active_target"] == "T2"
    assert entry["area_growth"] > 0.40
    assert entry["t_det_in"] == pytest.approx(0.475)
    assert entry["t_cmd"] == pytest.approx(0.48)
    assert entry["det_in_to_cmd_ms"] == pytest.approx(5.0, abs=1e-3)


def test_phase3_runner_search_reacquisition_obstacle_safety_and_queue_guards(explore_settings):
    """Regression tests for Phase3Runner audit findings:
    1. Enqueue in WAIT_CAMERA is ignored cleanly without orphaning records in TargetQueue.
    2. Dict with target_id (no 'id') synchronizes TargetQueue and StateMachine IDs cleanly.
    3. SEARCH -> TARGET_FOUND -> PURSUE after >1.0 s search does NOT bounce back to SEARCH on non-camera ticks.
    4. Fresh target_pos during SEARCH automatically dispatches TARGET_FOUND -> PURSUE.
    5. SEARCH FOLLOW step respects critical obstacles.
    6. Ignored cooldown STRIKE on the same tick as TRACK_LOST is still recorded in strike_log.
    """
    sm_wait = StateMachine(initial_state=State.WAIT_CAMERA, t0=0.0)
    r_wait = Phase3Runner(sm=sm_wait)
    res_ign = r_wait.enqueue_intruder("early_guest", t=0.5)
    assert res_ign.ignored and len(r_wait.queue) == 0

    sm = StateMachine(initial_state=State.STANDBY, t0=0.0)
    r = Phase3Runner(sm=sm, enable_lunge_detector=True)
    r.enqueue_intruder({"target_id": "bob"}, t=0.0)
    assert r.active_target == "bob" and r.queue.active_target.id == "bob"
    r.enqueue_intruder({"target_id": "alice"}, t=0.2)

    # Hand off to alice -> enters SEARCH at t=0.5; search lasts 3.5 s (> 1.0 s target_lost_timeout_s)
    r.notify_target_exited(t=0.5)
    assert r.state == State.SEARCH and r.active_target == "alice"

    # During SEARCH FOLLOW, critical obstacle at 0.25 m stops forward motion and turns away legally
    r._dispatch_event("PLAN_READY", t=1.0)
    v_obs, w_obs = r.step(t=1.1, robot_pose=(0.0, 0.0, 0.0), obstacle_dist_m=0.25, obstacle_bearing_rad=0.2)
    assert v_obs == 0.0 and w_obs < 0.0
    assert legal(NavCommand(v_obs, w_obs, "", ""), explore_settings)

    # Fresh target_pos at t=4.0 automatically promotes SEARCH -> PURSUE, and a 50 Hz tick at t=4.02 stays in PURSUE!
    v_p, w_p = r.step(t=4.0, robot_pose=(0.0, 0.0, 0.0), target_pos=(2.2, 0.0))
    assert r.state == State.PURSUE and v_p > 0.40
    v_tick, _ = r.step(t=4.02, robot_pose=(0.0, 0.0, 0.0))
    assert r.state == State.PURSUE and v_tick > 0.40

    # Trigger EVADE at t=4.10..4.50, then let target observation go stale >1.0 s so t=5.15 triggers TRACK_LOST
    # at the exact same tick a cooldown-ignored lunge arrives -> strike_log must still record the ignored strike!
    r.trigger_strike(t=4.10)
    r.step(t=4.55, robot_pose=(0.0, 0.0, 0.0))  # EVADE -> PURSUE (cooldown until 5.50+)
    assert r.state == State.PURSUE
    frame_sz = (640, 480)
    r.step(t=5.00, robot_pose=(0.0, 0.0, 0.0), target_bbox=(280.0, 180.0, 360.0, 340.0), frame_size=frame_sz, t_cap=5.00, track_id=2)
    r.step(t=5.08, robot_pose=(0.0, 0.0, 0.0), target_bbox=(255.0, 130.0, 385.0, 390.0), frame_size=frame_sz, t_cap=5.08, track_id=2)
    assert r.state == State.SEARCH  # last target_pos was at t=4.0 -> >1.0 s stale -> TRACK_LOST
    assert len(r.strike_log) == 1 and r.strike_log[0]["accepted"] is False

