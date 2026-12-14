"""Re-ID gate on lock changes (tools/pursue_live.py, 2026-12-11): the d3_1211 66.7 s case, where the one box left after an occlusion was the distractor."""
import numpy as np

from sentry.nav.controllers import InterceptionController
from sentry.nav.wheel_model import WheelModel
from tests.test_pursue_live import H, W, box_at, ground, undist
from tools.pursue_live import Pursuit, frame_stamps

A, B = np.eye(512, dtype=np.float32)[0], np.eye(512, dtype=np.float32)[1]     # target / distractor appearance (orthogonal unit vectors)


def new(gate):
    return Pursuit(InterceptionController(), WheelModel(), ground, undist, (W, H), reid_gate=gate)


def occlusion_handover(p):
    """Target 1 enrolled alone, then distractor 2 beside it, then only box 2 left at the target's position (the merge/occlusion frame)."""
    t = 0.0
    for _ in range(3):
        t += 0.05
        p.update(t, [(1, box_at(1.5))], appearance={1: A})
    t += 0.05
    p.update(t, [(1, box_at(1.5)), (2, box_at(1.5, u=420))], appearance={1: A, 2: B})
    p.update(t + 0.05, [(2, box_at(1.5, u=330))], appearance={2: B})
    return t + 0.05


def test_without_the_gate_the_only_box_left_is_reacquired_even_when_it_is_the_distractor():
    p = new(None)
    occlusion_handover(p)
    assert p.target_id == 2 and p.rows[-1]["event"] == "REACQUIRE"


def test_the_gate_refuses_the_distractor_and_relocks_the_target_when_it_reappears():
    p = new(dict(similarity=0.6, margin=0.05, enrol_frames=3))
    t = occlusion_handover(p)
    assert p.target_id == 1 and p.rows[-1]["event"] == "REID_REJECT"
    p.search_w = 0.5
    for k in range(1, 15):                                               # search re-lock: the distractor alone is still refused
        p.update(t + 0.05 * k, [(2, box_at(1.5, u=330))], appearance={2: B})
    assert p.target_id is None
    p.update(t + 0.8, [(2, box_at(1.2, u=330)), (7, box_at(1.8, u=200))], appearance={2: B, 7: A})
    assert p.target_id == 7                                              # the smaller box, but it matches the reference


def test_saved_frame_names_are_replayed_in_time_order_not_name_order():
    from pathlib import Path
    files = [Path(n) for n in ("10.020.jpg", "9.997.jpg", "100.000.jpg")]
    assert sorted(zip(frame_stamps(files), files))[0][1].name == "9.997.jpg"
    assert frame_stamps([Path("000001.jpg"), Path("000002.jpg")]) is None   # frame indices, not run times
    assert frame_stamps([Path("1.5.jpg"), Path("cam.x.jpg")]) is None
