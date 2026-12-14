"""Robot-view lock recipe (sentry/perception/lock_recipe.py + the recipe branch of tools.pursue_live.Pursuit): off = the old behaviour."""
import numpy as np

from sentry.nav.controllers import InterceptionController
from sentry.nav.wheel_model import WheelModel
from sentry.perception.lock_recipe import RelativeScorer, load_galleries, top_crop
from tests.test_pursue_live import H, W, box_at, ground, undist
from tools.pursue_live import COLS, Pursuit

A, B = np.array([1.0, 0.0]), np.array([0.0, 1.0])
GATE = dict(similarity=0.6, margin=0.05, enrol_frames=3)


def test_top_crop_fraction_min_height_and_clipped_head():
    assert top_crop((10, 100, 60, 300), 0.45, 480) == (10.0, 100.0, 60.0, 190.0)
    assert top_crop((10, 100, 60, 110), 0.45, 480)[3] == 108.0          # at least 8 px, like ident_r_synth.upper
    assert top_crop((10, 2, 60, 300), 0.45, 480) is None                 # top edge clipped: no head
    assert top_crop((10, 100, 60, 600), 0.5, 480)[3] == 290.0            # the box bottom is clamped to the image
    assert top_crop((10, 100, 60, 300), 0.0, 480) is None and top_crop((10, 100, 10, 300), 0.45, 480) is None


def test_relative_score_with_and_without_a_distractor_gallery_and_ema():
    v = np.array([0.8, 0.6])
    s = RelativeScorer({"t": A[None], "d": B[None]}, "t", alpha=0.5)
    r = s.score(1, v)
    assert abs(r["abs"] - 0.8) < 1e-6 and abs(r["rel"] - 0.2) < 1e-6 and abs(r["rel_ema"] - 0.2) < 1e-6
    r = s.score(1, np.array([1.0, 0.0]))                                  # rel 1.0: EMA = 0.5 * 0.2 + 0.5 * 1.0
    assert abs(r["rel_ema"] - 0.6) < 1e-6
    assert s.score(2, v, update=False)["rel_ema"] == s.score(2, v)["rel_ema"]
    solo = RelativeScorer({"t": A[None]}, "t").score(1, v)
    assert solo["rel"] is None and solo["rel_ema"] is None and abs(solo["abs"] - 0.8) < 1e-6
    assert RelativeScorer({"t": A[None], "d": B[None]}).pick_target(np.array([[0.1, 1.0]])) == "d"


def test_load_galleries(tmp_path):
    np.savez(tmp_path / "p1.npz", embeddings=np.array([[2.0, 0.0]]))
    np.savez(tmp_path / "p2.npz", gal=np.array([[0.0, 3.0]]))
    g = load_galleries(tmp_path)
    assert sorted(g) == ["p1", "p2"] and np.allclose(g["p1"], [[1, 0]]) and np.allclose(g["p2"], [[0, 1]])


def new(recipe):
    return Pursuit(InterceptionController(), WheelModel(), ground, undist, (W, H), reid_gate=GATE, recipe=recipe)


def handover(p):
    """The target (id 1, vector A) is alone and enrolled, then only the distractor (id 2, vector B) is left in view -> the gate decides."""
    t = 0.0
    for _ in range(5):
        t += 0.05
        p.update(t, [(1, box_at(1.5))], appearance={1: A})
    p.update(t + 0.05, [(1, box_at(1.5)), (2, box_at(1.5, u=420))], appearance={1: A, 2: B})
    p.update(t + 0.10, [(2, box_at(1.5, u=330))], appearance={2: B})
    return p


def test_recipe_gate_refuses_the_distractor_and_logs_the_decision():
    for rec in (None, dict(scorer=RelativeScorer({"t": A[None], "d": B[None]}, "t"), relative=True, rel_min=0.0, rel_margin=0.0, probe_frac=0.45),
                dict(scorer=RelativeScorer({"t": A[None]}, "t"), relative=True, rel_min=0.0, rel_margin=0.0, probe_frac=0.45)):
        p = handover(new(rec))
        assert p.target_id == 1 and p.rows[-1]["event"] == "REID_REJECT"      # same outcome as the plain gate
    last = p.rows[-1]
    assert last["probe_frac"] == 0.45 and last["reid_gate"] == "abs_low" and last["lock_state"] == "LOST"
    assert all(c in COLS for c in ("probe_frac", "reid_abs", "reid_rel", "reid_rel_ema", "reid_gate", "lock_state"))


def test_recipe_relative_rejects_a_box_that_matches_another_enrolled_person_better():
    # both boxes pass the absolute gate (0.8 / 0.7 vs 0.6) but the second looks more like enrolled person d: relative score negative
    s = RelativeScorer({"t": np.array([[1.0, 0.0, 0.0]]), "d": np.array([[0.0, 1.0, 0.0]])}, "t")
    p = new(dict(scorer=s, relative=True, rel_min=0.0, rel_margin=0.0, probe_frac=0.45))
    p._ref = np.array([1.0, 0.0, 0.0])
    p._rs = {7: s.score(7, np.array([0.7, 0.9, 0.0])), 8: s.score(8, np.array([0.9, 0.2, 0.0]))}
    assert not p._recipe_ok(7) and p._gate_note == "rel_low"
    assert p._recipe_ok(8) and p._gate_note == "ok_rel"
    p.recipe["relative"] = False                                           # absolute gate: 7 loses to 8 on the margin
    assert not p._recipe_ok(7) and p._gate_note == "margin"
