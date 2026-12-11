"""tools/strike_rule_1211: the default GrowthRule is the live LungeDetector, and the fast scorer equals the harness."""
import logging

from sentry.app.strike_eval import (evaluate_false_triggers, evaluate_onsets, generate_synthetic_lunge_burst_stream,
                                    generate_synthetic_walking_stream)
from sentry.perception.pose import LungeDetector, LungeSettings
from tools.strike_rule_1211 import GrowthRule, Prepared, fast_score

logging.disable(logging.CRITICAL)


def _stream():
    s = generate_synthetic_walking_stream(duration_s=20.0) + [
        dict(x, t=x["t"] + 21.0) for x in generate_synthetic_lunge_burst_stream()]
    for x in s:
        x["frame_size"] = (640, 480)            # the synthetic boxes touch the border: exercises edge_cut resets
    return s


def test_default_rule_is_the_live_detector():
    det, rule = LungeDetector(LungeSettings()), GrowthRule()
    s = _stream()
    live = [det.update(x["t"], x["bbox"], frame_size=x["frame_size"]).strike for x in s]
    ours = [rule(x["t"], x) for x in s]
    assert live == ours and sum(live) > 0


def test_fast_scorer_matches_harness():
    s = _stream()
    onsets = [26.0, 36.0, 46.0]
    for r in (dict(measure="area", growth=0.4, window_s=0.1, persist=1),
              dict(measure="height", growth=0.1, window_s=0.3, persist=2)):
        fast = fast_score(r, [Prepared(s, onsets)], [Prepared(s, ivals=[(0.0, 20.0)])])
        rule = GrowthRule(**r)
        flags = [dict(x, strike=rule(x["t"], x)) for x in s]
        on = evaluate_onsets(flags, onsets)
        fp = evaluate_false_triggers(flags, negative_intervals=[(0.0, 20.0)])
        assert fast["matched"] == on["matched_onsets"]
        assert fast["false_triggers"] == fp["evade_entries"]
