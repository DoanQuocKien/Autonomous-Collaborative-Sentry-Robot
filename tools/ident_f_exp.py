"""Agent F steps 2-3: enrolment transformation, probe enhancement, decision-level aggregation, score normalisation, fusion, detector chain.
Protocol: probes = the 807 12-05 walk-in frames (ESP32). Gallery source = 11-14 session only (never 12-05). Frames are split into 24-frame blocks (~2 s);
even blocks = DEV (thresholds + variant choice), odd blocks = HELD-OUT (all reported numbers). Seed 1214.
Threshold rule (never taken from held-out): tau = max impostor score on DEV frames (team impostors p vs gallery q != p), optionally raised to the
99.99th percentile of public strangers (LFW + CFP-FP, 26000 faces). Window = 12 consecutive frames (~1 s) of one walk-in = one decision.
Run: PYTHONPATH=. python tools/ident_f_exp.py"""
import json, os, itertools
import numpy as np, torch
from tools.ident_f_common import *

rng = np.random.default_rng(SEED); torch.manual_seed(SEED)
DEV = "cuda"
items, rec, stats, emb = load("s640")
fb = {v: load(v) for v in ("l640", "s640up2")}
best = best_faces(rec, 0.5)
ga = dict(np.load(os.path.join(OUT, "emb_galaug.npz"))); gmeta = [json.loads(x) for x in ga["meta"]]
co = dict(np.load(os.path.join(OUT, "emb_cohort.npz"))); co = {k: v.astype(np.float32) for k, v in co.items()}
FR = frames(items, "d05"); NF = len(FR)
pid = np.array([PEOPLE.index(f["pid"]) for f in FR]); blk = np.array([f["j"] // BLOCK for f in FR]); win = np.array([f["j"] // 12 for f in FR])
isdev = blk % 2 == 0
nrm = lambda x: x / np.linalg.norm(x, axis=-1, keepdims=True)
T = lambda x: torch.from_numpy(np.ascontiguousarray(x)).float().to(DEV)


# ---------- probes (per detector chain) ----------
def probes(chain):
    """chain: list of (variant, minscore). First variant that finds a face wins. Returns per model plain/flip arrays + valid mask, det score, |yaw|."""
    sel = [None] * NF; srcs = {"s640": (rec, emb, {s: best_faces(rec, s) for s in (0.2, 0.5)}), "l640": (fb["l640"][1], fb["l640"][3], None), "s640up2": (fb["s640up2"][1], fb["s640up2"][3], None)}
    for k, (v, ms) in enumerate(chain):
        r, e, b = srcs[v]; bb = b[ms] if b else best_faces(r, ms)
        for i, f in enumerate(FR):
            if sel[i] is None and f["key"] in bb: sel[i] = (v, bb[f["key"]])
    P = {m: np.zeros((NF, 512), np.float32) for m in MODELS}; Pf = {m: np.zeros((NF, 512), np.float32) for m in MODELS}
    valid = np.zeros(NF, bool); det = np.zeros(NF); yaw = np.zeros(NF)
    for i, s in enumerate(sel):
        if s is None: continue
        v, j = s; r, e, _ = srcs[v]; valid[i] = True; det[i] = r[j]["score"]; yaw[i] = abs(yaw_pitch(r[j]["kps"])[0])
        for m in MODELS: P[m][i] = e[m][j]; Pf[m][i] = e[m + "_flip"][j]
    return dict(P=P, Pf=Pf, valid=valid, det=det, yaw=yaw)


# ---------- galleries ----------
def kmedoids(V, k, seed=SEED):
    r = np.random.default_rng(seed); idx = r.choice(len(V), k, replace=False); D = 1 - V @ V.T
    for _ in range(20):
        lab = D[:, idx].argmin(1); new = np.array([np.where(lab == c)[0][D[np.ix_(lab == c, lab == c)].sum(0).argmin()] if (lab == c).any() else idx[c] for c in range(k)])
        if (new == idx).all(): break
        idx = new
    return V[idx]


def galleries(kind, m, flip):
    """dict person -> (g x 512) gallery vectors for model m."""
    out = {}
    for pi, p in enumerate(PEOPLE):
        if kind.startswith("E5"):
            sel = [i for i, (q, s, op) in enumerate(gmeta) if q == p]
            ops = [gmeta[i][2] for i in sel]; src = np.array([gmeta[i][1] for i in sel])
            e = ga[m][sel]; ef = ga[m + "_flip"][sel]; V = nrm(e + ef) if flip else e
            cat = lambda o: "orig" if o == "orig" else "flip" if o == "flip" else "combo" if "+" in o else "geom" if o[:3] in ("yaw", "pit", "rot") else "photo"
            c = np.array([cat(o) for o in ops])
            if kind == "E5": V = V[c == "orig"]
            elif kind == "E5+flip": V = V[(c == "orig") | (c == "flip")] if not flip else V[c == "orig"]
            elif kind == "E5+photo": V = V[(c == "orig") | (c == "photo")]
            elif kind == "E5+geom": V = V[(c == "orig") | (c == "geom")]
            elif kind == "E5+aug": pass
            elif kind == "E5+aug_noflipcombo": V = V[c != "combo"]
            elif kind == "E5_proto":  # per source mean of orig+all augs
                V = nrm(np.stack([V[src == s].mean(0) for s in sorted(set(src))]))
            elif kind == "E5_mean": V = nrm(V.mean(0, keepdims=True))
            elif kind == "E5_kmed": V = kmedoids(V, 5)
            else: raise ValueError(kind)
        else:  # real frames of 11-14 for this person
            sel = [(it["key"], it) for it in items if it["set"] == "d14" and it["pid"] == p and it["key"] in best and (kind != "Eall_straight" or it["pose"] == "straight")]
            ii = [best[k] for k, _ in sel]
            V = nrm(emb[m][ii] + emb[m + "_flip"][ii]) if flip else emb[m][ii]
        out[p] = V
    return out


# ---------- scoring ----------
def score(probe, G, pool, cstat=None, gstat=None):
    """probe N x 512 (torch), G list of 3 galleries (np). returns N x 3 scores. cstat: (mu, sd) of probe vs cohort (S-norm); gstat per gallery vector."""
    out = []
    for q, p in enumerate(PEOPLE):
        g = T(G[p]); s = probe @ g.T
        if cstat is not None:
            s = 0.5 * ((s - cstat[0][:, None]) / cstat[1][:, None] + (s - gstat[p][0][None]) / gstat[p][1][None])
        out.append(s.max(1).values if pool == "max" else s.topk(min(3, s.shape[1]), 1).values.mean(1))
    return torch.stack(out, 1).cpu().numpy()


def cohort_stats(x, C, K=200, selfmask=False):
    out_mu, out_sd = [], []
    for i in range(0, len(x), 4096):
        s = x[i:i + 4096] @ C.T
        if selfmask: s[torch.arange(s.shape[0]), torch.arange(i, i + s.shape[0])] = -2
        t = s.topk(K, 1).values; out_mu.append(t.mean(1)); out_sd.append(t.std(1))
    return torch.cat(out_mu), torch.cat(out_sd) + 1e-6


# ---------- metrics ----------
def wr(k, n):
    lo, hi = wilson(int(k), int(n)); return dict(k=int(k), n=int(n), rate=round(k / n, 4) if n else None, ci=[lo, hi])


def window_agg(S, rule, valid, det, yaw, llr=None):
    """S: NF x 3 frame scores -> dict (person p, window w) -> 3-vector of window score (genuine/impostor via the identity column)."""
    out = {}
    for p in range(3):
        for w in sorted(set(win[pid == p])):
            ii = np.where((pid == p) & (win == w))[0]; vi = ii[valid[ii]]
            if len(vi) == 0: out[(p, w)] = np.full(3, -1e9); continue
            s = S[vi]                                      # n x 3
            if rule == "max": a = s.max(0)
            elif rule == "top3": a = np.sort(s, 0)[-3:].mean(0)
            elif rule == "mean": a = s.mean(0)
            elif rule == "median": a = np.median(s, 0)
            elif rule == "qw":
                wt = det[vi] ** 2 / (1 + 4 * yaw[vi]); a = (wt[:, None] * s).sum(0) / wt.sum()
            elif rule == "sprt": a = np.clip(llr(s), -4, 4).sum(0)
            else: raise ValueError(rule)
            out[(p, w)] = a
    return out


def evaluate(name, pr, S, extra=None, Spub=None, thr_fixed=None):
    """S: NF x 3 (rows of invalid frames ignored). Returns dict of dev threshold + held-out numbers (frame and window)."""
    v = pr["valid"]; res = {"name": name}
    g = S[np.arange(NF), pid]; imp = np.stack([S[:, q] for q in range(3)], 1); impmask = np.ones((NF, 3), bool); impmask[np.arange(NF), pid] = False
    dv = isdev & v; ho = ~isdev & v
    tau_team = float(S[dv][impmask[dv]].max()) + 1e-6
    tau_pub = None
    if Spub is not None:
        pm = Spub.max(1); tau_pub = float(np.quantile(pm, 1 - 1e-4)); res["pub_max"] = float(pm.max())
    res["tau_team"] = round(tau_team, 4); res["tau_pub99.99"] = None if tau_pub is None else round(tau_pub, 4)
    for tname, tau in (("team", tau_team), ("fixed", thr_fixed), ("team+pub", None if tau_pub is None else max(tau_team, tau_pub))):
        if tau is None: continue
        r = {"tau": round(float(tau), 4)}
        for part, msk_all, msk_v in (("dev", isdev, dv), ("heldout", ~isdev, ho)):
            acc = (g >= tau) & v & msk_all
            r[part + "_tar_all"] = wr(acc.sum(), msk_all.sum()); r[part + "_tar_det"] = wr(acc.sum(), msk_v.sum())
            fa = (imp >= tau) & impmask & v[:, None] & msk_v[:, None]; r[part + "_far_team"] = wr(fa.sum(), (impmask & msk_v[:, None]).sum())
        if Spub is not None: r["far_public"] = wr((Spub.max(1) >= tau).sum(), len(Spub))
        res["frame_" + tname] = r
    return res


def window_eval(name, pr, S, rule, Spub_win, llr=None):
    A = window_agg(S, rule, pr["valid"], pr["det"], pr["yaw"], llr)
    r = {"rule": rule}
    dev_w = {k for k in A if (k[1] // 2) % 2 == 0}; ho_w = set(A) - dev_w
    imp_dev = [A[k][q] for k in dev_w for q in range(3) if q != k[0] and A[k][q] > -1e8]
    tau = max(imp_dev) + 1e-6 if imp_dev else 0.0
    tau_pub = None if Spub_win is None else float(np.quantile(Spub_win, 1 - 1e-3))
    for tn, t in (("team", tau), ("team+pub", None if tau_pub is None else max(tau, tau_pub))):
        if t is None: continue
        o = {"tau": round(float(t), 4)}
        for part, ws in (("dev", dev_w), ("heldout", ho_w)):
            wl = sorted(ws); gen = [A[k][k[0]] >= t for k in wl]; seen = [A[k][k[0]] > -1e8 for k in wl]
            o[part + "_tar_win"] = wr(sum(gen), len(wl)); o[part + "_tar_win_with_face"] = wr(sum(a and s for a, s in zip(gen, seen)), sum(seen))
            fa = [A[k][q] >= t for k in wl for q in range(3) if q != k[0]]; o[part + "_far_win_team"] = wr(sum(fa), len(fa))
        if Spub_win is not None: o["far_public_iid_win"] = wr((Spub_win >= t).sum(), len(Spub_win))
        r[tn] = o
    return r


def public_windows(Spub, rule, n=3000, llr=None):
    """iid windows of 12 random public faces (pessimistic for max/top3: real walk-in frames are correlated)."""
    r = np.random.default_rng(SEED); out = np.zeros(n)
    for i in range(n):
        s = Spub[r.choice(len(Spub), 12, replace=False)]
        out[i] = (s.max(0) if rule == "max" else np.sort(s, 0)[-3:].mean(0) if rule == "top3" else s.mean(0) if rule in ("mean", "median", "qw") else np.clip(llr(s), -4, 4).sum(0)).max()
    return out


# ---------- variant runner ----------
def run_variant(name, chain, models, gal_kind, flip_probe, flip_gal, pool, snorm=False, window_rules=("max", "top3", "mean", "qw", "sprt"), thr_fixed=None, cache={}, raw=False):
    pr = cache.setdefault(("pr",) + tuple(map(tuple, chain)), probes(chain))
    Ss, Sp = [], []
    for m in models:
        G = galleries(gal_kind, m, flip_gal)
        x = T(nrm(pr["P"][m] + pr["Pf"][m]) if flip_probe else pr["P"][m]); xp = T(nrm(co[m] + co[m + "_flip"]) if flip_probe else co[m])
        cs = gs = None
        if snorm:
            Cc = T(nrm(co[m] + co[m + "_flip"]) if flip_probe else co[m])
            cs = cohort_stats(x, Cc); gs = {p: cohort_stats(T(G[p]), Cc) for p in PEOPLE}; csp = cohort_stats(xp, Cc, selfmask=True)
        Ss.append(score(x, G, pool, cs, gs)); Sp.append(score(xp, G, pool, csp if snorm else None, gs if snorm else None))
    S = np.mean(Ss, 0); Spub = np.mean(Sp, 0)
    res = evaluate(name, pr, S, Spub=Spub, thr_fixed=thr_fixed)
    # SPRT LLR from DEV frames (Gaussian fits genuine / team impostor)
    dv = isdev & pr["valid"]
    gen = S[dv, :][np.arange(dv.sum()), pid[dv]]; im = np.concatenate([S[dv][np.arange(dv.sum()), q][pid[dv] != q] for q in range(3)])
    mg, sg, mi, si = gen.mean(), gen.std() + 1e-3, im.mean(), im.std() + 1e-3
    llr = lambda s: (-0.5 * ((s - mg) / sg) ** 2 - np.log(sg)) - (-0.5 * ((s - mi) / si) ** 2 - np.log(si))
    res["windows"] = {}
    for rule in window_rules:
        sw = public_windows(Spub, rule, llr=llr) if rule != "qw" else public_windows(Spub, "mean")
        res["windows"][rule] = window_eval(name, pr, S, rule, sw, llr)
    # entry level (3 walk-ins): time of the 2nd frame >= tau_team (frames at ~12 fps), and whether each impostor entry (6) ever reaches 2 frames >= tau
    tau = res["tau_team"]; ent = {}
    for p in range(3):
        ii = np.where(pid == p)[0]; ok = ii[(S[ii, p] >= tau) & pr["valid"][ii]]
        ent[PEOPLE[p]] = dict(frames=len(ii), first_accept_s=None if len(ok) < 2 else round(FR[ok[1]]["t"], 2), n_ge_tau=len(ok),
                              impostor_entries_accepted=int(sum(((S[ii, q] >= tau) & pr["valid"][ii]).sum() >= 2 for q in range(3) if q != p)))
    res["entries_2frames_at_tau_team"] = ent
    return (res, S, Spub, pr) if raw else res
