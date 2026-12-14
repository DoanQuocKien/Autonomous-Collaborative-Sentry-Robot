"""Agent S: ONNX export (opset 11, TensorRT 7.1 limit) + onnxruntime parity + op inventory for each candidate that has a torch module.
Run: python reports/DoanQuocKien/week-11/ident_s/export_check.py"""
import json, os, sys, collections
import numpy as np, torch, onnx, onnxruntime as ort
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
from tools.ident_models import load
OUT = os.environ.get("EXPORT_DIR", os.path.join(ROOT, "data", "public", "models", "onnx_ident"))
os.makedirs(OUT, exist_ok=True)
res = {}
for name, shape in (("edgeface_s", (112, 112)), ("edgeface_xs", (112, 112)), ("personvit_s_msmt17", (256, 128)), ("osnet_ain_x1_0_msmt17", (256, 128)),
                    ("osnet_x0_5_msmt17", (256, 128)), ("adaface_ir18", (112, 112))):
    try:
        enc = load(name); m = enc.model.eval(); x = torch.randn(2, 3, *shape).cuda(); p = os.path.join(OUT, name + "_op11.onnx")
        with torch.no_grad():
            ref = m(x); ref = (ref[0] if isinstance(ref, (tuple, list)) else getattr(ref, "embeddings", ref)).cpu().numpy()
            torch.onnx.export(m, x, p, opset_version=11, input_names=["x"], output_names=["e"], dynamic_axes={"x": {0: "n"}}, do_constant_folding=True,
                              **({"dynamo": False} if "dynamo" in torch.onnx.export.__code__.co_varnames else {}))
        from torch.utils.flop_counter import FlopCounterMode
        with FlopCounterMode(display=False) as fc, torch.no_grad():
            m(x[:1])
        gf = round(fc.get_total_flops() / 2e9, 3)  # GMACs (flop counter counts 2 per MAC)
        g = onnx.load(p); ops = collections.Counter(n.op_type for n in g.graph.node)
        s = ort.InferenceSession(p, providers=["CPUExecutionProvider"]); out = s.run(None, {"x": x.cpu().numpy()})[0]
        cos = float(np.mean((ref * out).sum(1) / np.linalg.norm(ref, axis=1) / np.linalg.norm(out, axis=1)))
        res[name] = {"ok": True, "MB": round(os.path.getsize(p) / 1e6, 1), "params_M": round(sum(q.numel() for q in m.parameters()) / 1e6, 2), "parity_cos": round(cos, 7), "GMACs": gf,
                     "ops": dict(ops.most_common())}
    except Exception as ex:
        res[name] = {"ok": False, "err": (type(ex).__name__ + ": " + str(ex))[:300]}
    print(name, {k: v for k, v in res[name].items() if k != "ops"}, flush=True)
    del enc; torch.cuda.empty_cache()
json.dump(res, open(os.path.join(os.path.dirname(__file__), "export_check.json"), "w"), indent=1)
