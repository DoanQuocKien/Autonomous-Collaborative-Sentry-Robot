"""Compare OSNet encoders on the 12-05 r_det frames (person boxes from frames.csv, same ENROL gallery / HOLD query rule as rdet_cross.py).
Per encoder: global-threshold r_det (99th percentile of impostors), per-mark-threshold r_det, and the cross-outfit check (dqk gallery vs the 12-02 run r2_1, other outfit):
fraction of those frames above the per-mark impostor 99th percentile. PYTHONPATH=. python reports/DoanQuocKien/week-09/rdet_encoders.py"""
import csv, sys
from pathlib import Path
import cv2, numpy as np, torch, torchreid
from sentry.config import DEFAULT_PATH, load
from sentry.perception.reid import crop_person, load_reid_state, normalize, preprocess
S = load(DEFAULT_PATH)["reid"]; ROOT = Path("data/rdet"); X = Path("data/public/osnet_weights_extra")
ENC = {"ain_dg (baseline)": ("osnet_ain_x1_0", Path(S["ain_weights"])), "x025_market": ("osnet_x0_25", Path(S["small_weights"])),
       "x10_msmt17": ("osnet_x1_0", next(X.glob("osnet_x1_0_msmt17*.pth"))), "x10_ms_d_c": ("osnet_x1_0", X / "osnet_ms_d_c.pth.tar"),
       "x025_prcc_ft": ("osnet_x0_25", Path("data/reid_work/ft/osnet_x0_25_prcc_ft.pth"))}   # week-8 finetune4.py re-run 12-05 (PRCC + Market + MSMT17, robot-view emulation, 8 epochs, seed 0)
RUNS = {"dqk": "dqk_1", "kr": "kr_2", "hnhl": "hnhl_1", "dqk_old": "r2_1"}; P = ("dqk", "kr", "hnhl"); MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
def model(arch, w):
    m = torchreid.models.build_model(name=arch, num_classes=1000, pretrained=False); have = m.state_dict()
    st = {k: v for k, v in load_reid_state(w).items() if k in have and not k.startswith("classifier.") and v.shape == have[k].shape}
    m.load_state_dict(st, strict=False); return m.to("cuda:0").eval()
def run_embed(net, name):
    rows = list(csv.DictReader(open(ROOT / name / "frames.csv"))); start = {}
    for r in rows: start.setdefault((r["phase"], r["mark_m"]), float(r["t"]))
    sel = [r for r in rows if r["person_xyxy"] and (r["phase"] == "ENROL" or (r["phase"] == "HOLD" and float(r["t"]) - start[("HOLD", r["mark_m"])] >= 1.5))]
    gal_rows = [r for r in sel if r["phase"] == "ENROL"][:240]; hold = [r for r in sel if r["phase"] == "HOLD"]
    def emb(rs):
        out = []
        for i in range(0, len(rs), 32):
            crops = []
            for r in rs[i:i + 32]:
                img = cv2.imread(str(ROOT / name / "frames" / ("%06d.jpg" % int(r["frame"])))); crops.append(crop_person(img, [int(v) for v in r["person_xyxy"].split(",")]))
            with torch.inference_mode(): out.append(net(torch.from_numpy(preprocess(crops, S)).to("cuda:0")).float().cpu().numpy())
        return np.stack([normalize(v) for v in np.concatenate(out)])
    return emb(gal_rows), emb(hold), np.array([float(r["mark_m"]) for r in hold])
def rdet(tar, thr_of):
    r = None
    for m in MARKS:
        if tar[m] is not None and np.mean(tar[m] >= thr_of(m)) >= 0.9: r = m
        else: break
    return "-" if r is None else "%.1f" % r
for label, (arch, w) in ENC.items():
    cache = ROOT / ("_enc_%s.npz" % label.split()[0])
    if cache.exists(): z = np.load(cache, allow_pickle=True); D = z["D"].item()
    else:
        net = model(arch, w); D = {k: run_embed(net, v) for k, v in RUNS.items()}; np.savez(cache, D=np.array(D, dtype=object)); del net
    sc = {(g, f): {m: (D[f][1][D[f][2] == m] @ D[g][0].T).max(1) for m in MARKS} for g in P for f in RUNS}
    imp = {m: np.concatenate([sc[(g, f)][m] for g in P for f in P if g != f]) for m in MARKS}; gthr = np.percentile(np.concatenate(list(imp.values())), 99)
    own_g = [rdet(sc[(g, g)], lambda m: gthr) for g in P]; own_m = [rdet(sc[(g, g)], lambda m: np.percentile(imp[m], 99)) for g in P]
    mean_own = [np.mean([np.median(sc[(g, g)][m]) for g in P]) for m in MARKS]; mean_imp = [np.median(imp[m]) for m in MARKS]
    co = [np.mean(sc[("dqk", "dqk_old")][m] >= np.percentile(imp[m], 99)) for m in MARKS]
    print("\n%s  (gallery %s)" % (label, " ".join(str(D[k][0].shape[0]) for k in P)))
    print("  global thr %.3f -> r_det dqk/kr/hnhl %s   | per-mark thr -> %s" % (gthr, "/".join(own_g), "/".join(own_m)))
    print("  median own  %s" % " ".join("%.2f" % v for v in mean_own)); print("  median imp  %s" % " ".join("%.2f" % v for v in mean_imp))
    print("  cross-outfit (dqk new gallery vs old-outfit frames) above per-mark impostor 99th pct: %s" % " ".join("%3.0f%%" % (100 * v) for v in co))
