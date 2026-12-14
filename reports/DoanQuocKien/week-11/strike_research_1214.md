# Strike detection research, 2026-12-14 (issue #167, offline, no robot)

Target (Implementation Plan, "Strike detection"): recall >= 90 % of lunges, <= 1 false trigger per 5 min of walking, latency <= 150 ms.

**Verdict: NOT MET. No rule family, including a logistic regression on windowed pose features, reaches the target on held-out data.**
The best held-out result is the closing-range gate (height growth AND bottom-edge drop): 23/36 lunges (0.64, Wilson 0.48-0.77) at 1.38
false triggers / 5 min (Garwood 0.95-1.93). The LR did not beat hand rules. Nothing was tuned on a held-out unit.

## Data (existing only) and protocol

- 36 lunges: D4 cal 12 and D4 test 12 (key-press onsets, hit window -0.8..+0.6 s because the key lags the motion) and the 12-10 run 12 (frame-reviewed onsets, window -0.15..+0.6 s).
- 7401 s of negatives (123 min): D4 negatives and gaps 1993 s, 12-10 in-run gaps 86 s, D6/D7 1913 s, d3b_1205 3319 s, d3_1211 with the moving robot 90 s (pose inferred again offline with yolov8n-pose, scratch file). All pose boxes, 20 fps. The 8.6 fps 12-10 walk run is not used.
- Units = one recording each. Three outer folds hold out whole recordings: A = D4 cal lunges + cal-neg + D7 + D6s1; B = D4 test lunges + test-neg + d3b; C = 12-10 lunges + gaps + d3_moving + D6s1b + D6s2. In each fold every family is fitted ONLY on the other units, then scored on the held-out ones; the pooled out-of-fold (OOF) count covers all 36 lunges and all 7401 s once. Fold C is cross-protocol (trained on D4 lunges only).
- Selection rule everywhere: max recall with <= 1.0 false trigger / 5 min on the training units, then fewer false triggers, then lower delay. The LR threshold is chosen on inner leave-one-unit-out logits of the training units. Seed 1214 (negative subsampling 25 %), L2 weight 0.01 (the `l2` variant: 1.0, reported, not picked by test). Scoring uses the harness semantics from `strike_rule_1211` (EVADE entries, 1.4 s refractory); intervals Wilson / Garwood 95 %.
- Reproduction check: the fixed baselines reproduce the 12-12 study exactly (deployed 16/36, 76 false triggers; gate 28/36, 39 false triggers).

## Results (pooled out-of-fold)

| family (what is selected on training units) | recall | false triggers /5 min | 12-10 lunges (fold C) |
|---|---|---|---|
| area growth (grid) | 19/36 = 0.53 [0.37, 0.68] | 1.14 [0.75, 1.64] | 9/12 |
| raw-box height growth | 5/36 = 0.14 [0.06, 0.29] | 1.09 [0.72, 1.59] | 3/12 |
| box width growth | 13/36 = 0.36 [0.23, 0.52] | 1.01 [0.66, 1.50] | 7/12 |
| shoulder-width growth (keypoints) | 1/36 = 0.03 | 1.50 [1.06, 2.07] | 1/12 |
| torso-length growth (keypoints) | 1/36 = 0.03 | 0.89 [0.56, 1.35] | 0/12 |
| wrist speed / box height (keypoints) | 13/36 = 0.36 [0.23, 0.52] | 0.93 [0.59, 1.40] | 2/12 |
| wrist speed AND shoulder growth | 5/36 = 0.14 | 0.93 | 3/12 |
| **gate: height growth AND bottom-edge drop** | **23/36 = 0.64 [0.48, 0.77]** | **1.38 [0.95, 1.93]** | **11/12** |
| LR, box features only (17) | 11/36 = 0.31 [0.18, 0.47] | 0.73 [0.43, 1.15] | 6/12 |
| LR, all 31 features (incl. keypoints) | 11/36 = 0.31 [0.18, 0.47] | 0.57 [0.31, 0.95] | 8/12 |
| LR, all features, L2 weight 1.0 | 8/36 = 0.22 [0.12, 0.38] | 0.61 [0.34, 1.00] | 7/12 |
| fixed, deployed (area > 0.40 in 0.1 s), no selection | 16/36 = 0.44 [0.30, 0.60] | 3.08 [2.43, 3.86] | 9/12 |
| fixed, 12-12 gate (0.12 / 0.02), no selection | 28/36 = 0.78 [0.62, 0.88] | 1.58 [1.12, 2.16] | 12/12 |

The fixed 12-12 gate is the best number with respect to the target, but its values were chosen on part of these same lunges and negatives (12-12 study), so it is not held-out; the
selected-gate row above is the honest estimate of the same idea (0.64 recall). Per-fold results are in `strike_research_1214.json`.

Oracle ceiling (threshold or rule picked ON the held-out fold, optimistic, NOT a result): matched lunges at <= 1 false trigger / 5 min per fold, summed over the 3 folds:
gate 26/36, area 22/36, LR all-features 21/36, LR box 19/36, height 17/36, wrist 13/36. Even with this advantage nothing gets near 33/36.

## Findings

1. **Keypoint cues add little.** Shoulder width and torso length from yolov8-pose are noisy when the arms move and drop to 1/36 at the allowed false-trigger rate. Wrist speed alone detects 13/36 (0.36), mostly D4 lunges that swing the arms; it fails on the 12-10 step lunges (2/12).
2. **Raw box height alone is weak** (5/36). Height growth is only informative together with the bottom-edge drop (closing range), which is why the gate wins.
3. **Box source.** On the 12-10 run, fixed gate rule: tracker (Kalman) box 12/12 and 0 false triggers in 86 s; raw detector box 12/12 and 0; pose box 12/12 and 0. The deployed area rule: tracker 0/12, raw detector 7/12 (20.9 false triggers / 5 min in 86 s), pose 9/12 (7.0). So the gate cue survives the tracker box; the area cue does not (confirms the 12-11 finding), and the gate needs no input-box change.
4. **A logistic regression does not help.** It trades recall for fewer false triggers (0.57 / 5 min, 11/36) but the same operating points are dominated by the gate. Cause is the protocol difference: LR trained on D4 lunges (arm-swing, key-press labels, onset known only to about 0.45 s) and tested on 12-10 step lunges (fold C: 8/12) or the reverse (fold B: 0/12 for both LRs, where the training negatives pushed the threshold above any D4 test lunge). The top coefficients are scene variables (box height, bottom edge), which suggests it learns range and position, not motion.
5. **Latency is not met.** Median from the lead foot leaving the floor to the trigger on the 12-10 lunges is 200-300 ms for the gate and LR rules (plan: 150 ms for frame-to-command alone). D4 delays are unusable (key clock).
6. **Why the target is out of reach with this data.** D6/D7-type false triggers (people walking toward the camera, box jumps when a person enters) look like a lunge in the box and in pose features; a second source of error is label noise: D4 onsets are key presses, only 12 of 36 lunges are frame-reviewed, and the two lunge protocols differ. With 36 lunges the Wilson lower bound for 33/36 is 0.78, so even a perfect score could not prove 90 %.

## Not tried (and why)

Ground-range rate (no calibrated range for D4; foot-row glitches on raised legs), optical flow or CNN on frames (the study is meant to be offline on saved pose records; frames also hold faces), sequence models (36 lunges would overfit). Brief web search for lunge/approach detection from monocular video gave no usable method; the closest literature is pose-angle fall detection with the same windowed-feature + small classifier shape used here.

## What would change the answer

More lunges with one protocol and frame-reviewed onsets (>= 35 of 35 for a 0.90 lower bound), and >= 18.5 min of walking at the live frame rate with the robot pursuing, as in the 12-11 and 12-12 reports. Until then the strike detector stays NOT MET; the 12-12 gate (`closing_drop_fraction`) remains the best candidate and is still default OFF.

## Commands

```
python -m tools.strike_rule_1211 infer --run <data>/pursuit/d3_1211_1 --det-weights <data>/models/yolov8n.pt --pose-weights <data>/models/yolov8n-pose.pt --out <scratch>/d3_1211_1.jsonl
python -m tools.strike_research_1214 --data <data> --d3-off <scratch>/d3_1211_1.jsonl --out reports/DoanQuocKien/week-11/strike_research_1214.json   # ~4 min, CPU
pytest tests/test_strike_research_1214.py
```

`tools/strike_rule_1211.py` and `strike_1211_lunge_onsets.csv` are copied here unchanged from the working checkout (they were not yet tracked on this branch).
