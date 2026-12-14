import numpy as np
import cv2
from tools.strike_flow_1214 import flow_feats, auc


def test_expanding_blob_has_positive_radial_flow_and_auc_orders():
    a = np.zeros((200, 200), np.uint8)
    b = np.zeros((200, 200), np.uint8)
    cv2.circle(a, (100, 100), 20, 255, -1)
    cv2.circle(b, (100, 100), 26, 255, -1)
    f = flow_feats(a, b, (60, 40, 140, 160))
    assert f is not None and f[0] > 0
    assert flow_feats(a, b, (60, 40, 70, 50)) is None
    assert auc(np.array([2.0, 3.0]), np.array([0.0, 1.0])) == 1.0
