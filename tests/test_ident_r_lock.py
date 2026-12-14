"""Agent R helpers: AUC, the switch-counting rule, the gate rule on fake tracks, and shape-preserving robot-view synthesis (no data needed)."""
import numpy as np

from tools.ident_r_lock import auc, make_gate, score_seq, simulate
from tools.ident_r_synth import OPS, SEED, upper


def test_auc_and_switch_rule():
    assert auc(np.array([1.0, 2.0]), np.array([0.0, 0.5])) == 1.0
    assert auc(np.array([1.0]), np.array([1.0])) == 0.5
    D = [dict(y=1), dict(y=0)]
    F = [(float(k), [(1, (0, 0, 10, 10), 0), (2, (50, 0, 60, 10), 1)]) for k in range(6)]
    # target, target, distractor (x2), unlocked gap, target: two switches (there and back); the gap is skipped
    seq = [1, 1, 2, 2, None, 1]
    r = score_seq(F, D, seq)
    assert r["switches"] == 2 and abs(r["wrong"] - 0.4) < 1e-9


def test_gate_refuses_low_cosine_and_takes_the_clear_winner():
    ref = np.array([1.0, 0.0])
    V = np.array([[1.0, 0.0], [0.0, 1.0]])
    trs = [(1, (0, 0, 10, 10), 0), (2, (5, 0, 15, 10), 1)]
    F = [(0.0, trs), (0.1, trs)]
    D = [dict(y=1), dict(y=0)]
    seq = simulate(F, D, V, ref, make_gate(0.6, 0.05))
    assert seq == [1, 1]
    seq = simulate(F, D, V, np.array([0.5, 0.5]) / np.linalg.norm([0.5, 0.5]), make_gate(0.6, 0.05))
    assert seq == [None, None]        # both at cos 0.707 with margin 0: no clear winner


def test_synth_ops_keep_a_valid_image():
    rng = np.random.RandomState(SEED)
    img = (np.random.RandomState(0).rand(120, 60, 3) * 255).astype(np.uint8)
    for name, fn in OPS.items():
        for o in fn(img, rng):
            assert o.dtype == np.uint8 and o.ndim == 3 and min(o.shape[:2]) >= 8, name
    assert upper(img, 0.45).shape[0] == 54
