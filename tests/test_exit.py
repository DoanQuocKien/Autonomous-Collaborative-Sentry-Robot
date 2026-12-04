from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from sentry.app.exit_monitor import dispatch_target_exit
from sentry.perception.exit import DoorGate, ExitDetector, ExitSettings, door_anchor
from sentry.perception.tracker import PersonTrack, TrackingResult


def vector(axis=0):
    v = np.zeros(512, np.float32)
    v[axis] = 1
    return v


def detector():
    d = ExitDetector(DoorGate((.5, .1), (.5, .9), (.2, .5)))
    d.set_target('T1', vector(), 'test:model-hash')
    return d


def frame(t, x, *, epoch=0, tid=7, embedding=None, others=(), y=.5, model='test:model-hash'):
    b = (x*640-25, y*480-40, x*640+25, y*480+40)
    p = PersonTrack(tid, epoch, b, .9, vector() if embedding is None else embedding)
    return TrackingResult(t, (p,)+tuple(others), None, 'UNSET', model, epoch)


def test_observed_outward_crossing_matches_identity_and_emits_once():
    d = detector()
    assert d.update(frame(0, .2), (640, 480), 0) is None
    assert d.update(frame(.2, .35), (640, 480), 1) is None
    hit = d.update(frame(.4, .6), (640, 480), 2)
    assert hit.name == 'TARGET_EXITED' and hit.target_id == 'T1'
    assert hit.displacement == pytest.approx(.4) and hit.duration_s == .4
    assert d.update(frame(.6, .7), (640, 480), 3) is None


@pytest.mark.parametrize('xs', [(.7, .6, .2), (.2, .3, .4), (.6, .65, .7), (.4, .49, .51)])
def test_entry_approach_outside_only_or_jitter_do_not_exit(xs):
    d = detector()
    assert all(d.update(frame(i*.2, x), (640, 480), i) is None for i, x in enumerate(xs))


@pytest.mark.parametrize('change', ['wrong_identity', 'ambiguous', 'track', 'epoch', 'gap', 'resize', 'reconnect', 'duplicate', 'cropped', 'outside_portal'])
def test_broken_evidence_does_not_bridge_a_crossing(change):
    d = detector()
    d.update(frame(0, .2), (640, 480), 0)
    d.update(frame(.2, .35), (640, 480), 1)
    candidate, size, seq, reconnects = frame(.4, .6), (640, 480), 2, 0
    if change == 'wrong_identity':
        candidate = frame(.4, .6, embedding=vector(1))
    elif change == 'ambiguous':
        p = PersonTrack(8, 0, (400, 100, 450, 180), .9, vector())
        candidate = frame(.4, .6, others=(p,))
    elif change == 'track':
        candidate = frame(.4, .6, tid=8)
    elif change == 'epoch':
        candidate = frame(.4, .6, epoch=1)
    elif change == 'gap':
        candidate = frame(2, .6)
    elif change == 'resize':
        size = (800, 600)
    elif change == 'reconnect':
        reconnects = 1
    elif change == 'duplicate':
        seq = 1
    elif change == 'cropped':
        candidate = replace(candidate, tracks=(replace(candidate.tracks[0], xyxy=(0, 20, 600, 400)),))
    elif change == 'outside_portal':
        candidate = frame(.4, .6, y=.96)
    assert d.update(candidate, size, seq, reconnects) is None


def test_no_person_does_not_imply_exit_and_model_spaces_cannot_mix():
    d = detector()
    d.update(frame(0, .2), (640, 480), 0)
    empty = replace(frame(.2, .6), tracks=())
    assert d.update(empty, (640, 480), 1) is None
    assert d.update(frame(.4, .6), (640, 480), 2) is None
    with pytest.raises(ValueError, match='model/hash'):
        d.update(frame(.6, .7, model='different:hash'), (640, 480), 3)


def test_top_center_handles_bottom_crop_with_explicit_gate_calibration():
    gate = DoorGate((.5, .1), (.5, .9), (.2, .5))
    legacy = detector()
    close_view = ExitDetector(gate, ExitSettings(anchor='top_center'))
    close_view.set_target('T1', vector(), 'test:model-hash')
    for seq, x in enumerate((.20, .35, .62)):
        result = frame(seq*.2, x)
        person = result.tracks[0]
        box = (*person.xyxy[:3], 480)
        result = replace(result, tracks=(replace(person, xyxy=box),))
        assert legacy.update(result, (640, 480), seq) is None
        event = close_view.update(result, (640, 480), seq)
        assert (event is not None) == (seq == 2)
    assert legacy.reason == 'target_box_clipped'
    assert door_anchor((100, 25, 200, 400), (640, 480), 'top_center') == door_anchor((100, 25, 200, 480), (640, 480), 'top_center')
    assert door_anchor((0, 25, 200, 480), (640, 480), 'top_center') is None
    assert door_anchor((100, 0, 200, 480), (640, 480), 'top_center') is None


def test_clipped_rival_still_counts_against_identity_margin():
    d = detector()
    for seq, x in enumerate((.20, .35, .62)):
        rival = PersonTrack(8, 0, (420, 80, 540, 480), .9, vector())
        result = frame(seq*.2, x, others=(rival,) if seq == 2 else ())
        assert d.update(result, (640, 480), seq) is None
    assert d.reason == 'identity_ambiguous'


def test_gate_orientation_is_measured_not_hardcoded_and_endpoints_are_finite():
    gate = DoorGate((.1, .5), (.9, .5), (.5, .8))
    assert gate.locate((.5, .8))[0] > 0
    assert gate.locate((.5, .2))[0] < 0
    assert gate.locate((0, .2))[1] is False
    with pytest.raises(ValueError):
        DoorGate((.5, .5), (.5, .5), (.1, .1))
    with pytest.raises(ValueError):
        DoorGate((0, 0), (1, 1), (.5, .5))
    with pytest.raises(ValueError):
        ExitSettings(max_gap_s=3)


def test_bridge_only_dispatches_for_active_target():
    d = detector()
    hit = None
    for i, x in enumerate((.2, .35, .6)):
        hit = d.update(frame(i*.2, x), (640, 480), i)
    calls = []
    runner = SimpleNamespace(sm=SimpleNamespace(active_target='T2'),
        notify_target_exited=lambda t, target_id: calls.append((t, target_id)))
    assert dispatch_target_exit(hit, runner) is None and not calls
    runner.sm.active_target = 'T1'
    dispatch_target_exit(hit, runner)
    assert calls == [(.4, 'T1')]
