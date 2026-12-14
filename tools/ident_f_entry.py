"""Agent F: entry-level decisions (one walk-in = one decision on the first K*6 detected frames, top3-mean score) and threshold-margin sensitivity
(tau = DEV impostor max + m), 2-fold cross-fit, impostor pair breakdown. PYTHONPATH=. python tools/ident_f_entry.py"""
import json
import tools.ident_f_exp as ex
from tools.ident_f_exp import *

S5 = [("s640", 0.5)]; NV = 6
VAR = {"A0 mbf plain5": (["mbf"], "E5", False, False), "A1 ir50 plain5": (["ir50"], "E5", False, False), "B2 ir50 plain5+aug": (["ir50"], "E5+aug", True, False),
       "C2 ir50 all real straight": (["ir50"], "Eall_straight", True, True), "D2 mbf+ir50 plain5+aug": (["mbf", "ir50"], "E5+aug", True, False)}
out = {}
for name, (models, gal, fp, fg) in VAR.items():
    o = dict(entry={}, margin={}, pairs={})
    for fold in (0, 1):
        ex.isdev = (blk % 2) == fold
        res, S, Spub, pr = run_variant(name, S5, models, gal, fp, fg, "max", False, window_rules=(), raw=True)
        v = pr["valid"]; tau0 = res["tau_team"]
        g = S[np.arange(NF), pid]; ho = ~ex.isdev
        # entry level: score = top3 mean of the first K*6 detected frames; tau_entry = max impostor entry score of the DEV half (frames of the other fold are scored by the other tau):
        # an entry cannot be split in halves, so tau_entry := tau0 (frame tau from DEV blocks); top3-mean <= max, so this is conservative
        for K in (1, 2, 4):
            for p in range(3):
                ii = [i for i in np.where(pid == p)[0] if v[i]][:K * NV]; a = np.sort(S[ii], 0)[-3:].mean(0)
                e = o["entry"].setdefault("K%d" % K, dict(genuine_ok=0, genuine_n=0, imp_fa=0, imp_n=0))
                e["genuine_n"] += 1; e["genuine_ok"] += int(a[p] >= tau0)
                for q in range(3):
                    if q != p: e["imp_n"] += 1; e["imp_fa"] += int(a[q] >= tau0)
        for m in (0.0, 0.02, 0.04, 0.06):
            t = tau0 + m; mm = o["margin"].setdefault("m%.2f" % m, dict(tar_k=0, tar_n=0, far_k=0, far_n=0, pub_k=0))
            mm["tar_k"] += int(((g >= t) & v & ho).sum()); mm["tar_n"] += int((v & ho).sum())
            for q in range(3):
                mq = (pid != q) & v & ho; mm["far_k"] += int(((S[:, q] >= t) & mq).sum()); mm["far_n"] += int(mq.sum())
            mm["pub_k"] += int((Spub.max(1) >= t).sum())
        for p in range(3):
            for q in range(3):
                if p != q:
                    mq = (pid == p) & v & ho; o["pairs"].setdefault("%s_as_%s" % (PEOPLE[p], PEOPLE[q]), [0, 0]); o["pairs"]["%s_as_%s" % (PEOPLE[p], PEOPLE[q])][0] += int(((S[:, q] >= tau0) & mq).sum()); o["pairs"]["%s_as_%s" % (PEOPLE[p], PEOPLE[q])][1] += int(mq.sum())
    out[name] = o; print(name, json.dumps(o["entry"]), {k: (v["tar_k"], v["tar_n"], v["far_k"], v["far_n"], v["pub_k"]) for k, v in o["margin"].items()}, o["pairs"], flush=True)
json.dump(out, open(os.path.join(REP, "results_entry_margin.json"), "w"), indent=1)
