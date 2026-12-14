"""Offline strike-rule study (2026-12-11): why the live LungeDetector fired on 0/12 lunges on 12-10, and which
timestamp-windowed growth rule reaches the plan row (recall >= 90 %, <= 1 false trigger / 5 min, latency <= 150 ms).

  # 1. once per pursuit run: raw YOLOv8n person boxes + YOLOv8n-pose on the saved frames -> <run>/offline_1211.jsonl (GPU)
  python -m tools.strike_rule_1211 infer --run <data>/pursuit/strike_1211_lunge_1 --det-weights yolov8n.pt --pose-weights yolov8n-pose.pt
  # 2. reproduce the miss, sweep the rule grid on the calibration set, score the selected rules on the held-out sets
  python -m tools.strike_rule_1211 sweep --data <data> --out reports/DoanQuocKien/week-10/strike_rule_1211.json

Calibration set (selection only): D4 11-27, all 24 lunges (key-press onsets) + D4 negatives (cal-neg, test-neg, the
neg_start/neg_end gaps inside the lunge sessions). Held out (never used to choose): the 12-10 pursuit lunge run (12
step lunges from a frame review, reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv; the run minus +-guard around
them is a further negative set), the 12-10 walk run, and the 11-28 D6/D7 walking recordings.
The sweep uses a fast scorer with the harness semantics (sentry.app.strike_eval evaluate_onsets / evaluate_false_triggers:
EVADE + cooldown gating); the selected and the deployed rule are re-scored through the harness itself (harness_check).
Frames hold faces: nothing here copies frames; the derived JSONL stays in the git-ignored data folder.
"""
import argparse
import csv
import json
import math
from collections import deque
from pathlib import Path

import numpy as np

FRAME_SIZE = (640, 480)
IOU_MATCH = 0.4          # same as tools/pursue_live.py TRUNK_IOU: pose/raw box <-> tracked target box
KP_CONF = 0.5            # [strike] keypoint_confidence
MEASURES = ("area", "height", "width", "shoulder", "torso")


def _kp_len(s, a, b):
    """Distance between COCO keypoints (or keypoint-pair midpoints) a and b if all are confident, else None."""
    k, c = s.get("keypoints_xy"), s.get("keypoints_conf")
    if k is None or c is None:
        return None
    idx = [i for p in (a, b) for i in (p if isinstance(p, tuple) else (p,))]
    if any(c[i] < KP_CONF for i in idx):
        return None
    pt = lambda p: np.mean([k[i] for i in p], axis=0) if isinstance(p, tuple) else np.asarray(k[p], float)
    return float(np.linalg.norm(pt(a) - pt(b)))


def measure(s, name):
    """Scalar size cue of one sample; None = no valid value (the rule resets its history, like LungeDetector)."""
    b = s.get("bbox")
    if b is None or len(b) != 4 or not (b[2] > b[0] and b[3] > b[1]):
        return None
    w, h = b[2] - b[0], b[3] - b[1]
    if w * h < 400.0:                                   # [strike] min_bbox_area_px2
        return None
    if name in ("area", "height", "width"):
        size = s.get("frame_size")
        if size is not None and (b[0] <= 0 or b[1] <= 0 or b[2] >= size[0] or b[3] >= size[1]):
            return None                                 # edge_cut, as LungeDetector
        return {"area": w * h, "height": h, "width": w}[name]
    if name == "shoulder":
        return _kp_len(s, 5, 6)
    if name == "torso":
        return _kp_len(s, (5, 6), (11, 12))
    raise ValueError(name)


class GrowthRule:
    """Fire when measure(t) / min(measure over the previous window_s) - 1 > growth for `persist` consecutive samples.

    Clock = sample t_cap (else t); a clock step back, an epoch or track change or an invalid measure clears the history.
    measure='area', persist=1 reproduces sentry.perception.pose.LungeDetector (tests/test_strike_rule_1211.py).
    """

    def __init__(self, measure="area", growth=0.40, window_s=0.10, persist=1):
        self.m, self.g, self.w, self.p = measure, float(growth), float(window_s), int(persist)
        self.reset()

    def reset(self):
        self.h, self.run, self.last_t, self.key, self.last_growth = deque(), 0, None, None, 0.0

    def growth(self, t, s):
        t = float(s.get("t_cap", t))
        key = (s.get("epoch", 0), s.get("track_id", 0))
        if self.last_t is not None and t <= self.last_t or key != self.key:
            self.h.clear()
        dup = self.last_t is not None and t == self.last_t
        self.last_t, self.key = t, key
        v = None if dup else measure(s, self.m)
        if v is None or v <= 0:
            if not dup:
                self.h.clear()
            self.last_growth = 0.0
            return 0.0
        while self.h and t - self.h[0][0] > self.w + 1e-6:
            self.h.popleft()
        g = v / min(x for _, x in self.h) - 1.0 if self.h else 0.0
        self.h.append((t, v))
        self.last_growth = g
        return g

    def __call__(self, t, s):
        hit = self.growth(t, s) > self.g
        self.run = self.run + 1 if hit else 0
        return self.run >= self.p


# ---------------------------------------------------------------- loading
def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def read_log(run_dir):
    """log.csv of tools.pursue_live -> [(t, target_id, dist_m, {track_id: box})]; t = laptop receive time (t_cap is not logged)."""
    rows = []
    with open(Path(run_dir) / "log.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            tracks = {}
            for part in filter(None, r["tracks"].split(";")):
                i, box = part.split(":")
                tracks[int(i)] = tuple(float(v) for v in box.split(","))
            rows.append((float(r["t"]), int(r["track_id"]) if r["track_id"] else None,
                         float(r["dist_m"]) if r["dist_m"] else None, tracks))
    return rows


def pursuit_samples(run_dir, source="tracker", off_path=None):
    """Target stream of a pursuit run. source: tracker (the ByteTrack Kalman box the live detector got), det (raw YOLOv8n
    box with IoU >= 0.4 to it) or pose (YOLOv8n-pose person with IoU >= 0.4 to it, with keypoints, as --evade-pose)."""
    log = read_log(run_dir)
    off = None
    if source != "tracker":
        p = Path(off_path or Path(run_dir) / "offline_1211.jsonl")
        off = {round(r["t"], 3): r for r in (json.loads(l) for l in p.open(encoding="utf-8"))}
    out = []
    for t, tid, dist, tracks in log:
        s = dict(t=t, t_cap=t, epoch=0, track_id=tid or 0, frame_size=FRAME_SIZE, people_count=len(tracks),
                 dist_m=dist, bbox=None)
        target = tracks.get(tid) if tid is not None else None
        if target is not None and source == "tracker":
            s["bbox"] = target
        elif target is not None:
            cands = off[round(t, 3)]["det" if source == "det" else "pose"]
            best = max(cands, key=lambda c: iou(target, c["bbox"]), default=None)
            if best is not None and iou(target, best["bbox"]) >= IOU_MATCH:
                s["bbox"] = tuple(best["bbox"])
                if source == "pose":
                    s["keypoints_xy"], s["keypoints_conf"] = best["kxy"], best["kconf"]
        out.append(s)
    return out


def pose_samples(path):
    """pose.jsonl of tools.detect_lunges (D4 w9 sessions, D6/D7 pose-strike1206): t = laptop/robot clock, t_cap = robot."""
    return [json.loads(l) for l in Path(path).open(encoding="utf-8")]


def events(path):
    """events.csv -> (lunge onsets, negative intervals) on the laptop t_local clock."""
    onsets, starts, ivals = [], {}, []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["valid"].lower() != "true":
                continue
            t = float(r["refined_t_local"] or r["t_local"])
            lab = r["label"]
            if lab == "lunge":
                onsets.append(t)
            elif lab.endswith("neg_start"):
                starts[lab] = t
            elif lab.endswith("neg_end"):
                ivals.append((starts.pop(lab.replace("_end", "_start")), t))
    return onsets, ivals


def onsets_csv(path, t_end, guard=(-1.0, 2.0)):
    """Frame-reviewed 12-10 labels -> (lunge onsets, negative intervals of the same run). The negatives are the run minus
    `guard` around every lunge and swing-only event; the not_lunge rows (slow walk, knee raise, gestures) stay in them."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    onsets = sorted(float(r["t_onset"]) for r in rows if r["kind"] == "lunge")
    ivals, start = [], 0.0
    for o in sorted(float(r["t_onset"]) for r in rows if r["kind"] in ("lunge", "swing_only")):
        if o + guard[0] > start:
            ivals.append((start, o + guard[0]))
        start = max(start, o + guard[1])
    ivals.append((start, t_end))
    return onsets, ivals


# ---------------------------------------------------------------- statistics
def wilson(k, n, z=1.96):
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 3), round(min(1.0, c + h), 3))


def poisson_per5(k, seconds):
    """Exact (Garwood) 95 % interval of a count, as a rate per 5 min."""
    from scipy.stats import chi2
    lo = 0.0 if k == 0 else chi2.ppf(0.025, 2 * k) / 2
    hi = chi2.ppf(0.975, 2 * k + 2) / 2
    f = 300.0 / seconds
    return (round(lo * f, 2), round(hi * f, 2))


# ---------------------------------------------------------------- fast scoring (sweep), checked against the harness
EVADE_S, REFRACTORY_S, PRE_S, POST_S = 0.40, 1.40, 0.15, 0.60   # evade_duration_s; + evade_cooldown_s; evaluate_onsets tolerances


class Prepared:
    """One recording with cached growth series per (measure, window); flags -> harness-equivalent counts."""

    def __init__(self, samples, onsets=None, ivals=None):
        from sentry.app.strike_eval import evaluate_false_triggers
        self.samples, self.onsets, self.ivals = samples, sorted(onsets or []), ivals
        self.t = np.array([s["t"] for s in samples])
        self.ep = np.array([s.get("epoch", 0) for s in samples])
        self.mask = np.ones(len(samples), bool) if ivals is None else \
            np.any([(self.t >= a) & (self.t <= b) for a, b in ivals], axis=0)
        self.secs = None
        if onsets is None:
            r = evaluate_false_triggers([dict(s, strike=False) for s in samples], negative_intervals=ivals)
            self.secs = r["duration_s"]
        self._g = {}

    def growth(self, m, w):
        if (m, w) not in self._g:
            r = GrowthRule(m, 0, w)
            self._g[m, w] = np.array([r.growth(s["t"], s) for s in self.samples])
        return self._g[m, w]

    def flags(self, rule):
        hit = self.growth(rule["measure"], rule["window_s"]) > rule["growth"]
        if rule["persist"] == 1:
            return hit
        run, prev, out = 0, -2, np.zeros_like(hit)
        for i in np.flatnonzero(hit):
            run, prev = (run + 1 if i == prev + 1 else 1), i
            out[i] = run >= rule["persist"]
        return out

    def triggers(self, f):
        """evaluate_onsets clustering: a new trigger when the previous hit (same epoch) is > EVADE_S earlier."""
        out, last, last_ep = [], None, None
        for i in np.flatnonzero(f):
            if last is None or self.ep[i] != last_ep or self.t[i] - last > EVADE_S:
                out.append(self.t[i])
            last, last_ep = self.t[i], self.ep[i]
        return out

    def matched(self, f):
        trig, used, delays = self.triggers(f), set(), []
        for o in self.onsets:
            hits = [j for j, x in enumerate(trig) if j not in used and o - PRE_S <= x <= o + POST_S]
            if hits:
                used.add(hits[0])
                delays.append((trig[hits[0]] - o) * 1000.0)
        return delays

    def false_triggers(self, f):
        """evaluate_false_triggers evade_entries: in-interval hits accepted when >= REFRACTORY_S after the last accepted."""
        n, last, last_ep = 0, None, None
        for i in np.flatnonzero(f & self.mask):
            if last_ep is not None and self.ep[i] != last_ep:
                last = None
            last_ep = self.ep[i]
            if last is None or self.t[i] - last >= REFRACTORY_S - 1e-9:
                n, last = n + 1, self.t[i]
        return n


def fast_score(rule, lunge_sets, neg_sets):
    n = k = fp = 0
    delays, secs = [], 0.0
    for p in lunge_sets:
        d = p.matched(p.flags(rule))
        n, k, delays = n + len(p.onsets), k + len(d), delays + d
    for p in neg_sets:
        fp, secs = fp + p.false_triggers(p.flags(rule)), secs + p.secs
    out = dict(onsets=n, matched=k)
    if n:
        out.update(recall=round(k / n, 3), recall_ci95=wilson(k, n),
                   median_delay_ms=round(float(np.median(delays)), 1) if delays else None,
                   p95_delay_ms=round(float(np.percentile(delays, 95)), 1) if delays else None)
    if secs:
        out.update(false_triggers=fp, neg_s=round(secs, 1), fp_per_5min=round(fp / secs * 300, 2), fp_ci95=poisson_per5(fp, secs))
    return out


# ---------------------------------------------------------------- scoring through the harness (reported numbers)
def flagged(samples, rule):
    """Copy of samples with 'strike' set by the rule (streamed once), so the harness uses the flags."""
    rule.reset()
    return [dict(s, strike=bool(rule(s["t"], s))) for s in samples]


def score(rule_fn, lunge_sets, neg_sets):
    """lunge_sets: [(samples, onsets)]; neg_sets: [(samples, intervals or None)] -> recall/latency/false-trigger dict."""
    from sentry.app.strike_eval import evaluate_false_triggers, evaluate_onsets, StrikeEvalConfig
    from sentry.app.state_machine import StateMachineConfig
    cfg, sm = StrikeEvalConfig.from_toml(), StateMachineConfig.from_toml()
    n = k = 0
    delays = []
    for samples, onsets in lunge_sets:
        r = evaluate_onsets(flagged(samples, rule_fn()), onsets, cfg=cfg)
        n, k = n + r["total_onsets"], k + r["matched_onsets"]
        delays += r["delays_ms"]
    fp = 0
    secs = 0.0
    for samples, ivals in neg_sets:
        r = evaluate_false_triggers(flagged(samples, rule_fn()), cfg=cfg, sm_cfg=sm, negative_intervals=ivals)
        fp, secs = fp + r["evade_entries"], secs + r["duration_s"]
    out = dict(onsets=n, matched=k)
    if n:
        out.update(recall=round(k / n, 3), recall_ci95=wilson(k, n),
                   median_delay_ms=round(float(np.median(delays)), 1) if delays else None,
                   p95_delay_ms=round(float(np.percentile(delays, 95)), 1) if delays else None)
    if secs:
        out.update(false_triggers=fp, neg_s=round(secs, 1), fp_per_5min=round(fp / secs * 300, 2),
                   fp_ci95=poisson_per5(fp, secs))
    return out


def live_detector_replay(samples):
    """The real LungeDetector with the 12-10 settings, fed exactly as tools/pursue_live.py fed it (box, track, frame size)."""
    from sentry.perception.pose import LungeDetector, LungeSettings
    det = LungeDetector(LungeSettings())
    fires, reasons, gmax = 0, {}, 0.0
    for s in samples:
        r = det.update(s["t_cap"], s["bbox"], track_id=s["track_id"], epoch=0, frame_size=s["frame_size"],
                       keypoints_xy=s.get("keypoints_xy"), keypoints_conf=s.get("keypoints_conf"))
        fires += r.strike
        reasons[r.reason] = reasons.get(r.reason, 0) + 1
        gmax = max(gmax, r.area_growth)
    return dict(fires=fires, max_area_growth=round(gmax, 3), reasons=reasons)


def grid():
    th = {"area": np.arange(0.10, 1.51, 0.05), "height": np.arange(0.04, 0.61, 0.02),
          "width": np.arange(0.10, 1.01, 0.05), "shoulder": np.arange(0.10, 1.01, 0.05),
          "torso": np.arange(0.10, 1.01, 0.05)}
    for m in MEASURES:
        for w in (0.10, 0.15, 0.20, 0.30, 0.40, 0.50):
            for p in (1, 2, 3):
                for g in th[m]:
                    yield dict(measure=m, growth=round(float(g), 2), window_s=w, persist=p)


def name(r):
    return "%s>%.2f in %.2fs x%d" % (r["measure"], r["growth"], r["window_s"], r["persist"])


def sweep(data, out, onsets_path):
    import logging
    logging.disable(logging.CRITICAL)
    data = Path(data)
    w9 = data / "D4" / "w9"
    d4 = {s: pose_samples(w9 / s / "pose" / "pose.jsonl") for s in ("cal-lunge", "test-lunge", "cal-neg", "test-neg")}
    ev = {s: events(w9 / s / "events.csv") for s in d4}
    lunge, walk = data / "pursuit" / "strike_1211_lunge_1", data / "pursuit" / "strike_1211_walk_1"
    src = {k: pursuit_samples(lunge, k) for k in ("tracker", "det", "pose")}
    walk_src = {k: pursuit_samples(walk, k) for k in ("tracker", "det", "pose")}
    on1210, gaps1210 = onsets_csv(onsets_path, src["tracker"][-1]["t"])
    extra_raw = [pose_samples(data / d / "pose-strike1206" / "pose.jsonl")
                 for d in ("D7_neg_1128", "D6_reid_1128_s1", "D6_reid_1128_s1b", "D6_reid_1128_s2")]
    res = dict(onsets_1210=on1210, gap_intervals_1210=gaps1210)

    # 1. reproduce the 12-10 miss with the real detector; why the walk run could not fire either
    res["live_replay"] = {k: live_detector_replay(v) for k, v in [("lunge_tracker", src["tracker"]), ("lunge_det", src["det"]),
                                                                  ("lunge_pose", src["pose"]), ("walk_tracker", walk_src["tracker"])]}
    tw = np.array([s["t"] for s in walk_src["tracker"]])
    res["walk_frame_dt"] = dict(median=round(float(np.median(np.diff(tw))), 3), frac_over_100ms=round(float((np.diff(tw) > 0.1).mean()), 3))

    # 2. per-trial peak 100 ms area growth near the onset, by box source (the Kalman box flattens the lunge)
    peak = {}
    for k, v in src.items():
        r = GrowthRule("area", 0, 0.10)
        g, t = np.array([r.growth(s["t"], s) for s in v]), np.array([s["t"] for s in v])
        peak[k] = [round(float(g[(t >= o - PRE_S) & (t <= o + POST_S)].max()), 3) for o in on1210]
    res["peak_area_growth_100ms_per_trial"] = peak

    # 3. sweep on the calibration set only (D4 11-27) with the fast harness-equivalent scorer
    CAL_L = [Prepared(d4[s], ev[s][0]) for s in ("cal-lunge", "test-lunge")]
    CAL_N = [Prepared(d4[s], ivals=ev[s][1]) for s in d4]
    H_L = {k: Prepared(v, on1210) for k, v in src.items()}
    H_N = {k: Prepared(v) for k, v in walk_src.items()}
    H_G = {k: Prepared(v, ivals=gaps1210) for k, v in src.items()}
    X_N = [Prepared(v) for v in extra_raw]
    rows = [dict(r, cal=fast_score(r, CAL_L, CAL_N)) for r in grid()]
    key = lambda x: (-x["cal"]["recall"], x["cal"]["fp_per_5min"], x["cal"]["median_delay_ms"] or 1e9)
    ok = sorted([x for x in rows if x["cal"]["fp_per_5min"] <= 1.0], key=key)
    res["grid_size"] = len(rows)
    res["calibration_front"] = [dict(rule=name(x), **x["cal"]) for x in ok[:15]]
    res["best_recall_any_fp"] = [dict(rule=name(x), **x["cal"]) for x in sorted(rows, key=key)[:5]]

    # 4. held-out scores: the selected rule, the best rule of each measure, the deployed rule
    best = {}
    for x in ok:
        best.setdefault(x["measure"], x)
    deployed = dict(measure="area", growth=0.40, window_s=0.10, persist=1)
    chosen = ([("selected", ok[0])] + [("best " + m, x) for m, x in best.items() if x is not ok[0]]
              + [("deployed", dict(deployed, cal=fast_score(deployed, CAL_L, CAL_N)))])
    held = []
    for tag, x in chosen:
        r = {k: x[k] for k in ("measure", "growth", "window_s", "persist")}
        h = dict(tag=tag, rule=name(r), cal=x["cal"],
                 d4_cal_split=fast_score(r, CAL_L[:1], [CAL_N[0], CAL_N[2]]),
                 d4_test_split=fast_score(r, CAL_L[1:], [CAL_N[1], CAL_N[3]]),
                 extra_neg=fast_score(r, [], X_N))
        for k in ("pose", "det", "tracker"):
            if k == "pose" or r["measure"] not in ("shoulder", "torso"):
                h["held_1210_" + k] = fast_score(r, [H_L[k]], [H_N[k]])
                h["gaps_1210_" + k] = fast_score(r, [], [H_G[k]])
        held.append(h)
    res["heldout"] = held

    # 5. cross-check the fast scorer against sentry.app.strike_eval for the selected and the deployed rule
    checks = []
    for tag, x in (chosen[0], chosen[-1]):
        r = {k: x[k] for k in ("measure", "growth", "window_s", "persist")}
        f = lambda r=r: GrowthRule(**r)
        for nm, ls, ns, fl, fn in [("d4", [(p.samples, p.onsets) for p in CAL_L], [(p.samples, p.ivals) for p in CAL_N], CAL_L, CAL_N),
                                   ("1210_pose", [(src["pose"], on1210)], [(walk_src["pose"], None)], [H_L["pose"]], [H_N["pose"]]),
                                   ("extra", [], [(v, None) for v in extra_raw], [], X_N)]:
            a, b = score(f, ls, ns), fast_score(r, fl, fn)
            same = all(a.get(k) == b.get(k) for k in ("matched", "false_triggers", "median_delay_ms"))
            checks.append(dict(rule=name(r), set=nm, harness=a, same=same))
    res["harness_check"] = checks

    # 6. in-sample ceiling on 12-10 pose boxes (tuned on the held-out data itself): NOT a result, shows the data's limit
    ceil = []
    for r in grid():
        h = fast_score(r, [H_L["pose"]], [H_N["pose"], H_G["pose"]] + CAL_N)
        if h["fp_per_5min"] <= 1.0:
            ceil.append(dict(rule=name(r), **h))
    ceil.sort(key=lambda x: (-x["recall"], x["fp_per_5min"]))
    res["in_sample_ceiling_1210_pose"] = ceil[:5]
    Path(out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


# ---------------------------------------------------------------- inference
def infer(run_dir, det_weights, pose_weights, device="0", out_path=None):
    import cv2
    from ultralytics import YOLO
    det, pose = YOLO(str(det_weights)), YOLO(str(pose_weights))
    run_dir = Path(run_dir)
    out = Path(out_path or run_dir / "offline_1211.jsonl").open("w", encoding="utf-8")
    for t, *_ in read_log(run_dir):
        img = cv2.imread(str(run_dir / "frames" / ("%.3f.jpg" % t)))
        if img is None:
            raise FileNotFoundError("frame for t=%.3f" % t)
        d = det.predict(img, imgsz=640, conf=0.10, classes=[0], device=device, verbose=False)[0]   # [tracking] track_low_thresh
        p = pose.predict(img, imgsz=640, conf=0.3, device=device, verbose=False)[0]               # YOLOPoseEstimator defaults
        rec = dict(t=t, det=[dict(bbox=[round(float(v), 2) for v in b], conf=round(float(c), 3))
                             for b, c in zip(d.boxes.xyxy.cpu().numpy(), d.boxes.conf.cpu().numpy())],
                   pose=[] if p.keypoints is None or p.keypoints.conf is None else
                   [dict(bbox=[round(float(v), 2) for v in b], conf=round(float(c), 3),
                         kxy=np.round(k, 2).tolist(), kconf=np.round(kc, 3).tolist())
                    for b, c, k, kc in zip(p.boxes.xyxy.cpu().numpy(), p.boxes.conf.cpu().numpy(),
                                           p.keypoints.xy.cpu().numpy(), p.keypoints.conf.cpu().numpy())])
        out.write(json.dumps(rec) + "\n")
    out.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("infer")
    a.add_argument("--run", required=True)
    a.add_argument("--det-weights", required=True)
    a.add_argument("--pose-weights", required=True)
    a.add_argument("--device", default="0")
    a.add_argument("--out", default=None, help="default <run>/offline_1211.jsonl; set for read-only data folders")
    b = sub.add_parser("sweep")
    b.add_argument("--data", required=True, help="the repo's data folder (git-ignored)")
    b.add_argument("--out", required=True)
    b.add_argument("--onsets", default="reports/DoanQuocKien/week-10/strike_1211_lunge_onsets.csv")
    args = ap.parse_args()
    if args.cmd == "infer":
        infer(args.run, args.det_weights, args.pose_weights, args.device, args.out)
    else:
        res = sweep(args.data, args.out, args.onsets)
        print(json.dumps({k: res[k] for k in ("live_replay", "calibration_front")}, indent=1))


if __name__ == "__main__":
    main()
