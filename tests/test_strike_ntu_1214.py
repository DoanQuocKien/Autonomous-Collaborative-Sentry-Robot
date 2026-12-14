import numpy as np
from tools.strike_ntu_1214 import clip_samples, CAMERA_FREE
from tools import strike_research_1214 as R


def test_clip_samples_and_features_shape():
    rng = np.random.RandomState(0)
    kp = np.tile(rng.rand(17, 2) * 100 + 100, (1, 12, 1, 1)).reshape(1, 12, 17, 2)
    s = clip_samples(dict(keypoint=kp, keypoint_score=np.ones((1, 12, 17))))
    assert len(s) == 12 and s[0]["bbox"][2] > s[0]["bbox"][0]
    X, valid = R.features(s)
    assert X.shape == (12, len(R.feature_names())) and valid.all()
    assert all(R.feature_names()[i] not in ("h_norm", "bottom_norm") for i in CAMERA_FREE)
