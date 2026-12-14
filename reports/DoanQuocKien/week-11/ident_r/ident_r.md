# Agent R: person identification from the Sentry camera (2026-12-14)

Numbers and code only (no frame leaves the machine). Code: `tools/ident_r_synth.py`, `tools/ident_r_door.py`, `tools/ident_r_lock.py`, `tools/ident_r_fuse.py`, test `tests/test_ident_r_lock.py`. Data (JSON beside this file): `door_ain.json`, `door_lock_ain.json`, `door_cohort_ain.json`, `door_fusion.json`, `door_up_sensitivity.json`, `door_x10_*.json`, `lock_rules_e10.json`, `lock_protos_ain.json`, `lock_cues_*.json`. Seed 1214 everywhere. Embedding caches are in the session scratchpad (`ident_R/`).

## Data and protocol
- **Door to robot (rank-1)**: door walk-ins `data/d3b_1205` (ESP32, 91 / 212 / 186 crops for DQK / KR / HNHL) as gallery; robot HOLD frames of `data/rdet` (12-05, 2191 frames, same rule as `rdet_encoders.py`) as probes. Rank-1 = argmax over the 3 identities of the max cosine, frame level. CI = bootstrap over (person, mark) cells (21 cells; frames in a cell are correlated). Selection among recipes: leave-one-identity-out (choose on two people, report on the third).
- **Moving run** `data/pursuit/d3_1211_1` (90 s, one run, 2037 tracked boxes): labels per box come from eye-checked montages of every tracklet, not from any embedding (KR = ids 10, 14, 48, 59, 60, 64, 66, id 23 before 39.4 s, id 5 in 39.4-39.95 s; merged box counts as KR). Dev = t < 45 s, held-out = t >= 45 s (one wrong-person episode in each half, so n = 1 episode per half). Lock simulator reproduces the live log: 4 switches, 2.67 per minute, wrong 6.5 % (live 6.3 %), locked 0.955 (live 0.988).
- **Switch counting rule**: a switch = the label (target / distractor) of the locked box changes between two consecutive locked frames (unlocked gaps skipped); both transitions of a wrong-person episode count; rate = switches * 60 / seconds of the half.

## 1. Door gallery to robot probe (angle 1, 3, 4)
Cause found: the door crop is head and chest (aspect about 1:1) while the robot probe is a full body stretched to 256x128. Matching the probe to the same body part is the effect; robot-view photometrics are not.

| gallery (door) | probe (robot) | overall rank-1 [95 % CI] | DQK | KR | HNHL |
|---|---|---|---|---|---|
| plain | full box (deployed) | 0.791 [0.665-0.898] | 0.99 | 0.76 | 0.43 |
| plain | top 45 % of the box | **0.952** [0.887-0.993] | 1.00 | 0.89 | 0.97 |
| plain | top 35 % / 55 % / 65 % / 80 % | 0.885 / 0.884 / 0.878 / 0.814 (fraction sweep, sensitivity only) | | | |
| plain | torso band 20-65 % | 0.507 | 0.87 | 0.11 | 0.60 |
| + far (down-up 0.7, 0.5, JPEG) | full / top 45 % | 0.773 / 0.923 | | | |
| + keystone (camera looks up) | full / top 45 % | 0.631 / 0.965 | | | |
| + barrel (fisheye) | full / top 45 % | 0.763 / 0.957 | | | |
| + dark/gamma | full / top 45 % | 0.765 / 0.945 | | | |
| + vertical squash, + cuts, + random combo | full | 0.796, 0.754, 0.784 | | | |
| + far+key+fish+dark | full / top 45 % | 0.625 / 0.961 | | | |

- Paired difference top-45 % minus full: **+0.160 [0.068, 0.275]** (cluster bootstrap). Per mark, full vs top 45 %: 1.2 m 0.51 vs 0.95; 1.8-3.6 m 0.86-0.94 vs 0.99-1.00; 4.2 m 0.74 vs 0.78; 4.8 m 0.81 vs 0.95. Confusions that remain: KR probes called HNHL 89 of 899 frames; HNHL probes called KR 8 of 401.
- Leave-one-identity-out held-out rank-1 (recipe and probe chosen on the other two): DQK 1.00 (plain/full 0.99), KR 0.895 (0.76), HNHL 0.943 (0.43). The fraction sweep shows 0.45 is the peak of a curve; expect 0.83-0.95 in practice.
- Robot-view synthetic gallery: no reliable gain. With the full probe it hurts (keystone 0.63, 4-op 0.63); with the part probe +0.003 to +0.013, inside the CI. Not recommended.
- Encoders (same galleries; top-45 % probe helps only the AIN weights): osnet_ain_x1_0 full 0.791, top 45 % 0.952; osnet_x1_0 MSMT17 0.804 / 0.784; osnet_x1_0 multi-source 0.886 / 0.901. The encoders are complementary per person (HNHL 0.43 for AIN-full but 0.99 for MSMT17-full; KR the reverse). Score fusion with equal weights, nothing tuned: AIN+MSMT17+MS full 0.912 [0.808-0.983], top 45 % 0.929 [0.861-0.981]; AIN alone with top 45 % 0.952 is not distinguishable from the 3-encoder fusion.

### Handoff in the live lock (door reference to TargetLock, HNHL+KR crossing `d3b_1205`, 597 frames, both in black jackets)
Harness of `week-09/door_lock_replay.py`; my re-run reproduces its numbers (HNHL 0.069 locked at 0.45 with 36.6 % wrong). A single door reference and an absolute threshold do not work for either probe:
- full probe: HNHL target locked 0.04 (0.55), KR target 0.37 (0.55); top-45 % probe: locked rises (HNHL 0.55, KR 0.66 at 0.55) but wrong-person 0.57 for the HNHL target (14 switches per minute).
- Box-level target vs distractor, HNHL as target: AUC 0.48 (mean prototype), 0.57 (max over the gallery); KR as target 0.86. An absolute score cannot say which of two black jackets is HNHL.
- **Relative score** (door-gallery score of the target minus the best door-gallery score of the OTHER enrolled people, per probe): pairwise accuracy (target box above the other box, per frame) 0.936 (HNHL target) / 0.973 (KR); with a per-track EMA (alpha 0.2) 0.985 / 1.000. Cohort of public strangers (Market-1501, 300 ids) does not help (0.42-0.51 for HNHL). The gain needs the distractor to be enrolled: everyone who walks through the door should be enrolled, and the cohort is "all people seen at the door this session". Limit: a distractor who never passed the door is not in the cohort; same day, same outfit, oracle labels appearance-based, 3 identities.

## 2. Decision rules on the moving run (angle 2)
Simulator over the logged tracks (hold the id while visible; a change needs a candidate near the last position; deployed geometric rule = only person in view). 96 appearance variants: threshold 0.50-0.65, margin 0-0.10, tracklet-pooled score (10 boxes), merged-box guard (candidate covers the previous target box and another box), online negative reference (boxes that never touch the held box).

| rule | dev switches/min (locked) | held-out switches/min (locked) | all 90 s |
|---|---|---|---|
| live (logged) | 2.67 (0.984) | 2.67 (0.991, wrong 0.117) | 4 switches, 2.67/min |
| deployed geometry, simulated | 2.67 (0.984) | 2.67 (0.925) | 2.67/min |
| deployed gate cos >= 0.65, margin 0.05 | 2.67 (0.960) | **0 (0.960)** | 2 switches, 1.33/min (matches the 12-10 replay) |
| gate 0.60, margin 0.05 | 2.67 (0.971) | 0 (0.964) | 1.33/min |
| gate 0.50 (all 12 non-negative variants), 0.55 (6 of 12) | 2.67 | 2.67 (wrong 0.02-0.05) | 2.67/min |

- Every variant that locks at all has the same 2 dev switches: the 39.4 s id transfer is not fixable by appearance (leg crops; lag-1 cosine of the transfer pair 0.74 against a 1st percentile of 0.73 for normal frames). The jump gate of 12-12 is the tool for that one.
- The held-out switch (66.7 s merged box) is removed by any threshold >= 0.60 (30 of the 96 variants reach 0 held-out switches with locked >= 0.9; the thresholds 0.60 and 0.65 all do, 0.50 never). Pooling, margin 0.10, the merged-box guard alone and the online negative reference add nothing: the guard alone does not remove the switch (KR is alone in view 66.7-68.1 s and passes the geometry); the online-negative variants never re-lock (locked 0.0 in the held-out half): not usable.
- Selection on dev cannot choose (all ties at 2 switches, loosest wins and then fails held-out with 2); selection on held-out chooses 0.60. With n = 1 episode per half this is an existence result, not a tuned rate.

## 3. Cues (angle 3), enrolment = first 60 boxes of the first locked person, AUC target vs distractor boxes
| cue | dev AUC (n 810/34) | held-out AUC [CI] (n 874/259) |
|---|---|---|
| full crop (deployed) | 0.998 | 0.959 [0.948-0.970] |
| torso band from pose (shoulder to hip) | no distractor box | 0.905 [0.874-0.935] |
| legs band (hip to box bottom) | 0.990 (2 distractor boxes) | 0.887 [0.866-0.908] |
| full + torso + legs mean | 0.997 | 0.944 [0.931-0.957] |
| multi-prototype (plain + legs close-up prototype), max cosine | 0.998 | 0.978 |
Other encoders, held-out full AUC: AIN 0.959, MSMT17 0.943, multi-source 0.930; torso band 0.905 / 0.986 [0.980-0.992] / 0.971 (a lead only: dev has no torso distractor box, so it was not chosen on dev). Multi-prototype raises the target and the distractor together (distractor max 0.63 to 0.65); at the deployed gate the lock outcome is identical (0 held-out switches, locked 0.964), and at 0.60 KR gets in (2 switches). Part and pose-normalised crops do not help with the AIN weights. Colour: the robot images are dark (median V about 60, pink cast); HSV blue fraction of the polo is 0.01-0.1, unusable as a labeller or cue. Clothes change and gait (range speed) were not tested: no second-outfit moving data; D6 two-outfit data was not used for lack of budget.

## What cannot be concluded
Three identities, one day, one moving run with two wrong-person episodes, oracle labels by eye (moving run) and appearance (crossing); no closed loop; the up-45 % fraction is the peak of a sensitivity curve; the relative score needs the distractor enrolled.
