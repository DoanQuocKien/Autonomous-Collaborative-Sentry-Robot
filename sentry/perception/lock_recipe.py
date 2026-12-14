"""Robot-view lock recipe (reports/DoanQuocKien/week-11/ident_r/ident_r.md, 2026-12-14); every part is OFF unless its flag is given.

1. top_crop: the probe is the head-and-chest band (top fraction of the person box) like the door gallery crop, and only when the head is in the image.
2. RelativeScorer: score of the target gallery minus the best score of the OTHER enrolled galleries, pooled with a per-track EMA.
Pure numpy, no I/O besides load_galleries."""
from pathlib import Path

import numpy as np


def top_crop(box, frac, image_h, margin_px=4.0):
    """(x1, y1, x2, y2) of the top `frac` of the person box, at least 8 px (like ident_r_synth.upper), or None when the head is not visible
    (box top within `margin_px` of the image top, so the head is cut off) or the box is degenerate."""
    x1, y1, x2, y2 = (float(v) for v in box)
    y2 = min(y2, float(image_h))
    if not 0.0 < frac <= 1.0 or x2 <= x1 or y2 <= y1 or y1 < margin_px:
        return None
    return x1, y1, x2, y1 + min(y2 - y1, max(frac * (y2 - y1), 8.0))


def _unit(a):
    a = np.atleast_2d(np.asarray(a, np.float32))
    return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-9)


def load_galleries(folder):
    """{person: unit rows (n, d)} from <folder>/<person>.npz (key 'embeddings', else 'gal'): OSNet vectors of that person's head-and-chest door crops."""
    out = {}
    for p in sorted(Path(folder).glob("*.npz")):
        with np.load(p) as z:
            key = "embeddings" if "embeddings" in z.files else "gal"
            out[p.stem] = _unit(z[key])
    if not out:
        raise ValueError("no *.npz gallery in %s" % folder)
    return out


class RelativeScorer(object):
    """abs = best cosine to the target gallery; rel = abs - best cosine to any OTHER gallery (None when there is no other gallery: the caller falls back
    to the absolute gate); rel_ema = per-track EMA of rel (first value seeds it)."""

    def __init__(self, galleries, target=None, alpha=0.2):
        if not galleries or not 0.0 < alpha <= 1.0:
            raise ValueError("a gallery and 0 < alpha <= 1 required")
        self.g, self.target, self.alpha, self._ema = {k: _unit(v) for k, v in galleries.items()}, None, float(alpha), {}
        if target is not None:
            self.set_target(target)

    def set_target(self, name):
        if name not in self.g:
            raise ValueError("target %r not in the enrolled galleries %s" % (name, sorted(self.g)))
        self.target = name

    def pick_target(self, vecs):
        """Name of the gallery that the enrolment probe vectors match best (mean of the best cosine per vector); sets and returns it."""
        v = _unit(vecs)
        self.set_target(max(self.g, key=lambda k: float((v @ self.g[k].T).max(axis=1).mean())))
        return self.target

    def score(self, tid, vec, update=True):
        v = _unit(vec)[0]
        a = float((self.g[self.target] @ v).max())
        others = [float((g @ v).max()) for k, g in self.g.items() if k != self.target]
        rel = a - max(others) if others else None
        ema = None
        if rel is not None:
            ema = rel if tid not in self._ema else (1.0 - self.alpha) * self._ema[tid] + self.alpha * rel
            if update:
                self._ema[tid] = ema
        return dict(abs=a, rel=rel, rel_ema=ema)
