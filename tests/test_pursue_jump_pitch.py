"""Motion-consistency gate and --auto-pitch (tools/pursue_live.py, 2026-12-12): the d3_1211 39.2 s id transfer and the person-based pitch audit."""
import math

from sentry.nav.controllers import InterceptionController
from sentry.nav.wheel_model import WheelModel
from sentry.perception.person_tilt import AutoPitch
from tests.test_person_tilt import geometry, person
from tests.test_pursue_live import H, W, box_at, ground, undist
from tools.pursue_live import Pursuit

GATE = dict(distance_m=0.55, max_dt_s=0.25, hold_s=1.0, range_m=1.6)


def new(gate):
    return Pursuit(InterceptionController(), WheelModel(), ground, undist, (W, H), jump_gate=gate)


def walk(p, dists, t0=0.0, dt=0.05, tid=5):
    for i, d in enumerate(dists):
        p.update(t0 + dt * i, [(tid, box_at(d))])
    return t0 + dt * len(dists)


def test_a_floor_jump_of_the_held_id_drops_the_target_and_locks_nobody_for_hold_s():
    p = new(GATE)
    t = walk(p, [2.0, 1.98, 1.96, 1.94])
    assert p.target_id == 5
    p.update(t, [(5, box_at(1.2))])                                      # a lone person: box-bottom jitter, not an id transfer
    assert p.target_id == 5
    two = lambda d: [(5, box_at(d)), (8, box_at(2.5, u=500))]
    p.update(t + 0.05, two(1.2))
    assert p.target_id == 5
    t += 0.1
    p.update(t, two(2.0))                                                # 0.8 m in 0.05 s with a second person in view: another person's legs under the same id
    assert p.target_id is None and p.rows[-1]["event"] == "JUMP_REJECT"
    p.update(t + 0.5, [(9, box_at(1.2))])
    assert p.target_id is None                                           # inside hold_s
    p.update(t + 1.1, [(9, box_at(1.2))])
    assert p.target_id == 9


def test_normal_walking_and_the_gate_off_are_untouched():
    p = new(GATE)
    walk(p, [2.0 - 0.02 * i for i in range(40)])                         # 0.4 m/s
    assert p.target_id == 5 and all(r["event"] != "JUMP_REJECT" for r in p.rows)
    q = new(None)
    t = walk(q, [2.0, 1.98])
    q.update(t, [(5, box_at(1.2))])
    assert q.target_id == 5


def test_far_jitter_beyond_range_m_is_not_a_jump():
    p = new(GATE)
    two = lambda d: [(5, box_at(d)), (8, box_at(3.0, u=500, h=100))]
    p.update(0.0, two(2.4))
    p.update(0.05, two(1.7))                                             # 0.7 m jump but both ends beyond range_m
    assert p.target_id == 5


def test_a_gap_longer_than_max_dt_is_not_a_jump():
    p = new(GATE)
    t = walk(p, [2.0, 1.98])
    p.update(t + 0.6, [(5, box_at(1.2))])
    assert p.target_id == 5


def test_auto_pitch_logs_always_and_applies_only_when_confident_and_in_band():
    truth = geometry(-10.0)

    def run(registered, apply, n=30):
        g = geometry(registered)
        ap, out = AutoPitch(g, apply=apply), []
        for i in range(n):
            out.append(ap.update(*person(truth, 2.0 + 0.02 * i, 0.1)))
        return g, out
    g, out = run(-9.0, apply=False)                                      # log only: the live geometry never moves, the columns are filled
    assert math.isclose(math.degrees(g.pitch), -9.0) and out[-1]["pitch_conf"] == 1 and abs(out[-1]["pitch_est_deg"] + 10.0) < 0.2
    assert out[2]["pitch_conf"] == 0 and out[-1]["pitch_reg_deg"] == -9.0   # N consecutive frames first
    g, out = run(-9.0, apply=True, n=120)                                # applied: smoothed towards -10, in the band
    assert -10.1 < math.degrees(g.pitch) < -9.0 and math.degrees(g.pitch) != -9.0
    g, out = run(-2.0, apply=True)                                       # truth is 8 deg from the registered pitch: outside the +-6 deg band, logged but not applied
    assert math.isclose(math.degrees(g.pitch), -2.0) and out[-1]["pitch_conf"] == 0 and abs(out[-1]["pitch_est_deg"] + 10.0) < 0.5
    ap = AutoPitch(geometry(-9.0))
    assert ap.update(None, None, None)["pitch_run"] == 0
