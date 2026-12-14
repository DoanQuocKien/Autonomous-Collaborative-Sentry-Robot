"""IR50/IR18 -> ONNX (opset 11, fixed 1x3x112x112) and parity against PyTorch (migration check; TensorRT 7.1 FP16 still needs the Nano).
Run: python reports/DoanQuocKien/week-10/face_onnx_parity.py"""
import os, sys, json, time
import numpy as np, torch
sys.path.insert(0, os.path.dirname(__file__))
from face_lfw_check import load_cvl, ROOT
import onnxruntime as ort
torch.manual_seed(0); np.random.seed(0)
out = {}
for name in ("adaface_ir18_wf4m", "adaface_ir50_wf4m"):
    m = load_cvl(name).cpu().eval()
    class W(torch.nn.Module):
        def __init__(s, m): super().__init__(); s.m = m
        def forward(s, x):
            e = s.m(x); return e[0] if isinstance(e, (tuple, list)) else e
    w = W(m).eval(); x = torch.randn(1, 3, 112, 112)
    p = os.path.join(ROOT, "data/public/models", name + ".onnx")
    torch.onnx.export(w, x, p, opset_version=11, input_names=["input"], output_names=["emb"], dynamo=False)
    s = ort.InferenceSession(p, providers=["CPUExecutionProvider"])
    cos = []
    for _ in range(20):
        xi = torch.randn(1, 3, 112, 112)
        a = w(xi).detach().numpy()[0]; b = s.run(None, {"input": xi.numpy()})[0][0]
        cos.append(float(a @ b / np.linalg.norm(a) / np.linalg.norm(b)))
    out[name] = dict(onnx_mb=round(os.path.getsize(p) / 1e6, 1), min_cos_vs_torch=min(cos), max_abs_diff_last=float(np.abs(a - b).max()))
    print(name, out[name], flush=True)
json.dump(out, open(os.path.join(os.path.dirname(__file__), "face_onnx_parity.json"), "w"), indent=1)
