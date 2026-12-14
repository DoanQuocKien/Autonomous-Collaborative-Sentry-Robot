import numpy as np

from tools.strike_improve_1212 import GatedPrepared, OFF, features


def _s(t, box):
    return dict(t=t, t_cap=t, epoch=0, track_id=1, frame_size=(640, 480), bbox=box)


def test_drop_and_gate_flags_match_the_detector_cue():
    # 0.1 s steps: constant box, then a step toward the camera (height x1.25, bottom edge +25 px)
    samples = [_s(i * .1, (100, 10, 160, 110)) for i in range(5)] + [_s(.5, (100, 10, 160, 135))]
    F = features(samples, .5)
    assert abs(F["drop"][-1] - 25 / 125) < 1e-9 and F["drop"][0] == 0
    p = GatedPrepared(samples)
    rule = dict(OFF, measure="height", growth=.12, window_s=.3, persist=1, gate=.02, gate_w=.5)
    assert p.flags(rule).tolist() == [False] * 5 + [True]
    assert not p.flags(dict(rule, gate=.5)).any()        # drop 0.2 < 0.5
    assert not p.flags(dict(OFF, measure="width", growth=.12, window_s=.3, persist=1, gate=.02, gate_w=.5)).any()
