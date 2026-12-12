# Strike detector: closing-range gate study, 2026-12-12 (offline, no robot)

Plan row (Implementation Plan, "Strike"): >= 90 % of lunges detected, <= 1 false trigger per 5 min, latency <= 150 ms.
**Verdict: NOT MET (PARTIAL progress).** The gated rule detects 12/12 of the 12-10 lunges and removes the moving-robot false
triggers, but pooled walking still gives 1.58 false triggers per 5 min (CI 1.12-2.16), and the lunge count is too small to claim 90 %.
Default stays OFF; nothing is enabled live.

## What was done

- New cue (`LungeSettings.closing_drop_fraction`, default 0 = OFF, keys in `config.toml [strike]`): fire when the box **height grew
  > 0.12 within 0.3 s AND the box bottom edge dropped > 0.02 x box height within 0.5 s**. It replaces the area cue when on. On a flat
  floor the bottom edge moves down the image when the person gets closer; gait jitter and arm swing at constant range hardly move
  it. It is calibration-free (no camera pose; ground range from the foot row was not used because the 12-10 foot row glitches when a
  leg is raised). No change to `tools/pursue_live.py` was needed: it builds `LungeDetector()` from the config.
- `tools/strike_improve_1212.py`: sweep (7104 rules, cached features, harness-equivalent scorer from `strike_rule_1211`), three
  tuning directions, named-rule table, and a check that the real `LungeDetector` gives the same counts as the study scorer (6/6 equal).
  `tools/strike_rule_1211.py` got optional `--out` / `off_path` so inference can write outside the data folder.
- New offline pose + detector inference on `data/pursuit/d3_1211_1` (1789 frames, scratch file, not committed).
- Tests: `tests/test_pose.py` (gate fires on a step, not on arm spread or head bob; OFF by default), `tests/test_strike_improve_1212.py`.
  `pytest -q tests -k "lunge or strike or pursue or pose"`: 164 passed.

## Protocol

Rules chosen on one side, scored on the other. Pose boxes everywhere (as `--evade-pose` feeds the detector).
D4 onsets are key presses that lag the motion by about 0.45 s (height-growth peak vs key press, measured here), so D4 uses a
hit window of -0.8..+0.6 s (the harness value is -0.15..+0.6; at -0.15 the deployed rule scores 4/24 on D4). 12-10 onsets are frame-reviewed
(lead foot leaves the floor): window -0.15..+0.6. False triggers use the harness semantics (accepted EVADE entries, 1.4 s refractory),
rates with Garwood 95 % CI, recall with Wilson 95 % CI.

Selected rules (all `persist` in frames):

- **A deployed**: area > 0.40 in 0.10 s.
- **B pooled gate** (the config study value): height > 0.12 in 0.3 s and bottom drop > 0.02 in 0.5 s. Chosen on D4 + 12-10 lunges and
  D4 / 12-10-gap / d3_1211 negatives (max recall at <= 1 false trigger / 5 min).
- **C D4-tuned gate**: height > 0.08 in 0.3 s x2 frames and drop > 0.02 in 0.5 s. Chosen on D4 only, so the 12-10 lunges, D6/D7, d3b and d3_1211 are held out.
- **D best ungated (pooled)**: area > 0.90 in 0.20 s.

## Results

| set (type, length) | A deployed | B pooled gate | C D4-tuned gate | D ungated |
|---|---|---|---|---|
| D4 cal lunges (12) | 3/12 | 6/12 | 9/12 (tuned) | 2/12 |
| D4 test lunges (12) | 4/12 | 10/12 | 8/12 (tuned) | 1/12 |
| **12-10 lunges (12), held out for C** | 9/12 = 0.75 [0.47, 0.91] | **12/12 = 1.00 [0.76, 1.00]** | **12/12 = 1.00 [0.76, 1.00]** | 7/12 = 0.58 [0.32, 0.81] |
| D4 negatives, 1993 s, static | 23 = 3.46 /5min | 7 = 1.05 | 6 = 0.90 (tuned) | 1 = 0.15 |
| 12-10 gaps, 86 s | 2 = 6.98 | 0 | 0 | 0 |
| D6/D7 walking, 1913 s, static | 29 = 4.55 [3.05, 6.53] | 23 = 3.61 [2.29, 5.41] | 28 = 4.39 | 8 = 1.25 [0.54, 2.47] |
| d3b_1205 walking, 3319 s, static | 6 = 0.54 | 9 = 0.81 [0.37, 1.54] | 10 = 0.90 | 4 = 0.36 |
| **d3_1211 moving robot, 90 s** | **16 = 53.3** [30.5, 86.6] | 0 = 0.0 [0, 12.3] (in tuning set) | 2 = 6.67 [0.8, 24.1] (held out) | 3 = 10.0 |
| pooled negatives, 7401 s (123 min) | 76 = 3.08 [2.43, 3.86] | **39 = 1.58 [1.12, 2.16]** | 46 = 1.86 | 16 = 0.65 [0.37, 1.05] |
| 12-10 lunge latency, onset to hit, median / p95 | 252 / 512 ms | 227 / 402 ms | 227 / 430 ms | 402 / 509 ms |

Notes on the table:

- Lunge recall pooled over all 36 lunges (D4 with lag window + 12-10): A 16/36 = 0.44, B 28/36 = 0.78 [0.62, 0.88], D 10/36 = 0.28.
- Reverse direction (tuned on 12-10 + d3_1211, scored on D4): the 12-10 optimum (height > 0.12 in 0.3 s, drop > 0.02 in 0.3 s) detects
  15/24 D4 lunges (0.42 on cal, 0.83 on test) at 1.05 false triggers / 5 min on D4, 3.29 on D6/D7 and 0.81 on d3b.
- d3_1211 offline with the pose model: A fires 16 times, the live replay reported 3 accepted strikes. Both used the same frames but
  not the same boxes (offline pose box vs live detector, plus EVADE gating). The 16 vs 3 gap is **not reconciled**; the relative drop (A to B) is the evidence, not the absolute count.
- Latency: the plan's 150 ms is not met (median 227 ms after the lead foot leaves the floor). The cue needs the height and the bottom edge to move; D4 delays are unusable (key-press clock).
- The fast scorer and the real `LungeDetector` agree on matched lunges and false triggers (L1210, d3_1211, D6/D7, rules A and B).

## Why this rule, and what it does not do

- Ungated growth cues (area, height, width) cannot separate gait from a lunge at any threshold: the best ungated rule on D4 is 7/24
  and the same threshold is 2-3 times off on 12-10 (previous study). The bottom-edge drop is the one cue that is independent of arm and
  leg swing, and it removes 16 of 16 gait-jitter triggers on the moving-robot run (the 0.66 m crossing included, by the cap-free rule; in-sample).
- D6/D7 stays at 3.6 /5min. Those false triggers are people walking toward the camera or boxes that jump when a person enters or
  is uncovered (drop.5 up to 0.4, far above any lunge drop of 0.02-0.11). A cap `drop < 0.15` and a second quick-area cue were tried in
  the sweep and gave no gain on the tuning sets. A lunge toward the robot and a walker approaching quickly are the same signal in the box; the cue needs speed/acceleration or a real range
  with calibrated camera pose, which D4/D6/D7 do not have.
- The robot's own motion adds a closing term (0.45 m/s at 1.2 m is a drop of about 0.1 per 0.5 s); d3_1211 shows no such false trigger for B (0 in 90 s) but 90 s is too short to claim it.

## What is still missing to claim the plan row

1. Lunges: >= 35 of 35 detected for a Wilson lower bound >= 0.90. Today: 36 lunges, but D4's onsets are key presses and its protocol differs
   from the deployment threat; only 12 are frame-reviewed (12/12, lower bound 0.76).
2. Walking with false-trigger count: >= 18.5 min with 0 triggers for <= 1 /5min at 95 %. We have 123 min, but at 1.58 /5min, and only 90 s
   with a moving robot and a real pursuit at live frame rate (20 fps). Need >= 20 min of pursuit with people walking toward and across the robot.
3. Re-tune the gate after those recordings; the current values were chosen on 7-36 lunges and 90 s of moving-robot data.
4. The live replay (`tools.pursue_live --replay` on d3_1211_1) with `closing_drop_fraction = 0.02` was NOT run; UNVERIFIED end to end.

## Commands

```
python -m tools.strike_rule_1211 infer --run <data>/pursuit/d3_1211_1 --det-weights <data>/models/yolov8n.pt --pose-weights <data>/models/yolov8n-pose.pt --out <scratch>/d3_1211_1.jsonl
python -m tools.strike_improve_1212 --data <data> --d3-off <scratch>/d3_1211_1.jsonl --out reports/DoanQuocKien/week-10/strike_improve_1212.json
```
