# Strike detection with external NTU RGB+D 120 skeletons (issue #167), 2026-12-14

Question: does adding external punch / kick / push skeletons to the training side lift the held-out result of `strike_research_1214.md` (best selected rule 23/36 = 0.64 recall at 1.38 false triggers per 5 min)?

Method (`tools/strike_ntu_1214.py`, seed 1214, about 1 min on CPU): same three outer folds that hold out whole recordings. A logistic regression on camera-free features only (no box height or bottom edge, which are scene variables) is fitted on the training recordings, with or without NTU clips: 187 137 frames, 19 429 positives (A50 punch, A51 kick, A52 push, A106 hit with object, frames 20-55 % of the clip, onset is not labelled in NTU) and 126 574 negatives (walking towards, walking apart, 1200 other clips). Threshold chosen on inner leave-one-recording-out scores of the training part (<= 1 false trigger / 5 min). NTU never enters a held-out fold. Pickles were read with a restricted unpickler (`tools/_safe_pkl.py`: numpy and OrderedDict only).

| Variant (pooled out-of-fold, 36 lunges, 7401 s negatives) | recall | false triggers / 5 min |
|---|---|---|
| own data only | 9/36 = 0.25 | 0.57 |
| own + NTU, weight 0.3 | 13/36 = 0.36 | 1.26 |
| own + NTU, weight 1.0 | 4/36 = 0.11 | 0.69 |
| 12-12 gate AND model, own only | 0/36 | 0.04 |
| 12-12 gate AND model, own + NTU 0.3 | 11/36 = 0.31 | 0.24 |
| (reference) selected gate from 12-14 | 23/36 = 0.64 | 1.38 |

Verdict: NOT MET, and the survey's continue-criterion (>= 28/36 at <= 1.4 false triggers) is missed by a wide margin. NTU adds a little recall at weight 0.3 and costs false triggers, and more weight is worse. The model is camera-free, so it cannot see the closing range that the gate uses, and the gate values were set on these recordings, so the gate-and-model rows are an optimistic ceiling, not a result. Domain gap as expected: NTU punches are thrown at a partner, our lunge is a step towards a low camera.

What would still change the answer (not done, needs a person or a browser): HARPER (robot-view punches, OneDrive share needs a browser), more of our own lunges with one protocol and frame-reviewed onsets, at least 18.5 min of walking at the live frame rate. Evidence: `strike_ntu_1214.json`.

# Door person detector false positives (issue #169), 2026-12-14

yolov8s and yolov8n on 1912 Tower frames of the class door without trials (`data/handshake/class_door*/ref` and `sweep`, no walk-ins; the sweep includes a few frames with a close dark object, e.g. `class_door_1120/sweep/s0092`, which counts as a hit):

| detector | frames with a person box at conf >= 0.10 / 0.25 / 0.50 | max conf |
|---|---|---|
| yolov8s | 64 / 20 (1.0 %) / 9 | 0.81 |
| yolov8n | 103 / 7 (0.4 %) / 2 | 0.55 |

At 0.25, yolov8s fires on 1.0 % of person-free frames against a hit rate of 0.79-0.94 on walk-ins (yolov8n 0.27-0.82); the door monitor does not act on a single frame, so the choice stays yolov8s at 0.25. Raising to 0.50 gives 0.5 % false frames and 0.79-0.85 hits. Still open: speed on the target and live run. Evidence: `door_person_false_positives_1214.json`.

# Addendum: two more ideas tried the same day (strike, #167)

1. **Arm only when the target is near** (`tools/strike_near_1214.py`, `strike_near_1214.json`, same 3-fold held-out protocol, arming height chosen on the training folds): gate 23/36 at 1.18 false triggers per 5 min (12-14 baseline 23/36 at 1.38), area growth 22/36 at 1.09 (baseline 19/36 at 1.14), height growth 24/36 at 1.58 (baseline 5/36 at 1.09). Small gain, no change in the verdict: NOT MET.
2. **Optical-flow looming inside the person box** (`tools/strike_flow_1214.py`, `strike_flow_1214.json`, D4 only, Farneback on a 64x96 box crop, 0.15 s lag). Per-frame AUC for onset windows against negatives: 90th-percentile flow magnitude of the upper half 0.91 (cal) / 0.89 (test), box-height growth 0.89 / 0.80, flow expansion 0.71 / 0.71. As a rule (select on one D4 half, score on the other, 24 lunges): flow-based 15/24 (cal to test 10/12 at 7.1 false triggers per 5 min, test to cal 5/12 at 0.22) against the gate 10/24 (1.89 and 0.0) and area growth 9/24. Inconclusive: both selected flow rules sit at the grid edge (flow threshold 0.2, the lowest value) with a height-growth condition doing the work, one split broke the 1-per-5-min limit, only two negative recordings per half. The arm-motion cue is worth a closer test with more recordings, but this data does not show it meets the row.
