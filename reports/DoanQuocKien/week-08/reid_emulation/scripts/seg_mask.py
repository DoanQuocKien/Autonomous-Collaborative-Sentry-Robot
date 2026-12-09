"""SegFormer clothes parsing (mattmdjaga/segformer_b2_clothes) -> per-crop label maps; clothing masking / recolouring helpers."""
import cv2
import numpy as np
import torch

CLOTH = {1: {4, 5, 6, 7, 8, 17}, 2: {1, 4, 5, 6, 7, 8, 9, 10, 16, 17}}   # 4 upper,5 skirt,6 pants,7 dress,8 belt,17 scarf (+1 hat,9/10 shoes,16 bag)
_m = None
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)


def parse(crops, bs=32):
    """list of BGR crops -> list of uint8 label maps at each crop's size"""
    global _m
    if _m is None:
        from transformers import AutoModelForSemanticSegmentation
        _m = AutoModelForSemanticSegmentation.from_pretrained('mattmdjaga/segformer_b2_clothes').to('cuda:0').eval()
    out = []
    for b in range(0, len(crops), bs):
        part = crops[b:b + bs]
        x = np.stack([((cv2.cvtColor(cv2.resize(c, (192, 384)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255 - MEAN) / STD).transpose(2, 0, 1) for c in part])
        with torch.inference_mode():
            lg = _m(pixel_values=torch.from_numpy(x).to('cuda:0')).logits
            lab = torch.nn.functional.interpolate(lg, size=(384, 192), mode='bilinear').argmax(1).cpu().numpy().astype(np.uint8)
        out += [cv2.resize(l, (c.shape[1], c.shape[0]), interpolation=cv2.INTER_NEAREST) for l, c in zip(lab, part)]
    return out


def mask_gray(img, lab, level=1):
    m = np.isin(lab, list(CLOTH[level]))
    o = img.copy()
    o[m] = 127
    return o


def recolour(img, lab, rng, level=1):
    """random hue/saturation/brightness (or grey, 20 %) per clothing class; keeps shading texture"""
    o = img.copy()
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.int32)
    for cls in CLOTH[level]:
        m = lab == cls
        if m.sum() < 20:
            continue
        if rng.random() < 0.2:
            o[m] = 127
            continue
        h = hsv.copy()
        h[..., 0] = (h[..., 0] + rng.randint(0, 179)) % 180
        h[..., 1] = np.clip(h[..., 1] * rng.uniform(0.3, 1.5), 0, 255)
        h[..., 2] = np.clip(h[..., 2] * rng.uniform(0.6, 1.4), 0, 255)
        o[m] = cv2.cvtColor(h.astype(np.uint8), cv2.COLOR_HSV2BGR)[m]
    return o
