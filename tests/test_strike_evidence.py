from dataclasses import replace

import pytest

from sentry.app.strike_eval import StrikeEvalConfig, evaluate_false_triggers, evaluate_onsets


def test_two_frames_ten_minutes_apart_are_not_ten_minutes_of_walking():
    r = evaluate_false_triggers([dict(t=0, strike=False), dict(t=600, strike=False)])
    assert r['duration_s'] == 0 and r['unobserved_gap_count'] == 1
    assert r['false_triggers_per_5min'] is None and r['t1_passed'] is False


def test_dense_observation_segments_exclude_gap_and_epoch_join():
    rows = [dict(t=t, strike=False, epoch=epoch) for t, epoch in [(0, 0), (.05, 0), (30, 1), (30.05, 1)]]
    r = evaluate_false_triggers(rows)
    assert r['duration_s'] == pytest.approx(.1)
    assert r['unobserved_gap_count'] == 1 and not r['protocol_complete']


def test_low_cadence_does_not_validate_a_100ms_detector_window():
    cfg = replace(StrikeEvalConfig(), min_neg_duration_s=2)
    r = evaluate_false_triggers([dict(t=float(i), strike=False) for i in range(4)], cfg=cfg)
    assert r['duration_s'] == 3 and not r['cadence_supports_strike_window'] and not r['t1_passed']


def test_one_trigger_cannot_match_two_onsets_and_sustained_flags_form_one_event():
    r = evaluate_onsets([dict(t=1, strike=True)], [1, 1.1])
    assert r['matched_onsets'] == 1 and r['recall'] == .5
    r = evaluate_onsets([dict(t=1+i*.05, strike=True) for i in range(10)], [1, 1.2])
    assert r['trigger_events'] == 1 and r['matched_onsets'] == 1


def test_detector_is_reset_for_each_independent_evaluation():
    class Detector:
        def __init__(self):
            self.seen = 100
        def reset(self):
            self.seen = 0
        def __call__(self, t, row):
            self.seen += 1
            return self.seen == 2
    d = Detector()
    rows = [dict(t=i*.05) for i in range(10)]
    evaluate_false_triggers(rows, detector=d)
    assert evaluate_onsets(rows, [.05], detector=d)['matched_onsets'] == 1
    with pytest.raises(ValueError):
        evaluate_onsets(rows, [float('nan')])
