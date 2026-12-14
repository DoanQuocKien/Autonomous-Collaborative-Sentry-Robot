"""Agent R (2026-12-14): robot-view synthesis of door crops, part crops and encoder loading for the door-to-robot handoff study.
Pure helpers (numpy/cv2, deterministic from a seed); used by tools/ident_r_door.py and tools/ident_r_lock.py. No frame is stored by these helpers."""
import math

import cv2
import numpy as np

SEED = 1214


def jpeg(img, q=60):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(q)])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR) if ok else img


def downup(img, s, q=60):
    """Distance emulation: shrink to scale s, JPEG, resize back (the person keeps its size in the crop but loses the detail)."""
    h, w = img.shape[:2]
    small = cv2.resize(img, (max(int(w * s), 4), max(int(h * s), 8)), interpolation=cv2.INTER_AREA)
    return cv2.resize(jpeg(small, q), (w, h), interpolation=cv2.INTER_LINEAR)


def keystone(img, k):
    """Camera 10 cm high looking up: the near (bottom) part is magnified, the far (top) part narrowed. k = fraction of the width cut at the top corners; the height is
    foreshortened by (1 - k/2) at the top (rows are resampled so the top is squeezed)."""
    h, w = img.shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[k * w, 0.0], [w * (1 - k), 0.0], [w, h], [0, h]])
    out = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (w, h), borderMode=cv2.BORDER_REPLICATE)
    return out


def barrel(img, k):
    """Radial barrel distortion (fisheye-like) about the crop centre; k > 0 squeezes the border."""
    h, w = img.shape[:2]
    xs, ys = np.meshgrid(np.linspace(-1, 1, w), np.linspace(-1, 1, h))
    r2 = xs ** 2 + ys ** 2
    f = 1 + k * r2
    mx, my = ((xs * f + 1) / 2 * (w - 1)).astype(np.float32), ((ys * f + 1) / 2 * (h - 1)).astype(np.float32)
    return cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def darken(img, gamma=1.6, gain=0.8):
    """The robot images are dark (median V about 60) with a pink cast: gamma, gain and a mild red/blue shift."""
    x = (img.astype(np.float32) / 255.0) ** gamma * gain
    x[..., 2] *= 1.05
    x[..., 0] *= 0.95
    return np.clip(x * 255, 0, 255).astype(np.uint8)


def vsquash(img, f):
    """Vertical foreshortening of a body seen from below at a steep angle: height scaled by f (< 1), then the crop is stretched back by the encoder anyway."""
    h, w = img.shape[:2]
    return cv2.resize(img, (w, max(int(h * f), 8)), interpolation=cv2.INTER_AREA)


def part(img, top, bottom):
    """Keep rows from fraction top to bottom of the crop (torso only, head cut off, legs cut ...)."""
    h = img.shape[0]
    a, b = int(round(top * h)), int(round(bottom * h))
    return img[a:max(b, a + 8)]


# name -> function(crop, rng) -> list of augmented crops (a recipe is a tuple of names; the gallery is the plain crop plus every output)
OPS = {
    "far": lambda c, r: [downup(c, s) for s in (0.7, 0.5)],
    "key": lambda c, r: [keystone(c, k) for k in (0.12, 0.25)],
    "fish": lambda c, r: [barrel(c, k) for k in (0.25, 0.5)],
    "dark": lambda c, r: [darken(c, 1.4, 0.9), darken(c, 1.9, 0.7)],
    "squash": lambda c, r: [vsquash(c, f) for f in (0.7, 0.5)],
    "cut": lambda c, r: [part(c, 0.0, 0.7), part(c, 0.2, 1.0)],
    "combo": lambda c, r: [darken(downup(barrel(keystone(c, k), b), s), g, 0.8) for k, b, s, g in
                           [(r.uniform(0.05, 0.3), r.uniform(0.1, 0.6), r.uniform(0.4, 1.0), r.uniform(1.2, 2.0)) for _ in range(3)]],
}


def synth(crop, recipe, rng):
    out = []
    for name in recipe:
        out.extend(OPS[name](crop, rng))
    return out


def upper(crop, frac=0.45):
    """Probe-side part crop: the head-and-chest band of a full-body robot box, to match a head-and-chest door crop."""
    return crop[:max(int(round(frac * crop.shape[0])), 8)]


def load_encoder(label):
    """label: 'ain' (deployed osnet_ain_x1_0) or a key of ENC; returns encode(list of BGR crops) -> unit vectors (n, 512)."""
    from pathlib import Path
    from sentry.config import DEFAULT_PATH, load
    from sentry.perception.reid import OSNetEncoder, load_reid_state, normalize, preprocess
    S = load(DEFAULT_PATH)["reid"]
    if label == "ain":
        enc = OSNetEncoder.from_config()
        return enc.encode
    import torch
    import torchreid
    X = Path("data/public/osnet_weights_extra")
    arch, w = {"x10_msmt17": ("osnet_x1_0", next(X.glob("osnet_x1_0_msmt17*.pth"))),
               "x10_ms_d_c": ("osnet_x1_0", X / "osnet_ms_d_c.pth.tar")}[label]
    m = torchreid.models.build_model(name=arch, num_classes=1000, pretrained=False)
    have = m.state_dict()
    st = {k: v for k, v in load_reid_state(w).items() if k in have and not k.startswith("classifier.") and v.shape == have[k].shape}
    m.load_state_dict(st, strict=False)
    m = m.to("cuda:0").eval()

    def encode(crops):
        out = []
        for i in range(0, len(crops), 32):
            with torch.inference_mode():
                out.append(m(torch.from_numpy(preprocess(crops[i:i + 32], S)).to("cuda:0")).float().cpu().numpy())
        return np.stack([normalize(v) for v in np.concatenate(out)]) if out else np.empty((0, 512), np.float32)
    return encode


def encode_batched(encode, crops, bs=48):
    out = [encode(crops[i:i + bs]) for i in range(0, len(crops), bs)]
    return np.concatenate(out) if out else np.empty((0, 512), np.float32)
