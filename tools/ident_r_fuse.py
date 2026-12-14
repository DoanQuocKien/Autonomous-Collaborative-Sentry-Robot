"""Agent R angle 4: score-level fusion of encoders for the door-to-robot rank-1 (cached embeddings of tools/ident_r_door.py; weights fixed a priori = equal; nothing tuned).
Score of identity n for a probe = mean over encoders of the max cosine to the door gallery of n. PYTHONPATH=. python tools/ident_r_fuse.py"""
import json
import sys

import numpy as np

sys.path.insert(0, ".")
import tools.ident_r_door as d  # noqa: E402

ENC = ["ain", "x10_msmt17", "x10_ms_d_c"]


def run(encs, kind, rc="plain"):
    res = {}
    for who in d.PEOPLE:
        S = 0
        for e in encs:
            V = np.load(d.CACHE / ("p_%s_%s_%s.npz" % (e, who, kind)))
            S = S + np.stack([(V["v"] @ np.load(d.CACHE / ("g_%s_%s_%s.npz" % (e, n, rc)))["v"].T).max(1) for n in d.PEOPLE], 1) / len(encs)
        res[who] = (S.argmax(1) == d.PEOPLE.index(who), V["mark"])
    return res


out = {}
for encs in (["ain"], ["x10_msmt17"], ["x10_ms_d_c"], ["ain", "x10_msmt17"], ["ain", "x10_ms_d_c"], ["ain", "x10_msmt17", "x10_ms_d_c"]):
    for kind in ("full", "up45"):
        try:
            r = run(encs, kind)
        except FileNotFoundError:
            continue
        m, lo, hi = d.boot(r)
        out["%s|%s" % ("+".join(encs), kind)] = dict(overall=m, lo=lo, hi=hi, **{w: float(r[w][0].mean()) for w in d.PEOPLE})
        print("%-32s %-5s %.3f [%.3f-%.3f] %s" % ("+".join(encs), kind, m, lo, hi, " ".join("%s %.2f" % (w, r[w][0].mean()) for w in d.PEOPLE)))
json.dump(out, open("reports/DoanQuocKien/week-11/ident_r/door_fusion.json", "w"), indent=1)
