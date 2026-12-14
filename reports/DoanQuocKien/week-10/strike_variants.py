"""Offline strike-rule variants on saved D4 pose samples (HNHL w9 calibration/test sets) + extra negatives (D6/D7, t = robot t_cap).
Detectors take (t, sample)->bool like BboxStrikeBaseline. Hypothesis tool: chosen on cal sets, reported on test sets; limits not met stay limits.
Run: PYTHONPATH=. python reports/DoanQuocKien/week-10/strike_variants.py"""
import csv, json, logging, math, sys
logging.disable(logging.CRITICAL)
from collections import deque
from pathlib import Path
from sentry.app.strike_eval import evaluate_false_triggers, evaluate_onsets, StrikeEvalConfig, StateMachineConfig
ROOT = Path(__file__).resolve().parents[3]


class Rule:
    """growth rule on a box measure over window_s; opts: persist (consecutive hits), both (area AND height grow), single (people_count==1)."""
    def __init__(self, measure="area", growth=0.4, window_s=0.1, persist=1, both=0.0, single=False, min_area=400.0):
        self.m, self.g, self.w, self.p, self.b, self.s, self.min_area = measure, growth, window_s, persist, both, single, min_area
        self.reset()

    def reset(self):
        self.h, self.run, self.last_t = deque(), 0, None

    @staticmethod
    def dims(bb):
        return max(0.0, bb[2] - bb[0]), max(0.0, bb[3] - bb[1])

    def __call__(self, t, s):
        bb = s.get("bbox")
        if self.last_t is not None and t <= self.last_t: self.h.clear(); self.run = 0
        self.last_t = t
        if bb is None or (self.s and s.get("people_count", 1) != 1):
            self.h.clear(); self.run = 0; return False
        w, h = self.dims(bb); a = w * h
        if a < self.min_area: self.h.clear(); self.run = 0; return False
        while self.h and self.h[0][0] < t - self.w: self.h.popleft()
        hit = False
        for tp, wp, hp in self.h:
            ap = wp * hp
            if ap < self.min_area: continue
            ga, gh = (a - ap) / ap, (h - hp) / hp
            g = ga if self.m == "area" else gh
            if g > self.g and (self.b <= 0 or min(ga, gh) > self.b):
                hit = True; break
        self.h.append((t, w, h))
        self.run = self.run + 1 if hit else 0
        return self.run >= self.p


class KeyRule:
    """shoulder-width growth (COCO keypoints 5,6, conf > 0.5 both) over window_s; persist consecutive hits. Keypoints survive box jitter."""
    def __init__(self, growth=0.3, window_s=0.2, persist=1, min_w=12.0):
        self.g, self.w, self.p, self.min_w = growth, window_s, persist, min_w
        self.reset()

    def reset(self):
        self.h, self.run, self.last_t = deque(), 0, None

    def __call__(self, t, s):
        if self.last_t is not None and t <= self.last_t: self.h.clear(); self.run = 0
        self.last_t = t
        k, c = s.get("keypoints_xy"), s.get("keypoints_conf")
        if k is None or c is None or c[5] < 0.5 or c[6] < 0.5:
            self.h.clear(); self.run = 0; return False
        sw = math.hypot(k[5][0] - k[6][0], k[5][1] - k[6][1])
        if sw < self.min_w: self.h.clear(); self.run = 0; return False
        while self.h and self.h[0][0] < t - self.w: self.h.popleft()
        hit = any((sw - wp) / wp > self.g for _, wp in self.h)
        self.h.append((t, sw)); self.run = self.run + 1 if hit else 0
        return self.run >= self.p


class Armed:
    """Fire the inner rule only if the person was nearly still before (box centre moved < still_frac x box height over the previous
    `back_s` seconds, ending 0.3 s ago): the design arms the strike only in HOLD (target stationary). Offline proxy for HOLD."""
    def __init__(self, inner, still_frac=0.5, back_s=1.0, gap_s=0.3):
        self.inner, self.sf, self.back, self.gap = inner, still_frac, back_s, gap_s
        self.reset()

    def reset(self):
        self.inner.reset(); self.c = deque()

    def __call__(self, t, s):
        bb = s.get("bbox")
        hit = self.inner(t, s)
        if bb is None: self.c.clear(); return False
        cx, cy, h = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2, max(bb[3] - bb[1], 1.0)
        while self.c and self.c[0][0] < t - self.back - self.gap: self.c.popleft()
        old = [x for x in self.c if x[0] <= t - self.gap]
        armed = len(old) >= 3 and max(math.hypot(a[1] - b[1], a[2] - b[2]) for a in old for b in old) < self.sf * h
        self.c.append((t, cx, cy))
        return bool(hit and armed)


def load(d):
    return [json.loads(l) for l in (ROOT / d / "pose" / "pose.jsonl").open(encoding="utf-8")]

def onsets(d):
    out = []
    for r in csv.DictReader((ROOT / d / "events.csv").open(encoding="utf-8")):
        if r["label"] == "lunge" and r["valid"].lower() == "true":
            out.append(float(r["refined_t_local"] or r["t_local"]))
    return out

def score(det_fn, lunge_dirs, neg_dirs, extra_neg):
    cfg, sm = StrikeEvalConfig.from_toml(), StateMachineConfig.from_toml()
    pos = m = 0
    for d in lunge_dirs:
        o = onsets(d); r = evaluate_onsets(load(d), o, detector=det_fn(), cfg=cfg); pos += r["total_onsets"]; m += r["matched_onsets"]
    fp = 0; secs = 0.0
    for kind, d in [("w9", x) for x in neg_dirs] + [("extra", x) for x in extra_neg]:
        samples = load(d) if kind == "w9" else [dict(t=r["t_cap"], bbox=r["bbox"], epoch=r["epoch"], people_count=r["people_count"]) for r in (json.loads(l) for l in (ROOT / "data" / d / "pose-strike1206" / "strikes.jsonl").open(encoding="utf-8"))]
        r = evaluate_false_triggers(samples, detector=det_fn(), cfg=cfg, sm_cfg=sm)
        fp += r["false_trigger_episodes"]; secs += r["duration_s"]
    return dict(recall=round(m / max(pos, 1), 3), onsets=pos, matched=m, fp=fp, neg_s=round(secs), fp_per_5min=round(fp / max(secs, 1) * 300, 2))

if __name__ == "__main__":
    CAL_L, CAL_N, TEST_L, TEST_N = ["data/D4/w9/cal-lunge"], ["data/D4/w9/cal-neg"], ["data/D4/w9/test-lunge"], ["data/D4/w9/test-neg"]
    EXTRA = ["D7_neg_1128", "D6_reid_1128_s1", "D6_reid_1128_s1b", "D6_reid_1128_s2"]
    variants = {"area0.40 (deployed)": lambda: Rule(), "area0.40 persist2": lambda: Rule(persist=2), "area0.40 win0.2": lambda: Rule(window_s=0.2), "armed(still) area0.40": lambda: Armed(Rule()), "armed(still) shoulder0.30 win0.2": lambda: Armed(KeyRule()), "armed(still) area0.40 win0.2": lambda: Armed(Rule(window_s=0.2)), "shoulder0.30 win0.2": lambda: KeyRule(), "shoulder0.30 win0.2 persist2": lambda: KeyRule(persist=2), "shoulder0.20 win0.3": lambda: KeyRule(0.2,0.3), "shoulder0.50 win0.2": lambda: KeyRule(0.5,0.2), "area0.40 win0.3": lambda: Rule(window_s=0.3), "area0.40 win0.3 persist2": lambda: Rule(window_s=0.3, persist=2), "area0.60 win0.3": lambda: Rule(growth=0.6, window_s=0.3), "area0.60 win0.3 persist2 w&h": lambda: Rule(growth=0.6, window_s=0.3, persist=2, both=0.2), "area0.40 single-person": lambda: Rule(single=True),
                "height0.20": lambda: Rule("h", 0.20), "height0.30": lambda: Rule("h", 0.30), "area0.40 + width&height>0.15": lambda: Rule(both=0.15),
                "area0.40 + w&h>0.2 persist2": lambda: Rule(both=0.2, persist=2), "area0.40 single persist2 w&h>0.15": lambda: Rule(single=True, persist=2, both=0.15)}
    res = {}
    for k, f in variants.items():
        res[k] = {"cal": score(f, CAL_L, CAL_N, []), "test": score(f, TEST_L, TEST_N, []), "extra_neg": score(f, [], [], EXTRA)}
        print("%-36s cal r=%.2f fp5=%-5s | test r=%.2f fp5=%-5s | extra fp5=%s" % (k, res[k]["cal"]["recall"], res[k]["cal"]["fp_per_5min"], res[k]["test"]["recall"], res[k]["test"]["fp_per_5min"], res[k]["extra_neg"]["fp_per_5min"]), flush=True)
    json.dump(res, open(Path(__file__).with_name("strike_variants.json"), "w"), indent=1)
