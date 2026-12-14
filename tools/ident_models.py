"""Candidate identity encoders for the face-at-door and body re-ID studies (agent S, 2026-12-14).

    from tools.ident_models import load
    embed = load('adaface_ir50')          # name -> embed
    e = embed(list_of_BGR_crops)          # (N, D) float32, L2-normalised rows
    e = embed(crops, flip=True)           # flip TTA: mean of the embedding and the mirrored crop's embedding

Faces: crops must be ALIGNED 112x112 BGR (5-point ArcFace template, as `insightface.utils.face_align.norm_crop`).
Bodies: any BGR person crop; it is resized to 256x128 (H x W) inside.
`embed.kind` is 'face' or 'body'; `embed.norm(crops)` returns the raw (pre-normalisation) feature norms (AdaFace quality cue).
Weights live under data/public/models (gitignored). Models are evaluated on the laptop GPU (torch) or onnxruntime; this file is
laptop-side only, not for jetson/. `python -m tools.ident_models --smoke` loads every model that has weights and prints shapes.
"""
import glob
import importlib.util
import os
import sys

import cv2
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
MODELS = os.path.join(ROOT, 'data', 'public', 'models')
FACE = ('buffalo_s', 'buffalo_l', 'adaface_ir50', 'adaface_ir18', 'edgeface_s', 'edgeface_xs', 'sface')
BODY = ('osnet_ain_x1_0_msmt17', 'osnet_ibn_x1_0_msmt17', 'osnet_x1_0_msmt17', 'osnet_x0_5_msmt17', 'osnet_x0_25_msmt17',
        'osnet_ain_x1_0_deployed', 'osnet_x0_25_deployed', 'personvit_s_msmt17')
ALL = FACE + BODY


def _l2(x):
    return (x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)).astype(np.float32)


class Encoder:
    """raw(crops) -> (N, D) unnormalised features; embed(crops, flip) -> L2-normalised (optionally flip-averaged)."""

    def __init__(self, name, kind, raw, bs=64):
        self.name, self.kind, self._raw, self.bs = name, kind, raw, bs
        self.model = getattr(raw, 'model', None)  # torch module when there is one (export checks)

    def _run(self, crops):
        out = [self._raw(crops[i:i + self.bs]) for i in range(0, len(crops), self.bs)]
        return np.concatenate(out) if out else np.empty((0, 0), np.float32)

    def norm(self, crops):
        return np.linalg.norm(self._run(list(crops)), axis=1)

    def __call__(self, crops, flip=False):
        crops = list(crops)
        e = _l2(self._run(crops))
        if flip:
            e = _l2(e + _l2(self._run([c[:, ::-1] for c in crops])))
        return e


def _torch_batch(crops, size, mean, std, rgb=True):
    import torch
    h, w = size
    x = np.stack([cv2.resize(c, (w, h), interpolation=cv2.INTER_LINEAR) if c.shape[:2] != (h, w) else c for c in crops])
    if rgb:
        x = x[..., ::-1]
    x = (x.astype(np.float32) / 255 - np.asarray(mean, np.float32)) / np.asarray(std, np.float32)
    return torch.from_numpy(np.ascontiguousarray(x.transpose(0, 3, 1, 2))).cuda()


def _first(pattern):
    hits = sorted(glob.glob(pattern))
    if not hits:
        raise FileNotFoundError(pattern)
    return hits[0]


def _load_adaface(repo):
    import torch
    d = os.path.join(MODELS, repo)
    cwd = os.getcwd()
    os.chdir(d)
    sys.path.insert(0, d)
    try:
        spec = importlib.util.spec_from_file_location('cvl_wrapper_' + repo, os.path.join(d, 'wrapper.py'))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        model = m.CVLFaceRecognitionModel(m.ModelConfig()).eval().cuda()
    finally:
        os.chdir(cwd)
        sys.path.remove(d)

    @torch.no_grad()
    def raw(crops):
        e = model(_torch_batch(crops, (112, 112), 0.5, 0.5))
        e = e[0] if isinstance(e, (tuple, list)) else e
        return e.float().cpu().numpy()  # NOT normalised: its norm is the AdaFace quality cue
    raw.model = model
    return raw


def _load_insight(folder, onnx):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.log_severity_level = 3  # the exported output shape says batch 1; batching works, ORT only warns
    s = ort.InferenceSession(os.path.expanduser('~/.insightface/models/%s/%s' % (folder, onnx)), so,
                             providers=['CUDAExecutionProvider', 'CPUExecutionProvider'])
    inp = s.get_inputs()[0].name

    def raw(crops):
        x = ((np.stack(crops)[..., ::-1].astype(np.float32) - 127.5) / 127.5).transpose(0, 3, 1, 2)
        return s.run(None, {inp: np.ascontiguousarray(x)})[0]
    return raw


def _load_sface():
    rec = cv2.FaceRecognizerSF.create(_first(os.path.join(MODELS, 'sface', '*.onnx')), '')

    def raw(crops):  # FaceRecognizerSF.feature takes an already aligned 112x112 BGR face
        return np.concatenate([rec.feature(np.ascontiguousarray(c)) for c in crops]).astype(np.float32)
    return raw


def _load_edgeface(folder, arch):
    import torch
    src = os.environ.get('EDGEFACE_SRC', os.path.join(MODELS, 'edgeface_src'))  # clone of github.com/otroshi/edgeface
    sys.path.insert(0, src)
    from backbones import get_model  # noqa: E402
    model = get_model(arch)
    model.load_state_dict(torch.load(_first(os.path.join(MODELS, folder, '*.pt')), map_location='cpu'))
    model = model.eval().cuda()

    @torch.no_grad()
    def raw(crops):
        return model(_torch_batch(crops, (112, 112), 0.5, 0.5)).float().cpu().numpy()
    raw.model = model
    return raw


def _load_osnet(arch, weights):
    import torch
    import torchreid
    model = torchreid.models.build_model(arch, num_classes=1041, pretrained=False, loss='softmax')
    try:
        state = torch.load(weights, map_location='cpu')
    except Exception:  # legacy checkpoints (numpy scalars): the files are our own or the official torchreid HF repo
        state = torch.load(weights, map_location='cpu', weights_only=False)
    state = state.get('state_dict', state)
    state = {k.replace('module.', ''): v for k, v in state.items()}
    state = {k: v for k, v in state.items() if not k.startswith('classifier')}
    model.load_state_dict(state, strict=False)
    model = model.eval().cuda()

    @torch.no_grad()
    def raw(crops):
        return model(_torch_batch(crops, (256, 128), (0.485, 0.456, 0.406), (0.229, 0.224, 0.225))).float().cpu().numpy()
    raw.model = model
    return raw


def _load_personvit():
    import torch
    from transformers import AutoModel
    model = AutoModel.from_pretrained(os.path.join(MODELS, 'personvit_s_msmt17'), trust_remote_code=True).eval().cuda()

    @torch.no_grad()
    def raw(crops):
        out = model(_torch_batch(crops, (256, 128), (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)))
        e = out[0] if isinstance(out, (tuple, list)) else out.embeddings
        return e.float().cpu().numpy()
    raw.model = model  # torch module, for ONNX export checks
    return raw


def load(name):
    """name in ALL -> Encoder (callable: crops, flip=False -> (N, D) L2-normalised)."""
    if name not in ALL:
        raise KeyError('%s not in %s' % (name, ALL))
    if name == 'buffalo_s':
        raw = _load_insight('buffalo_s', 'w600k_mbf.onnx')
    elif name == 'buffalo_l':
        raw = _load_insight('buffalo_l', 'w600k_r50.onnx')
    elif name == 'adaface_ir50':
        raw = _load_adaface('adaface_ir50_wf4m')
    elif name == 'adaface_ir18':
        raw = _load_adaface('adaface_ir18_wf4m')
    elif name == 'sface':
        raw = _load_sface()
    elif name == 'edgeface_s':
        raw = _load_edgeface('edgeface_s', 'edgeface_s_gamma_05')
    elif name == 'edgeface_xs':
        raw = _load_edgeface('edgeface_xs', 'edgeface_xs_gamma_06')
    elif name == 'personvit_s_msmt17':
        raw = _load_personvit()
    elif name.endswith('_msmt17'):
        arch = name[:-len('_msmt17')]
        raw = _load_osnet(arch, _first(os.path.join(MODELS, 'osnet_hf', arch + '_*msmt17*.pth')))
    elif name.endswith('_deployed'):  # the weights shipped in weights/ (config.toml [reid])
        arch = name[:-len('_deployed')]
        w = 'osnet_ain_x1_0_dg.pth' if 'ain' in arch else 'osnet_x0_25_market1501.pth'
        raw = _load_osnet(arch, os.path.join(ROOT, 'weights', w))
    return Encoder(name, 'face' if name in FACE else 'body', raw, bs=32 if name == 'personvit_s_msmt17' else 64)


def smoke(names=ALL):
    rng = np.random.RandomState(0)
    for n in names:
        try:
            e = load(n)
            shape = (112, 112, 3) if e.kind == 'face' else (128, 64, 3)
            crops = [rng.randint(0, 255, shape).astype(np.uint8) for _ in range(3)]
            v, vf = e(crops), e(crops, flip=True)
            assert v.shape[0] == 3 and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-4) and np.isfinite(vf).all()
            print('OK  %-26s dim %d' % (n, v.shape[1]), flush=True)
        except Exception as ex:  # report and continue: some weights may be missing on a given machine
            print('ERR %-26s %s: %s' % (n, type(ex).__name__, str(ex)[:150]), flush=True)


if __name__ == '__main__':
    smoke(sys.argv[2:] or ALL) if '--smoke' in sys.argv[1:2] else print(__doc__)
