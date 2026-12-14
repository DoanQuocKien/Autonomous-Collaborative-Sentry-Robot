import numpy as np
from tools.strike_research_1214 import features, feature_names, LR


def _s(i, h):
    return dict(t=i * 0.05, t_cap=i * 0.05, bbox=[100, 100, 100 + h / 3, 100 + h], frame_size=[640, 480])


def test_height_growth_feature_and_lr_separates():
    smp = [_s(i, 150 + (i > 10) * 10 * (i - 10)) for i in range(25)]
    X, v = features(smp)
    c = feature_names().index("g_height_0.3")
    assert v.all() and X[5, c] == 0 and X[20, c] > 0.1
    Xr = np.random.RandomState(0).randn(400, 3)
    y = Xr[:, 0] > 0
    class U: pass
    u = U(); u.X = np.hstack([Xr, np.zeros((400, 0))]); u.valid = np.ones(400, bool); u.lab = y; u.neg_mask = ~y
    z = LR().fit([u]).predict(u)
    assert (z[y] > 0).mean() > 0.9 and (z[~y] < 0).mean() > 0.9
