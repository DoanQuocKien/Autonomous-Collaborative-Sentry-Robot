"""Cross-score the r_det runs of 2026-12-05: every person's gallery (ENROL frames) against every run's HOLD frames, per tape mark.
Run: PYTHONPATH=. python reports/DoanQuocKien/week-09/rdet_cross.py   (stage 1 embeds and caches to data/rdet/_emb_*.npz; stage 2 is numpy only)
Same person: dqk_1 and r2_1 (two outfits, 3 days apart) are NOT impostors of each other. Impostor pairs: different people, same day.
Faces and embeddings stay in data/ (gitignored). Settle time and the largest-person rule are those of tools/rdet_session.py."""
import csv
import json
from collections import OrderedDict
from pathlib import Path

import numpy as np

RUNS = OrderedDict([("dqk", "dqk_1"), ("kr", "kr_2"), ("hnhl", "hnhl_1"), ("dqk_old", "r2_1")])      # person label -> run folder
PERSON = {"dqk": "dqk", "kr": "kr", "hnhl": "hnhl", "dqk_old": "dqk"}
MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
SETTLE_S, MIN_FRAC, TAR_FLOOR = 1.5, 0.9, 0.85
ROOT = Path("data/rdet")


def embed_run(name):
    cache = ROOT / ("_emb_%s.npz" % name)
    if cache.exists():
        z = np.load(cache)
        return z["gal"], z["emb"], z["mark"], z["ok"]
    import cv2
    from sentry.perception.reid import PersonReID
    reid = PersonReID.from_config()

    def emb(img):
        pp = [p for p in reid(img, 0.0).people if p.embedding is not None]
        return max(pp, key=lambda p: (p.xyxy[2] - p.xyxy[0]) * (p.xyxy[3] - p.xyxy[1]), default=None)
    rows = list(csv.DictReader(open(ROOT / name / "frames.csv")))
    start = {}
    for r in rows:
        start.setdefault((r["phase"], r["mark_m"]), float(r["t"]))
    gal, E, mk, ok = [], [], [], []
    for r in rows:
        ph, m, t = r["phase"], float(r["mark_m"]), float(r["t"])
        if ph == "ENROL" and len(gal) < 240:
            p = emb(cv2.imread(str(ROOT / name / "frames" / ("%06d.jpg" % int(r["frame"])))))
            if p is not None:
                gal.append(p.embedding)
        elif ph == "HOLD" and t - start[(ph, r["mark_m"])] >= SETTLE_S:
            p = emb(cv2.imread(str(ROOT / name / "frames" / ("%06d.jpg" % int(r["frame"])))))
            E.append(p.embedding if p is not None else np.zeros(len(gal[0]), np.float32)); mk.append(m); ok.append(p is not None)
    gal, E, mk, ok = np.stack(gal), np.stack(E), np.array(mk), np.array(ok)
    np.savez(cache, gal=gal, emb=E, mark=mk, ok=ok)
    return gal, E, mk, ok


def main():
    D = {k: embed_run(v) for k, v in RUNS.items()}
    sims = {}                                                        # (gallery person, run label) -> {mark: array of max cosine, nan = no person}
    for g, (G, _, _, _) in D.items():
        for f, (_, E, mk, ok) in D.items():
            s = (E @ G.T).max(1)
            s[~ok] = np.nan
            sims[(g, f)] = {m: s[mk == m] for m in MARKS}
    out = ["# r_det cross-scoring 2026-12-05 (offline, from the recorded frames)", "", "gallery vectors: " + ", ".join("%s %d" % (k, D[k][0].shape[0]) for k in D), "",
           "## Similarity of each gallery against each run, per mark (median / p90 / max over frames)", ""]
    for g in ("dqk", "kr", "hnhl"):
        out += ["### gallery = %s" % g, "", "| frames from | " + " | ".join("%.1f" % m for m in MARKS) + " |", "|---|" + "---|" * len(MARKS)]
        for f in D:
            kind = "own" if PERSON[f] == g else "impostor"
            cells = []
            for m in MARKS:
                s = sims[(g, f)][m]; s = s[~np.isnan(s)]
                cells.append("%.2f / %.2f / %.2f" % (np.median(s), np.percentile(s, 90), s.max()) if len(s) else "-")
            out.append("| %s (%s) | " % (f, kind) + " | ".join(cells) + " |")
        out.append("")
    imp = {(g, f): sims[(g, f)] for g in ("dqk", "kr", "hnhl") for f in ("dqk", "kr", "hnhl") if g != f}
    pool = np.concatenate([np.nan_to_num(v[m], nan=-1) for v in imp.values() for m in MARKS])
    thr_far = float(np.percentile(pool, 99))
    out += ["## Threshold from the impostors", "", "pooled impostor frames (different people, all marks): %d; 99th percentile = %.3f (FAR 1 %%), max = %.3f" % (len(pool), thr_far, pool.max()), ""]
    out += ["| threshold | " + " | ".join("%s own: farthest mark (match>=90 %%, nearer all pass)" % g for g in ("dqk", "kr", "hnhl")) + " | impostor frames matching |", "|---|---|---|---|---|"]
    for thr in sorted({0.70, round(thr_far, 3), 0.75, 0.80}):
        cells = []
        for g in ("dqk", "kr", "hnhl"):
            r_det = None
            for m in MARKS:
                s = sims[(g, g)][m]
                if len(s) >= 20 and np.mean(np.nan_to_num(s, nan=-1) >= thr) >= MIN_FRAC:
                    r_det = m
                else:
                    break
            cells.append("-" if r_det is None else "%.1f m" % r_det)
        far = np.mean(pool >= thr)
        out.append("| %.3f | " % thr + " | ".join(cells) + " | %.2f %% |" % (100 * far))
    out += ["", "Own-person TAR per mark at the FAR-1 %% threshold %.3f:" % thr_far, "", "| person | " + " | ".join("%.1f" % m for m in MARKS) + " |", "|---|" + "---|" * len(MARKS)]
    for g in ("dqk", "kr", "hnhl", "dqk_old"):
        own = "dqk" if g == "dqk_old" else g
        cells = ["%.0f %%" % (100 * np.mean(np.nan_to_num(sims[(own, g)][m], nan=-1) >= thr_far)) for m in MARKS]
        out.append("| %s (gallery %s) | " % (g, own) + " | ".join(cells) + " |")
    out += ["", "Cross-day check (same person, other outfit, 3 days apart): dqk gallery (12-05, white shirt) against r2_1 frames, and r2_1 gallery against dqk_1 frames.", "",
            "| pair | " + " | ".join("%.1f" % m for m in MARKS) + " |", "|---|" + "---|" * len(MARKS)]
    for a, b in (("dqk", "dqk_old"), ("dqk_old", "dqk")):
        out.append("| gallery %s vs frames %s | " % (a, b) + " | ".join("%.2f" % np.nanmedian(sims[(a, b)][m]) for m in MARKS) + " |")
    txt = "\n".join(out)
    Path("reports/DoanQuocKien/week-09/rdet_cross.md").write_text(txt, encoding="utf-8")
    print(txt)


if __name__ == "__main__":
    main()
