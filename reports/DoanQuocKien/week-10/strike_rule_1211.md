# Strike rule study, 2026-12-11 (offline, no robot)

Plan row (Implementation Plan 4.3, "Strike detection"): recall >= 90 % on lunges, <= 1 false trigger per 5 min of
walking, latency <= 150 ms. Live result on 2026-12-10: 0 fires on the lunge run and 0 in 120 s of walking.

**Result: no variant of the bbox/keypoint growth rule reaches the target on held-out data, so the defaults stay
unchanged.** The 12-10 miss has one main cause, the tracker box (section 2). Fixing it is a code change, proposed
below and not applied.

## Commands

```
# raw YOLOv8n person boxes + YOLOv8n-pose on the saved frames (GPU, ~6 min) -> data/pursuit/<run>/offline_1211.jsonl (git-ignored)
python -m tools.strike_rule_1211 infer --run <data>/pursuit/strike_1211_lunge_1 --det-weights yolov8n.pt --pose-weights yolov8n-pose.pt
python -m tools.strike_rule_1211 infer --run <data>/pursuit/strike_1211_walk_1  --det-weights yolov8n.pt --pose-weights yolov8n-pose.pt
# replay + grid sweep + held-out scoring (~2 min) -> strike_rule_1211.json (all numbers below)
python -m tools.strike_rule_1211 sweep --data <data> --out reports/DoanQuocKien/week-10/strike_rule_1211.json
pytest tests/test_strike_rule_1211.py
```

`tools/strike_rule_1211.py`: `GrowthRule(measure, growth, window_s, persist)` fires when
measure(t) / min(measure over the previous window_s) - 1 > growth on `persist` consecutive frames. It uses timestamps,
and resets on an edge cut, a missing box or a track change. With `area, 0.40, 0.10 s, 1` it is the live
`LungeDetector` (the test checks that they agree frame by frame). Scoring uses the semantics of
`sentry.app.strike_eval`. Onset match: -0.15 to +0.60 s. False triggers are accepted EVADE entries (0.4 s pulse +
1.0 s cooldown). The selected rule and the deployed rule were also re-scored through the harness itself, and every
count matched (`harness_check`: 6/6 equal).

## Data and labels

| set | use | content |
|---|---|---|
| D4 11-27 (`data/D4/w9`, cal + test) | **calibration only** | 24 lunges (key-press onsets), 1993 s of negatives (cal-neg, test-neg and the gaps between lunges); pose boxes; static robot; 20 fps |
| 12-10 lunge run `strike_1211_lunge_1` | held out | 12 step lunges (frame review, below), 126 s, 20 fps, dry run (robot static) |
| 12-10 walk run `strike_1211_walk_1` | held out | 120 s of walking, **8.6 fps** (median dt 0.144 s; 58.5 % of frame gaps > 100 ms), dry run |
| 12-10 lunge run minus lunges | held out | 86 s: the run minus [-1, +2] s around each lunge and swing-only event |
| D6/D7 11-28 | held out | 1913 s of walking, pose boxes |

**12-10 relabel.** The trial sheet was built from range drops, and it is wrong for 4 of its 12 rows. I reviewed the
frames (strips at 0.1 s) and found:

- Trials 10, 11 and 12 are not lunges. They are a slow walk forward, a knee raise in place, and arm gestures.
- Trial 6's t_s (36.3 s) is 1.7 s late. The lunge starts at 34.59 s. The 2.7 m range drop at 35.35 s is a foot-row
  glitch.
- Three step lunges are missing from the sheet: 17.09, 38.19 and 51.40 s.
- There are two swing-only events (bag swung with no step) at 101.9 and 115.1 s. These are the operator's "softer
  ones". They are excluded from both recall and negatives.

That leaves **12 step lunges**. Onset = the first frame where the lead foot leaves the floor (+-0.1 s), listed in
`strike_1211_lunge_onsets.csv`. In every lunge the operator swings a bag with both arms.

## 1. Reproducing the 12-10 miss

Replay of the real `LungeDetector` (12-10 settings), fed the same way `tools/pursue_live.py` fed it (target box,
track id, frame size 640x480):

| input | fires | max 100 ms dA/A | reasons (frames) |
|---|---|---|---|
| lunge run, **ByteTrack box (what ran live)** | **0** | 0.345 | below 2464, edge_cut 35, warmup 15 |
| lunge run, raw YOLOv8n box (IoU >= 0.4 with target) | 39 | 1.176 | |
| lunge run, YOLOv8n-pose box (as with --evade-pose) | 25 | 1.146 | |
| walk run, ByteTrack box | 0 | 0.100 | **warmup 605 / 1034**: no frame inside 100 ms |

Peak 100 ms dA/A in [onset - 0.15, onset + 0.6] s, per lunge:

| box | L1 | L2 | L3 | L4 | L5 | L6 | L7 | L8 | L9 | L10 | L11 | L12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tracker | .22 | .16 | .22 | .26 | .35 | .26 | .18 | .19 | .13 | .17 | .14 | .18 |
| raw det | .56 | 1.15 | .37 | .35 | .47 | 1.07 | .29 | .56 | .47 | .58 | .39 | .48 |
| pose | .57 | .93 | .62 | .36 | .60 | 1.11 | .36 | .62 | .57 | .49 | .31 | .93 |

Why the live detector missed:

1. **The detector got the ByteTrack Kalman box, not the detection.** The Kalman state is (x, y, aspect, h). The
   process noise on aspect is 1e-2 (position) and 1e-5 (velocity) (`third_party/bytetrack/kalman_filter.py`), so the
   box width barely follows a fast change. A lunge with the arms spread widens the raw box by 2 to 3 times in a few
   frames, but the tracked box only reaches 0.13-0.35 dA/A per 100 ms. Height growth over 0.3 s is the same for all
   three boxes (0.15-0.31). The loss is all in the width.
2. **The walk run could not fire at all.** It ran at 8.6 fps, so 605 of its 1034 frames had no previous frame within
   100 ms. "0 false triggers in 120 s" says nothing about the rule.
3. The trial sheet's own 0.345 is the tracker-box number. It confirms cause 1.

## 2. Rule sweep: calibrate on D4, report held out

The grid had 2070 rules:

- measure: area, height, width, shoulder width (COCO 5-6), torso length
- window: 0.10, 0.15, 0.20, 0.30, 0.40 or 0.50 s
- persist: 1, 2 or 3 frames
- thresholds: area 0.10-1.50, height 0.04-0.60, others 0.10-1.00

Selection used **D4 only**: highest recall with <= 1.0 false trigger per 5 min on the D4 negatives, then fewer false
triggers, then lower delay.

- Even with no false-trigger limit, the best D4 recall is 17/24 (0.71, shoulder > 0.20 in 0.15 s), at 19.6 false
  triggers per 5 min.
- At <= 1 false trigger per 5 min the best is 7/24 (0.29).

Recall is with a Wilson 95 % interval. False triggers per 5 min are with a Garwood 95 % interval. Delay is from onset
to detection, median / p95, in ms.

| rule | D4 (calibration) | 12-10 lunges, pose box | 12-10 lunges, tracker box | 12-10 walk (pose) | 12-10 in-run gaps (pose) | D6/D7 walking |
|---|---|---|---|---|---|---|
| **selected: area > 1.10 in 0.50 s, 3 frames** | 7/24 = 0.29 [0.15, 0.49]; 0.45 /5min | **6/12 = 0.50 [0.25, 0.75]**; delay 273 / 480 | 2/12 = 0.17 | 0 in 120 s (0-9.2) | 0 in 86 s (0-12.9) | **1.25 [0.54, 2.47]** (8 in 1913 s) |
| best width: width > 0.95 in 0.50 s, x3 | 7/24 = 0.29; 0.75 /5min | 6/12 = 0.50; 393 / 504 | 0/12 | 5.0 (2 in 120 s) | 0 | 1.10 |
| best height: height > 0.18 in 0.30 s, x3 | 5/24 = 0.21; 0.90 /5min | 4/12 = 0.33; 403 / 443 | 5/12 = 0.42 | 0 | 0 | 2.51 |
| best torso: torso > 0.55 in 0.10 s, x3 | 0/24 | 0/12 | n/a | 0 | 0 | 0 |
| deployed: area > 0.40 in 0.10 s, x1 | 4/24 = 0.17 [0.07, 0.36]; **3.46 /5min** | **9/12 = 0.75 [0.47, 0.91]**; 252 / 512 | **0/12** | 0 (cannot fire at 8.6 fps) | **6.98** (2 in 86 s) | **4.55** (29 in 1913 s) |

D4 split for the selected rule: cal 3/12, 0.22 /5min; test 4/12, 0.95 /5min. For the deployed rule: cal 1/12, 3.09
/5min; test 3/12, 4.26 /5min. The earlier 11-27 scores in strike_variants were 1/12 and 4/12. The test split differs
by one lunge. The cause was not checked; that study used its own rule class.

**Ceiling check (not a result).** I tuned the rule on the 12-10 pose data itself, with false triggers counted on the
walk + gaps + D4 negatives (2199 s). The best was **9/12 = 0.75** (area > 1.20 in 0.50 s) at 0.68 /5min, with a
median delay of 303 ms. So even when overfitted to the test set, bbox growth does not reach 90 % recall.

## 3. Findings

- **Recall.** No rule reaches 90 % on any set.
  - Held-out best at <= 1 false trigger / 5 min on its own walk data: 6/12 (0.50, CI 0.25-0.75).
  - D4 is harder: 7/24. The per-lunge cause was not checked here. The 11-27 notes record frame-edge cuts in lane E.
- **False triggers.** The only rule near the target on D4, the selected one, gives 1.25 /5min on the held-out D6/D7
  walking. The deployed rule gives 3.5-7 /5min wherever the frame rate lets it fire.
- **Latency.** The target is not met. The median from lunge onset to detection is 250-400 ms on 12-10: the box only
  grows enough halfway through the lunge.
  - The plan's 150 ms is frame-to-command; the detection delay comes on top of that.
  - The D4 medians are negative (-82 ms) because the D4 key presses lag the motion. D4 delays are not usable.
- **Cross-set transfer.** It is weak. The 12-10 lunges swing a bag with both arms (box width x2-3), but the D4 lunges do
  not. The best area rule on one set is 2-3 times too strict or too loose on the other.
- **Not evaluated: ground-range rate.** D4 has no calibrated range, so a range-rate rule cannot be calibrated on D4 and
  tested on 12-10. The 12-10 foot-row range also jumps when a leg is raised (2.7 m glitch at 35.35 s).

## 4. Recommendation

1. **Keep the defaults** (`strike_area_growth = 0.40`, `strike_window_s = 0.1`). No held-out number supports a change.
2. **Fix the input (proposed, NOT applied).** The live detector should get the raw pose box, not the Kalman box. With
   that change, the deployed rule goes from 0/12 to 9/12 on 12-10, but its false triggers stay at 3.5-7 /5min, so it is
   not yet acceptable alone:

   ```diff
   --- a/tools/pursue_live.py   (PursuitLoop.update, the lunge detector input)
   -                    best_p = max(((iou(target_bbox, pb), (kx, kc)) for pb, kx, kc in pose_items), key=lambda m: m[0], default=None)
   -                    if best_p is not None and best_p[0] >= TRUNK_IOU:
   -                        kxy, kconf = best_p[1]
   +                    best_p = max(((iou(target_bbox, pb), (pb, kx, kc)) for pb, kx, kc in pose_items), key=lambda m: m[0], default=None)
   +                    if best_p is not None and best_p[0] >= TRUNK_IOU:
   +                        target_bbox, kxy, kconf = best_p[1]   # raw pose box: the ByteTrack Kalman box smooths width (aspect velocity noise 1e-5)
   ```

   This needs `--evade-pose`. Without pose, the matched raw YOLOv8n detection would have to be passed out of
   `make_perception`.
3. **Record negatives at the live frame rate.** Walking negatives must be recorded at >= 15 fps, or the 100 ms window
   is never armed. The 12-10 walk run cannot be used for the 0.1 s rule.
4. **What data would settle it.** To show recall >= 90 % with a 95 % Wilson lower bound above 0.90, at least 35 of 35
   lunges must be detected; 30/33 only gives a lower bound of 0.76. To show <= 1 false trigger / 5 min at 95 %,
   at least 18.5 min of walking with 0 triggers is needed, recorded at the live frame rate, with the robot pursuing.
   - Use one lunge protocol (the same prop and arm motion as the deployment threat) for both calibration and test.
   - Record onsets by frame review, not by key press.
   - With that data, a learned temporal cue (pose keypoint velocities over 0.3 s) is the next candidate. Bbox growth
     alone reached at most 0.75 even in sample.

Confidence: high that the Kalman box caused the 12-10 miss (same frames, 0 vs 25-39 fires). Medium for the held-out
recall and false-trigger numbers: n = 12 lunges and 2-30 min of negatives give wide intervals (shown). Low for
latency, because the onsets are +-0.1 s and D4's key-press clock is biased.
