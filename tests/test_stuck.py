"""Image-based stuck detection and the explorer's back-off (sentry.nav.stuck, sentry.nav.explore)."""
import numpy as np

from sentry.nav.explore import ExploreSettings, Explorer, legal
from sentry.nav.stuck import MotionGauge, StuckDetector
from sentry.perception.obstacle import ObstacleResult


def _frame(shift=0, seed=0):
    img = np.random.RandomState(seed).randint(0, 255, (480, 640, 3)).astype(np.uint8)
    return np.roll(img, shift, axis=1)


def test_gauge_still_scene_scores_low_and_a_moving_one_high():
    g = MotionGauge()
    assert g.push(0.0, _frame()) is None                       # no baseline yet
    still = g.push(0.6, _frame())
    assert still == 0.0
    moved = g.push(1.2, _frame(shift=24))
    assert moved > 20


def test_detector_needs_driving_and_a_second_of_low_score():
    d = StuckDetector(margin=0.8, hold_s=1.0, span_s=0.5)
    assert d.update(0.0, 0.1, 0.55) is False                   # no noise floor yet
    d.set_noise([1.9, 1.8, 2.0])
    assert d.noise == 1.9
    hits = [d.update(i * 0.1, 2.0, 0.55) for i in range(0, 20)]   # 1.9 s of low score while driving
    assert hits.index(True) >= 15 and sum(hits) == 1          # fires once, not before span_s + hold_s of driving
    d2 = StuckDetector()
    d2.set_noise([1.9])
    assert not any(d2.update(i * 0.1, 2.0, 0.0) for i in range(30))        # a stopped robot is not "stuck"
    assert not any(d2.update(i * 0.1, 5.0, 0.55) for i in range(30))       # picture moving: fine
    assert not any(d2.update(i * 0.1, 2.0 if i % 8 else 9.0, 0.55) for i in range(30))   # a score spike every 0.8 s resets the 1 s hold


def test_explorer_backs_off_then_turns_then_drives_and_every_command_is_legal():
    s = ExploreSettings()
    e = Explorer(s)
    obs = ObstacleResult(0.0, (), 0.0, None)                  # nothing detected: the wall is not in the detector
    assert e.step(obs, (0, 0, 0), 0.05).state == "FORWARD"
    states = []
    for k in range(60):
        c = e.step(obs, (0, 0, 0), 0.05, stuck=(k == 0))
        states.append(c.state)
        assert legal(c, s)
        if states[-1] == "BACKUP":
            assert (c.v, c.w) == (s.v_reverse, 0.0)
    assert states[0] == "BACKUP" and states[-1] == "FORWARD"
    assert states.index("TURN") > states.index("BACKUP")
    assert abs(states.count("BACKUP") * 0.05 - s.backup_s) < 0.1 and abs(states.count("TURN") * 0.05 - s.unstick_turn_s) < 0.1
