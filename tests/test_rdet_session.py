"""tools.rdet_session: the schedule, the phase clock and the r_det rule (no models, no robot)."""
from tools.rdet_session import SETTLE_S, build_schedule, phase_at, summarize

MARKS = (1.2, 1.8, 2.4)


def test_schedule_and_phase_clock():
    s = build_schedule(MARKS, ready_s=8, enrol_s=12, move_s=6, hold_s=8)
    assert [p[0] for p in s] == ["READY", "ENROL", "HOLD"] + ["MOVE", "HOLD"] * 2          # no MOVE to the first mark: the person already stands there
    assert s[-1][2] + s[-1][3] == 8 + 12 + 8 + 2 * 14
    assert s[phase_at(s, 0.0)][0] == "READY" and s[phase_at(s, 8.0)][0] == "ENROL" and s[phase_at(s, 20 + 6.0)][0] == "HOLD" and s[phase_at(s, 28 + 2.0)][0] == "MOVE"
    assert phase_at(s, 1000.0) is None


def rows_for(mark, sims):
    return [(SETTLE_S + 0.1 * k, "HOLD", mark, v) for k, v in enumerate(sims)]


def test_r_det_is_the_farthest_mark_with_every_nearer_mark_passing():
    thr = 0.5
    rows = rows_for(1.2, [0.8] * 30) + rows_for(1.8, [0.7] * 29 + [None]) + rows_for(2.4, [0.4] * 30)
    per, r = summarize(rows, MARKS, thr)
    assert r == 1.8 and per[1]["match_fraction"] > 0.9 and per[2]["match_fraction"] == 0.0     # a miss (no person) counts against the fraction
    per, r = summarize(rows_for(1.2, [0.4] * 30) + rows_for(1.8, [0.9] * 30), MARKS, thr)
    assert r is None                                                                          # a far pass does not count when a nearer mark failed
    per, r = summarize(rows_for(1.2, [0.9] * 5), MARKS, thr)
    assert r is None                                                                          # too few frames is not a pass
    rows = [(0.5, "HOLD", 1.2, 0.9)] * 40                                                     # frames inside the settle time are not scored
    assert summarize(rows, MARKS, thr)[0][0]["frames"] == 0
