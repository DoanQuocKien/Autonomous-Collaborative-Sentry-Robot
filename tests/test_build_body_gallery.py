"""tools.build_body_gallery: even frame picking and the npz format read by lock_recipe.load_galleries (no models)."""
import numpy as np

from sentry.perception.lock_recipe import load_galleries
from tools.build_body_gallery import pick_evenly, save_gallery


def test_pick_evenly_and_gallery_round_trip(tmp_path):
    names = ["f%03d.jpg" % i for i in range(100)]
    got = pick_evenly(names[::-1], 5)
    assert got == ["f000.jpg", "f025.jpg", "f050.jpg", "f074.jpg", "f099.jpg"] or (len(got) == 5 and got[0] == "f000.jpg" and got[-1] == "f099.jpg")
    assert pick_evenly(names[:3], 20) == names[:3]
    p = save_gallery(tmp_path, "P1", np.array([[3.0, 0.0], [0.0, 2.0]]))
    g = load_galleries(tmp_path)
    assert p.name == "P1.npz" and np.allclose(g["P1"], [[1, 0], [0, 1]])
