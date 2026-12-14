"""Agent R angle 1/3/4: door (ESP32) gallery -> robot-camera probe rank-1, with robot-view synthetic galleries and part-matched probes.
Data: data/d3b_1205 door walk-ins (3 people), data/rdet/<run> robot HOLD frames (same rule as rdet_encoders.py), 12-05, same day. Local only; nothing from the frames is written out.
Rank-1 = argmax over identities of the max cosine (frame level, as week-09 door_to_robot_rdet.py). CI = bootstrap over (person, mark) cells (frames inside a cell are correlated), seed 1214.
Protocol: recipes are a short fixed list; selection is leave-one-identity-out (choose the recipe on the other two people's queries, report on the held-out person).
Run: PYTHONPATH=. python tools/ident_r_door.py [--encoder ain] [--stage extract|run]"""
import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, ".")
from tools.ident_r_synth import SEED, encode_batched, load_encoder, synth, upper  # noqa: E402

CACHE = Path("C:/Users/admin/AppData/Local/Temp/claude/s/626197433697/scratchpad/ident_R")
DOOR = Path("data/d3b_1205"); RDET = Path("data/rdet")
RUNS = {"DQK": "dqk_1", "KR": "kr_2", "HNHL": "hnhl_1"}; PEOPLE = list(RUNS); MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)


def door_boxes():
    f = CACHE / "door_boxes.json"
    if f.exists():
        return json.load(open(f))
    from sentry.perception.reid import PersonReID
    reid = PersonReID.from_config()
    meta = [json.loads(l) for l in open(DOOR / "esp32_meta.jsonl")]
    segs = {}
    for l in open(DOOR / "segments.csv"):
        t, k, lab = l.strip().split(",", 2)
        if lab.endswith(" door"):
            segs.setdefault(lab.split()[0], {})[k] = float(t)
    out = {}
    for who, s in segs.items():
        out[who] = []
        for m in meta:
            if s["start"] <= m["t_local"] <= s["end"]:
                pp = [p for p in reid(cv2.imread(str(DOOR / "esp32" / m["file"])), 0.0).people if p.embedding is not None]
                if pp:
                    p = max(pp, key=lambda p: (p.xyxy[2] - p.xyxy[0]) * (p.xyxy[3] - p.xyxy[1]))
                    out[who].append([m["file"], [float(v) for v in p.xyxy]])
    json.dump(out, open(f, "w"))
    return out


def door_crops(who):
    from sentry.perception.reid import crop_person
    res = []
    for fn, b in door_boxes()[who]:
        c = crop_person(cv2.imread(str(DOOR / "esp32" / fn)), b, 8, 8)
        if c is not None:
            res.append(c)
    return res


def robot_rows(run):
    rows = list(csv.DictReader(open(RDET / run / "frames.csv"))); start = {}
    for r in rows:
        start.setdefault((r["phase"], r["mark_m"]), float(r["t"]))
    hold = [r for r in rows if r["person_xyxy"] and r["phase"] == "HOLD" and float(r["t"]) - start[("HOLD", r["mark_m"])] >= 1.5]
    return hold


def robot_crops(run, rows, kind):
    from sentry.perception.reid import crop_person
    out, keep = [], []
    for i, r in enumerate(rows):
        img = cv2.imread(str(RDET / run / "frames" / ("%06d.jpg" % int(r["frame"]))))
        c = crop_person(img, [int(v) for v in r["person_xyxy"].split(",")], 8, 8)
        if c is None:
            continue
        if kind.startswith("up"):
            c = upper(c, int(kind[2:]) / 100.0)
        elif kind == "mid":                      # torso band (20-65 % of the box)
            h = c.shape[0]; c = c[int(.2 * h):int(.65 * h)]
        elif kind == "low":                      # legs band
            h = c.shape[0]; c = c[int(.5 * h):]
        out.append(c); keep.append(i)
    return out, keep


def cached(name, fn):
    f = CACHE / (name + ".npz")
    if f.exists():
        return dict(np.load(f))
    d = fn(); np.savez(f, **d); return d


def gallery_vecs(enc_name, encode, who, recipe):
    def f():
        rng = np.random.RandomState(SEED)
        cr = door_crops(who)
        out = list(cr)
        for c in cr:
            out.extend(synth(c, recipe, rng))
        return dict(v=encode_batched(encode, out))
    key = "g_%s_%s_%s" % (enc_name, who, "+".join(recipe) or "plain")
    return cached(key, f)["v"]


def probe_vecs(enc_name, encode, who, kind):
    def f():
        rows = robot_rows(RUNS[who]); crops, keep = robot_crops(RUNS[who], rows, kind)
        return dict(v=encode_batched(encode, crops), mark=np.array([float(rows[i]["mark_m"]) for i in keep]))
    return cached("p_%s_%s_%s" % (enc_name, who, kind), f)


def rank1(G, P):
    """G: {identity: gallery vectors}; P: {identity: (vecs, marks)} -> per-person hit arrays, marks"""
    res = {}
    for who, (V, mk) in P.items():
        S = np.stack([(V @ G[n].T).max(1) for n in PEOPLE], 1)
        res[who] = (S.argmax(1) == PEOPLE.index(who), mk)
    return res


def boot(res, n=2000):
    """cluster bootstrap over (person, mark) cells -> overall rank-1 mean, 95 % CI"""
    cells = [(h[mk == m]) for h, mk in res.values() for m in MARKS if (mk == m).any()]
    rng = np.random.RandomState(SEED); vals = []
    for _ in range(n):
        idx = rng.randint(0, len(cells), len(cells)); vals.append(np.concatenate([cells[i] for i in idx]).mean())
    allv = np.concatenate(cells)
    return float(allv.mean()), float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def lock_replay(enc_name, encode):
    """Door enrolment -> real TargetLock replay on the HNHL+KR crossing (week-09 door_lock_replay.py harness, same cached tracks, same oracle = track closest to the target's r_det robot-view
    reference by the full-crop embedding), with the probe = head-and-chest band (top 45 %) of every track box. Threshold chosen on one target person, reported on the other (both directions)."""
    import pickle
    from sentry.config import load
    from sentry.perception.tracker import PersonTrack, TargetLock
    u = lambda v: v / np.linalg.norm(v)
    T = pickle.load(open(DOOR / "_cross_tracks.pkl", "rb"))
    meta = {round(m["t_local"], 4): m["file"] for m in map(json.loads, open(DOOR / "jetbot_meta.jsonl"))}
    def up_emb():
        crops, keys = [], []
        for k, f in enumerate(T):
            img = cv2.imread(str(DOOR / "jetbot" / meta[round(f["t"], 4)]))
            for j, (tid, xyxy, conf, emb) in enumerate(f["tracks"]):
                x1, y1, x2, y2 = [int(round(v)) for v in xyxy]; c = img[max(y1, 0):y2, max(x1, 0):x2]
                if c.shape[0] >= 16 and c.shape[1] >= 8:
                    crops.append(upper(c, 0.45)); keys.append((k, j))
        return dict(v=encode_batched(encode, crops), k=np.array(keys))
    U = cached("lock_up45_%s" % enc_name, up_emb); up = {tuple(kj): v for kj, v in zip(U["k"], U["v"])}
    rob_ref = {"HNHL": u(np.mean([u(v) for v in np.load("data/rdet/_emb_hnhl_1.npz")["gal"]], 0)), "KR": u(np.mean([u(v) for v in np.load("data/rdet/_emb_kr_2.npz")["gal"]], 0))}
    base = load("config.toml")["tracking"]; secs = T[-1]["t"] - T[0]["t"]; out = {}
    for rec_name in ("plain", "key", "far+key+fish+dark"):
        gal = {w: gallery_vecs(enc_name, encode, w, tuple(rec_name.split("+")) if rec_name != "plain" else ()) for w in ("HNHL", "KR")}
        for probe in ("full", "up45"):
            for who, other in (("HNHL", "KR"), ("KR", "HNHL")):
                ref = u(np.mean([u(v) for v in gal[who]], 0))
                for thr in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
                    cfg = dict(base); cfg.pop("hold_similarity", None); cfg["lock_similarity"] = thr
                    lock = TargetLock("m", cfg); lock.set_target(ref, "m"); keys = []; wrong = judged = 0
                    for k, f in enumerate(T):
                        trs = [PersonTrack(t[0], 0, tuple(t[1]), t[2], (t[3] if probe == "full" else up.get((k, j)))) for j, t in enumerate(f["tracks"])]
                        tg, _ = lock.update(trs, f["t"]); keys.append(None if tg is None else tg.track_id)
                        emb = [(float(u(t[3]) @ rob_ref[who]) - float(u(t[3]) @ rob_ref[other]), t[0]) for t in f["tracks"] if t[3] is not None]
                        if tg is not None and emb:
                            judged += 1; wrong += (max(emb)[1] != tg.track_id)
                    ids = [x for x in keys if x is not None]; sw = sum(p != q for p, q in zip(ids, ids[1:]))
                    out["%s|%s|%s|%.2f" % (rec_name, probe, who, thr)] = dict(locked=round(len(ids) / len(T), 3), wrong=round(wrong / max(judged, 1), 3), switches=int(sw), per_min=round(sw * 60.0 / secs, 2))
                    print(rec_name, probe, who, thr, out["%s|%s|%s|%.2f" % (rec_name, probe, who, thr)], flush=True)
    json.dump(dict(frames=len(T), secs=round(secs, 1), rows=out), open("reports/DoanQuocKien/week-11/ident_r/door_lock_%s.json" % enc_name, "w"), indent=1)


def cohort_eval(enc_name, encode):
    """Which of the two crossing boxes is the target (HNHL+KR, 597 frames with both people, oracle = closer to the r_det robot reference, full embedding)? Door gallery (head and chest) vs the
    head-and-chest band of each track box. Scores: absolute (mean prototype / max over the gallery) and RELATIVE ones that subtract the probe's best score against a cohort: public strangers
    (Market-1501 test, 300 identities x 3 crops, band top 45 %, no team member) or the other enrolled team members (optimistic: the distractor is enrolled). Metrics: per-frame pairwise accuracy
    (target box scores above the other box), AUC, and the same after a per-track EMA (alpha 0.2). Each target person is the dev for the other (cohort size fixed a priori, nothing tuned)."""
    import pickle, random
    from tools.ident_r_lock import auc
    u = lambda v: v / np.linalg.norm(v)
    T = pickle.load(open(DOOR / "_cross_tracks.pkl", "rb"))
    U = np.load(CACHE / ("lock_up45_%s.npz" % enc_name)); up = {tuple(kj): v for kj, v in zip(U["k"], U["v"])}
    rob = {w: u(np.mean([u(v) for v in np.load("data/rdet/_emb_%s.npz" % r)["gal"]], 0)) for w, r in (("HNHL", "hnhl_1"), ("KR", "kr_2"))}
    def coh():
        rnd = random.Random(SEED); mk = Path("data/public/market1501/extracted/Market-1501-v15.09.15/bounding_box_test"); byid = {}
        for fp in mk.glob("*.jpg"):
            if not fp.name.startswith(("-1", "0000")):
                byid.setdefault(fp.name[:4], []).append(fp)
        ids = sorted(byid); rnd.shuffle(ids); crops = []
        for i in ids[:300]:
            for fp in rnd.sample(byid[i], min(3, len(byid[i]))):
                crops.append(upper(cv2.imread(str(fp)), 0.45))
        return dict(v=encode_batched(encode, crops), n=np.array([len(crops)]))
    C = cached("cohort_up45_%s" % enc_name, coh)["v"]
    gal = {w: gallery_vecs(enc_name, encode, w, ()) for w in PEOPLE}
    frames_ = []
    for k, f in enumerate(T):
        two = {}
        for j, t in enumerate(f["tracks"]):
            if t[3] is not None and (k, j) in up:
                two["HNHL" if u(t[3]) @ rob["HNHL"] > u(t[3]) @ rob["KR"] else "KR"] = (t[0], up[(k, j)])
        if len(two) == 2:
            frames_.append(two)
    print("frames with both tracks", len(frames_))
    def score(who, v, kind):
        g = gal[who]; a = float((g @ v).max())
        cs = (C @ v).reshape(-1, 3).max(1) if len(C) % 3 == 0 else (C @ v)
        team = max(float((gal[o] @ v).max()) for o in PEOPLE if o != who)
        return dict(abs_mean=float(u(np.mean([u(x) for x in g], 0)) @ v), abs_max=a, rel_stranger_top1=a - float(cs.max()), rel_stranger_z=(a - float(cs.mean())) / float(cs.std() + 1e-6),
                    rel_team=a - team, rel_team_plus_stranger=a - max(team, float(cs.max())))[kind]
    out = {}
    for kind in ("abs_mean", "abs_max", "rel_stranger_top1", "rel_stranger_z", "rel_team", "rel_team_plus_stranger"):
        for who, oth in (("HNHL", "KR"), ("KR", "HNHL")):
            ema = {}; pos, neg, pw, pwe = [], [], [], []
            for two in frames_:
                sc = {}
                for lab in ("HNHL", "KR"):
                    tid, v = two[lab]; x = score(who, v, kind); ema[tid] = x if tid not in ema else 0.8 * ema[tid] + 0.2 * x; sc[lab] = (x, ema[tid])
                pos.append(sc[who][0]); neg.append(sc[oth][0]); pw.append(sc[who][0] > sc[oth][0]); pwe.append(sc[who][1] > sc[oth][1])
            out["%s|%s" % (kind, who)] = dict(pairwise=round(float(np.mean(pw)), 3), pairwise_ema=round(float(np.mean(pwe)), 3), auc=round(auc(np.array(pos), np.array(neg)), 3), n=len(pw))
            print("%-24s target %-4s pairwise %.3f  ema %.3f  AUC %.3f  (n %d)" % (kind, who, out["%s|%s" % (kind, who)]["pairwise"], out["%s|%s" % (kind, who)]["pairwise_ema"], out["%s|%s" % (kind, who)]["auc"], len(pw)), flush=True)
    json.dump(out, open("reports/DoanQuocKien/week-11/ident_r/door_cohort_%s.json" % enc_name, "w"), indent=1)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--encoder", default="ain"); ap.add_argument("--stage", default="run"); ap.add_argument("--quick", action="store_true"); a = ap.parse_args()
    encode = load_encoder(a.encoder)
    recipes = [(), ("far",), ("key",), ("fish",), ("dark",), ("squash",), ("cut",), ("combo",), ("far", "key", "fish", "dark"), ("far", "key", "fish", "dark", "squash", "cut")]
    kinds = ["full", "up45", "up35", "mid"]
    if a.quick:
        recipes = [(), ("key",), ("far", "key", "fish", "dark")]; kinds = ["full", "up45", "up35"]
    if a.stage == "lock":
        return lock_replay(a.encoder, encode)
    if a.stage == "cohort":
        return cohort_eval(a.encoder, encode)
    P = {k: {w: probe_vecs(a.encoder, encode, w, k) for w in PEOPLE} for k in kinds}
    print("door crops", {w: len(door_crops(w)) for w in PEOPLE})
    table = {}
    for rc in recipes:
        G = {w: gallery_vecs(a.encoder, encode, w, rc) for w in PEOPLE}
        for k in kinds:
            res = rank1(G, {w: (P[k][w]["v"], P[k][w]["mark"]) for w in PEOPLE})
            m, lo, hi = boot(res)
            per = {w: float(res[w][0].mean()) for w in PEOPLE}
            table[("+".join(rc) or "plain", k)] = dict(overall=m, lo=lo, hi=hi, **per, n={w: int(len(res[w][0])) for w in PEOPLE})
            print("%-28s probe %-5s overall %.3f [%.3f-%.3f]  %s" % ("+".join(rc) or "plain", k, m, lo, hi, " ".join("%s %.2f" % (w, per[w]) for w in PEOPLE)), flush=True)
    # leave-one-identity-out selection over (recipe, probe kind): choose on the other two people, report on the held-out one
    out = {}
    names = list(table)
    for held in PEOPLE:
        others = [w for w in PEOPLE if w != held]
        best = max(names, key=lambda n: np.mean([table[n][w] for w in others]))
        out[held] = dict(chosen="%s|%s" % best, dev=float(np.mean([table[best][w] for w in others])), held_out=table[best][held], plain_full_held=table[("plain", "full")][held])
    print(json.dumps(out, indent=1))
    json.dump(dict(encoder=a.encoder, table={"%s|%s" % k: v for k, v in table.items()}, loio=out), open("reports/DoanQuocKien/week-11/ident_r/door_%s.json" % a.encoder, "w"), indent=1)


if __name__ == "__main__":
    main()
