import numpy as np
from tools.ident_f_aug import augment, OPS


def test_augment_shapes_and_determinism():
    c = (np.random.default_rng(0).random((112, 112, 3)) * 255).astype(np.uint8)
    a = augment(c, np.random.default_rng(1214)); b = augment(c, np.random.default_rng(1214))
    assert len(a) == len(OPS) + 10 and all(x.shape == (112, 112, 3) and x.dtype == np.uint8 for _, x in a)
    assert all(np.array_equal(x, y) for (_, x), (_, y) in zip(a, b))
