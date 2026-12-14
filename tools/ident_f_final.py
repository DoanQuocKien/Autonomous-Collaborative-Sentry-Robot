"""Agent F final table: 2-fold cross-fit (DEV = even / odd 24-frame blocks supply every threshold, the other half is scored), key variants only.
Frame metric: TAR_inview = accepted / frames with the person in view (all 715 frames after the first face detection; the 92 earlier frames have no person
in them, see step1), TAR_all keeps those 92 as misses (comparable to face_crossday.json). 95 % CI: cluster bootstrap over 24-frame blocks (2000 draws, seed 1214).
Chunk decision: 6 consecutive detected frames (~0.5 s) of one walk-in -> one score (max / top3 mean / mean / quality-weighted); tau_chunk from DEV chunks.
Run: PYTHONPATH=. python tools/ident_f_final.py"""
import json
import tools.ident_f_exp as ex
from tools.ident_f_exp import *

S5 = [("s640", 0.5)]; LOW = S5 + [("l640", 0.5), ("s640up2", 0.5), ("s640", 0.2)]
KEY = [  # name, models, gallery, flip_probe, flip_gal, pool, snorm, chain
    ("A0 mbf plain5 (deployed)", ["mbf"], "E5", False, False, "max", False, S5),
    ("A1 ir50 plain5", ["ir50"], "E5", False, False, "max", False, S5),
    ("B1 mbf plain5+aug", ["mbf"], "E5+aug", True, False, "max", False, S5),
    ("B2 ir50 plain5+aug", ["ir50"], "E5+aug", True, False, "max", False, S5),
    ("B3 ir50 plain5+geom", ["ir50"], "E5+geom", True, False, "max", False, S5),
    ("B4 ir50 plain5+photo", ["ir50"], "E5+photo", True, False, "max", False, S5),
    ("B5 ir50 5 per-source prototypes", ["ir50"], "E5_proto", True, False, "max", False, S5),
    ("C1 mbf all real 11-14 frames (straight)", ["mbf"], "Eall_straight", True, True, "max", False, S5),
    ("C2 ir50 all real 11-14 frames (straight)", ["ir50"], "Eall_straight", True, True, "max", False, S5),
    ("D1 ir50 plain5 + flip probe/gal", ["ir50"], "E5", True, True, "max", False, S5),
    ("D2 mbf+ir50 fusion, plain5+aug", ["mbf", "ir50"], "E5+aug", True, False, "max", False, S5),
    ("D3 ir50 plain5+aug, S-norm cohort", ["ir50"], "E5+aug", True, False, "max", True, S5),
    ("D4 ir50 plain5+aug, det chain +l640+up2+thr0.2", ["ir50"], "E5+aug", True, False, "max", False, LOW),
]
NV = 6


def chunks(pr, n=NV):
    """(person, chunk id) -> frame indices; chunks of n consecutive detected frames."""
    out = {}
    for p in range(3):
        ii = [i for i in np.where(pid == p)[0] if pr["valid"][i]]
        for c in range(len(ii) // n): out[(p, c)] = ii[c * n:(c + 1) * n]
    return out


def agg(s, rule, det, yaw):
    if rule == "max": return s.max(0)
    if rule == "top3": return np.sort(s, 0)[-3:].mean(0)
    if rule == "mean": return s.mean(0)
    w = det ** 2 / (1 + 4 * yaw); return (w[:, None] * s).sum(0) / w.sum()


def boot(num, den, cl, n=2000):
    """cluster bootstrap of sum(num)/sum(den) over cluster ids."""
    r = np.random.default_rng(SEED); u = np.unique(cl); a = np.array([num[cl == c].sum() for c in u]); b = np.array([den[cl == c].sum() for c in u])
    v = []
    for _ in range(n):
        k = r.integers(0, len(u), len(u)); v.append(a[k].sum() / max(b[k].sum(), 1))
    return [round(float(np.quantile(v, .025)), 4), round(float(np.quantile(v, .975)), 4)]


results = []; cluster = pid * 1000 + blk
for (name, models, gal, fp, fg, pool, sn, chain) in KEY:
    acc = np.zeros(NF, bool); fa = np.zeros(NF); faden = np.zeros(NF); valid_ref = None; taus = []; far_pub = []; crossfit = {}
    chunk_res = {r: dict(g=0, gn=0, i=0, inn=0, pub=0, pubn=0) for r in ("max", "top3", "mean", "qw")}; ent = []
    fixed_acc = None
    for fold in (0, 1):
        ex.isdev = (blk % 2) == fold
        res, S, Spub, pr = run_variant(name, chain, models, gal, fp, fg, pool, sn, window_rules=(), raw=True)
        tau = res["tau_team"]; taus.append(tau); valid = pr["valid"]; ho = ~ex.isdev
        g = S[np.arange(NF), pid]; imp = np.stack([S[:, q] for q in range(3)], 1); im = np.ones((NF, 3), bool); im[np.arange(NF), pid] = False
        acc |= (g >= tau) & valid & ho; fa += (((imp >= tau) & im).sum(1) * valid * ho); faden += im.sum(1) * valid * ho
        far_pub.append(float((Spub.max(1) >= tau).mean())); valid_ref = valid
        # chunk-level decisions
        ch = chunks(pr); dev_c = {k for k in ch if k[1] % 2 == fold}; ho_c = set(ch) - dev_c; sc = {}
        for rule in chunk_res:
            sc[rule] = {k: agg(S[ch[k]], rule, pr["det"][ch[k]], pr["yaw"][ch[k]]) for k in ch}
            tw = max(sc[rule][k][q] for k in dev_c for q in range(3) if q != k[0]) + 1e-6
            for k in ho_c:
                chunk_res[rule]["gn"] += 1; chunk_res[rule]["g"] += sc[rule][k][k[0]] >= tw
                for q in range(3):
                    if q != k[0]: chunk_res[rule]["inn"] += 1; chunk_res[rule]["i"] += sc[rule][k][q] >= tw
            rp = np.random.default_rng(SEED); pubs = np.array([agg(Spub[rp.choice(len(Spub), NV, replace=False)], rule if rule != "qw" else "mean", np.ones(NV), np.zeros(NV)).max() for _ in range(2000)])
            chunk_res[rule]["pub"] += int((pubs >= tw).sum()); chunk_res[rule]["pubn"] += 2000
            if rule == "top3":   # entry level (3 walk-ins, 6 impostor entries): first chunk of 6 detected frames with score >= tau_chunk
                for p in range(3):
                    ks = sorted(k for k in ch if k[0] == p); first_t = FR[[i for i in np.where(pid == p)[0] if valid[i]][0]]["t"]
                    hit = [k for k in ks if sc[rule][k][p] >= tw]; fim = sum(any(sc[rule][k][q] >= tw for k in ks) for q in range(3) if q != p)
                    ent.append(dict(fold=fold, person=PEOPLE[p], accepted=bool(hit), t_after_first_face_s=None if not hit else round(FR[ch[hit[0]][-1]]["t"] - first_t, 2), impostor_entries_falsely_accepted=int(fim)))
        # fixed-threshold row for the deployed baseline only (0.38, as in the ledger)
    n_in = int(valid_ref.sum()); k_in = int(acc.sum())
    r = dict(name=name, tau_dev_folds=[round(t, 4) for t in taus], n_frames=NF, n_inview=n_in,
             tar_all=dict(k=k_in, n=NF, rate=round(k_in / NF, 4), ci_boot=boot(acc.astype(float), np.ones(NF), cluster)),
             tar_inview=dict(k=k_in, n=n_in, rate=round(k_in / n_in, 4), ci_wilson=wilson(k_in, n_in), ci_boot=boot(acc.astype(float), valid_ref.astype(float), cluster)),
             far_team_pairs=dict(k=int(fa.sum()), n=int(faden.sum()), rate=round(float(fa.sum() / faden.sum()), 5), ci_wilson=wilson(int(fa.sum()), int(faden.sum()))),
             far_public_strangers=dict(rate=round(float(np.mean(far_pub)), 5), n_per_fold=26000, k_per_fold=[round(f * 26000) for f in far_pub]),
             chunk6={rule: dict(tar=dict(k=int(v["g"]), n=v["gn"], rate=round(v["g"] / v["gn"], 4), ci_wilson=wilson(int(v["g"]), v["gn"])),
                                far_team=dict(k=int(v["i"]), n=v["inn"], rate=round(v["i"] / v["inn"], 4), ci_wilson=wilson(int(v["i"]), v["inn"])),
                                far_public_iid=dict(k=v["pub"], n=v["pubn"], rate=round(v["pub"] / v["pubn"], 5))) for rule, v in chunk_res.items()},
             entries_top3_chunk=ent, _acc=acc.astype(int).tolist())
    results.append(r)
    print("%-48s TAR_all %.3f TAR_inview %.3f %s FARteam %d/%d pub %s | chunk6 top3 TAR %.3f FAR %d/%d" % (name, r["tar_all"]["rate"], r["tar_inview"]["rate"], r["tar_inview"]["ci_boot"],
          fa.sum(), faden.sum(), far_pub, r["chunk6"]["top3"]["tar"]["rate"], r["chunk6"]["top3"]["far_team"]["k"], r["chunk6"]["top3"]["far_team"]["n"]), flush=True)
# paired comparison against A0 / A1 (same frames): flips to accept / to reject
base = {r["name"][:2]: np.array(r["_acc"]) for r in results}
for r in results:
    for b in ("A0", "A1"):
        a = np.array(r["_acc"]); r["paired_vs_" + b] = dict(gained=int(((a == 1) & (base[b] == 0)).sum()), lost=int(((a == 0) & (base[b] == 1)).sum()))
    del r["_acc"]
json.dump(results, open(os.path.join(REP, "results_final.json"), "w"), indent=1)
