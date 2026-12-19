import numpy as np

from sentry.app.preview import PreviewWriter


def test_preview_is_written_once_per_interval(tmp_path):
    p = tmp_path / "p.jpg"
    w = PreviewWriter(p, every_s=60, width=64)
    img = np.zeros((48, 96, 3), np.uint8)
    w.maybe(img)
    assert p.exists() and not (tmp_path / "p.jpg.tmp.jpg").exists()
    p.unlink()
    w.maybe(img)                      # inside the interval: nothing
    assert not p.exists()
