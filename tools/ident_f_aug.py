"""Agent F: enrolment transformation. Synthesise probe-domain variants of an aligned 112x112 BGR crop (scale, blur, JPEG, gamma, colour cast,
yaw/pitch perspective warps, roll, flip). ponytail: perspective warps on the 2-D crop only approximate head rotation, ceiling ~ +-20 deg."""
import cv2, numpy as np


def _persp(im, side, a):
    s = 111.0; m = a * 112
    src = np.float32([[0, 0], [s, 0], [s, s], [0, s]])
    dst = {"R": [[0, 0], [s - m * .5, m], [s - m * .5, s - m], [0, s]], "L": [[m * .5, m], [s, 0], [s, s], [m * .5, s - m]],
           "U": [[m, m * .5], [s - m, m * .5], [s, s], [0, s]], "D": [[0, 0], [s, 0], [s - m, s - m * .5], [m, s - m * .5]]}[side]
    return cv2.warpPerspective(im, cv2.getPerspectiveTransform(src, np.float32(dst)), (112, 112), borderMode=cv2.BORDER_REPLICATE)


def _downup(im, s):
    n = max(8, int(round(112 * s))); return cv2.resize(cv2.resize(im, (n, n), interpolation=cv2.INTER_AREA), (112, 112), interpolation=cv2.INTER_CUBIC)


def _jpeg(im, q):
    return cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, q])[1], 1)


def _gamma(im, g):
    return (255 * (im / 255.0) ** g).astype(np.uint8)


def _gain(im, g):
    return np.clip(im.astype(np.float32) * np.float32(g), 0, 255).astype(np.uint8)


def _rot(im, d):
    return cv2.warpAffine(im, cv2.getRotationMatrix2D((55.5, 55.5), d, 1.0), (112, 112), borderMode=cv2.BORDER_REPLICATE)


OPS = ([("down%.2f" % s, lambda im, s=s: _downup(im, s)) for s in (0.75, 0.5, 0.35)] +
       [("blur%.1f" % s, lambda im, s=s: cv2.GaussianBlur(im, (0, 0), s)) for s in (0.8, 1.5)] +
       [("jpg%d" % q, lambda im, q=q: _jpeg(im, q)) for q in (30, 60)] +
       [("gamma%.1f" % g, lambda im, g=g: _gamma(im, g)) for g in (0.7, 1.5)] +
       [("cast_w", lambda im: _gain(im, [1.15, 1.0, 0.85])), ("cast_c", lambda im: _gain(im, [0.85, 1.0, 1.15]))] +
       [("yaw%s%.2f" % (sd, a), lambda im, sd=sd, a=a: _persp(im, sd, a)) for sd in "LR" for a in (0.12, 0.25)] +
       [("pit%s%.2f" % (sd, a), lambda im, sd=sd, a=a: _persp(im, sd, a)) for sd in "UD" for a in (0.12, 0.25)] +
       [("rot%+d" % d, lambda im, d=d: _rot(im, d)) for d in (-8, 8)] + [("flip", lambda im: im[:, ::-1].copy())])
GEOM = [o for o in OPS if o[0][:3] in ("yaw", "pit", "rot")]
PHOTO = [o for o in OPS if o[0][:3] in ("dow", "blu", "jpg", "gam", "cas")]


def augment(crop, rng, n_combo=10):
    """Single-op variants + n_combo random 2-3 op chains (one geometric + photometric). Returns [(name, crop)] without the original."""
    out = [(n, f(crop)) for n, f in OPS]
    for _ in range(n_combo):
        ops = [GEOM[rng.integers(len(GEOM))]] + [PHOTO[i] for i in rng.choice(len(PHOTO), rng.integers(1, 3), replace=False)]
        im = crop
        for _, f in ops: im = f(im)
        out.append(("+".join(n for n, _ in ops), im))
    return out
