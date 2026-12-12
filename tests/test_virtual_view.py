import numpy as np

from sentry.perception.virtual_view import load_fisheye, render_esp_view


def test_render_shape_and_centre_mapping():
    K, D, size = load_fisheye()
    img = np.zeros((size[1], size[0], 3), np.uint8)
    cx, cy = int(round(K[0, 2])), int(round(K[1, 2]))
    img[cy - 3:cy + 4, cx - 3:cx + 4] = 255                       # a white patch on the fisheye principal point
    out = render_esp_view(img, K, D, hfov_deg=45.0, pitch_deg=0.0)
    assert out.shape == (480, 640, 3)
    assert out[240, 320].min() > 200                              # the optical axis lands at the output centre
    up = render_esp_view(img, K, D, hfov_deg=45.0, pitch_deg=10.0)
    ys = np.nonzero(up.max(axis=2) > 200)[0]
    assert ys.size and ys.mean() > 300                            # looking up moves the straight-ahead patch DOWN in the view
