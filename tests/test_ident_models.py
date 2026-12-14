"""Encoder wrapper logic (no weights needed) + one real-weight smoke test that skips when weights are missing."""
import numpy as np
import pytest

from tools import ident_models as im


def _fake():
    # raw feature = per-channel mean of the crop, so a horizontal flip leaves it unchanged and we can predict the output
    return im.Encoder('fake', 'face', lambda c: np.stack([x.reshape(-1, 3).mean(0) for x in c]).astype(np.float32), bs=2)


def test_encoder_normalises_batches_and_flip():
    crops = [np.full((112, 112, 3), v, np.uint8) for v in (10, 50, 90, 130, 250)]  # 5 crops with bs=2 -> 3 batches
    enc = _fake()
    e = enc(crops)
    assert e.shape == (5, 3) and np.allclose(np.linalg.norm(e, axis=1), 1, atol=1e-5)
    assert np.allclose(enc(crops, flip=True), e, atol=1e-5)
    assert np.allclose(enc.norm(crops), [np.linalg.norm([v] * 3) for v in (10, 50, 90, 130, 250)], atol=1e-3)
    assert enc([]).shape[0] == 0


def test_unknown_name_rejected():
    with pytest.raises(KeyError):
        im.load('nope')


def test_osnet_x0_5_smoke_if_weights():
    pytest.importorskip('torchreid')
    torch = pytest.importorskip('torch')
    if not torch.cuda.is_available():
        pytest.skip('cuda needed')
    try:
        enc = im.load('osnet_x0_5_msmt17')
    except FileNotFoundError:
        pytest.skip('weights not downloaded (data/public/models/osnet_hf)')
    e = enc([np.random.RandomState(0).randint(0, 255, (128, 64, 3), np.uint8)])
    assert e.shape == (1, 512) and np.isfinite(e).all()
