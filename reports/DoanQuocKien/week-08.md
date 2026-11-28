# Week 08 - DoanQuocKien (2026-11-23 to 2026-11-29), DRAFT of 2026-11-28

## Done
- Strike evasion override `sentry/nav/evasion.py`, `tools/pursue_live.py --evade` (key `e` injects a STRIKE), 12 tests - PR #138 (open, not reviewed). Decision C12 recorded: the 0.3 is the robot's `--max-speed` command scale, not m/s; the model values (about -0.215 m/s, 72 deg) are still NOT measured. Wheels-off trials 2026-11-23 (week-08/evasion_wheels_off_1123): commanded pulse 0.37-0.41 s (robot log), screen flash 404-421 ms; at the 0.3 cap the strike drives ONE wheel (-0.30, the other -0.033 falls under min_pwm 0.12), a reverse pivot and not a straight reverse; wheel start delay and angle NOT measured (video measure unreliable). Both wheels turn forward and in reverse at 0.30 (eyes plus robot log).
- Live window `tools/sentry_ui.py` (camera, marker overlay, tower registration wizard with the reason for every rejection; `tests/test_sentry_ui.py`); `tower_register.save_pose()` split out so both tools share it. Not committed.
- Boot power/health logger `jetson/boot_log.py` + `sentry-bootlog.service` (installed on the robot, 12 h window, `/home/jetbot/sentry/bootlog.log`). Diagnostic only; remove when the boot crashes are explained.
- Edge notes: the robot idles in 5 W mode (2 cores, 918 MHz); MAXN gives 4 cores. Recorded in `docs/Edge Deployment.md`. Not committed.
- Re-ID, lunge and face work of 2026-11-28 (evidence under `week-08/reid_emulation`, `lunge_pixels`, `face_packs`, `harmony4d`, `evasion_floor_1128`): see "Results 2026-11-28" below. New robot-view data: `D6_reid_1128_*` (2 identities, 2 clothing sessions) and `D7_neg_1128` (4.6 min walking negatives, 2 people); stay in gitignored `data/`.
- `tools/pursue_live.py --evade-only`: pursuit and hold commands are replaced by zero so only strikes move the robot. Compiles, not tested on the robot.

## Tests run
| Tier | Command | Result | Evidence |
| :-- | :-- | :-- | :-- |
| hil | `tools.tower_register` (via `sentry_ui`), 4 faces at 39-49 cm | camera pitch **+0.48 deg** (faces +0.17 to +0.83, spread 0.25 deg); a first fit at 13-20 cm gave +1.31 deg and is superseded. 20/11 fits were -11.67 and -11.29 deg: the mount is loose and now points about 12 deg higher | week-08/camera_pose_tower_1123_2.json (and _1) |
| hil | `tools.motion_check`, boards at 1.8 m ahead and 1.2 m ahead / 0.6 m left and right, 12.1-12.3 V, classroom floor, 2 repeats (class_1123c) | first repeat unmeasurable (the tool's own spread limits), second: spin left 1.09, spin right 0.88, forward 1.25 (drift +0.228 rad/m); a fit was written with ONE measurable segment per kind: NOT valid, do not use `calib/motion_session_1123_1.json` | week-08/motion_check_1123/class_1123c |
| hil | same, 3 repeats (class_1123d) | all 9 segments measurable; spin ratios 0.86-1.10, forward ratios 1.65 / 0.94 / 1.50, drift +0.495 / -0.078 / -0.406 rad/m: **fit refused** (scatter limit 0.15) | week-08/motion_check_1123/class_1123d |
| hil | C12 evasion on the floor, 4 strikes, new robot, `--max-speed` 0.3, lens capped (week-08/evasion_floor_1128) | pivot about the right wheel: front centre moves 12.6 cm (sd 1.5), heading +79 deg (sd 7.9), left wheel 17.3 cm back, right wheel 1.6 cm; model predicted 8.6 cm and 72 deg; `min_pwm` 0.12 (old robot) zeroes the right wheel | week-08/evasion_floor_1128/measurements.csv |
| replay | `eval_real.py`: OSNet encoders on real robot-view crops, 1 063 crops (s1 DQK+KR, s2 DQK+KR with changed clothes; trousers and shoes unchanged) | table below | week-08/reid_emulation/results/real_robot_view.json |
| replay | `d7_area_rule.py`: area rule (dA/A > 0.40 in 100 ms) on D7 walking negatives, 275 s, 2 people | 7 triggers = 7.6 per 5 min (target <= 1) | week-08/lunge_pixels/d7_area_rule.json |

An earlier run (class_1123, boards at 2.4 m, 18 px wide) measured nothing usable and is not kept as evidence.

## Results 2026-11-28
Re-ID on real robot-view crops (YOLOv8n-pose person box, one person in view, every 4th frame; only 2 identities, so rank-1 over 2 ids has a 50 % chance level; threshold = 99th percentile of impostor scores on s1, FAR 1 % there):

| Encoder | rank-1 same clothes (s1) | rank-1 s1 gallery to s2 query | AUC s1 gallery to s2 query | TAR / FAR at the s1 threshold, after the clothes change |
|---|---|---|---|---|
| osnet_ain_x1_0 (default) | 1.00 | 0.73 | 0.74 | 0.14 / 0.003 |
| osnet_x0_25 (Market) | 1.00 | 0.96 | 0.82 | 0.80 / 0.35 |
| pursuit model (ft2) | 1.00 | 0.94 | 0.74 | 0.14 / 0.018 |
| clothes-independent | 1.00 | 0.88 | 0.68 | 0.20 / 0.046 |
| **PRCC fine-tune** (`finetune4.py`: PRCC real outfit changes + Market + MSMT17, robot-view emulation) | 1.00 | **0.98** | **0.91** | **0.44 / 0.02** |

Reading: the PRCC fine-tune is the best across the clothes change (AUC 0.91 against 0.74-0.82, TAR 0.44 against 0.14 at the same FAR 0.02), still short of the same-clothes TAR 0.97 and not checked on Market/MSMT17 for regressions. With the same clothes every encoder separates the two people (rank-1 about 1.0, TAR about 0.97 at FAR 1 %). After the clothes change the threshold set on s1 no longer fits (TAR 0.14-0.20 for three of four encoders). The clothes-independent model did not beat the Market encoder on real data, as it did not transfer to MSMT17 either. Caveats: 2 identities, partial clothes change (trousers and shoes unchanged), 1 recording per condition, no outsiders; the 85 % rank-1 target over at least 5 people is not testable with this data.

Track-level scoring (mean of K consecutive crops of one pass, `eval_track_pool.py`, threshold = 99th percentile of impostor scores on s1, s2 against the s1 gallery, n = 51 tracks at K = 8, 2 identities): PRCC fine-tune TAR 0.65 / FAR 0.03 (K=1), 0.89 / 0.06 (K=4), 0.92 / 0.08 (K=8); AUC 0.95, 0.98, 0.98. The Market encoder stays at FAR 0.54-0.69 whatever K. Pooling over a track is the cheapest gain found so far; the FAR rises a little with K because the threshold was set at K = 1.

Lock margin (`lock_replay.py`, env `MARGIN=0.15 CONFIRM=3` against the config 0.05 / 2; the course page suggests 0.15 over the second-best for 3 frames): with the default encoder there are 0 id switches at both margins, so the wider margin buys nothing and costs lock time (crossings, with `hold_similarity`: 0.98-0.99 -> 0.94-0.96; per-frame 0.84-0.87 -> 0.65-0.75). With the PRCC encoder the crossings show 2 and 5 id switches at 0.05 and the same 5 at 0.15, again with less lock time (0.90 -> 0.88, per-frame 0.71 -> 0.26). The config keeps 0.05; 2 identities, easy crossings.

D3 stand-in from the D4 recording of 2026-11-27 (`d3_from_d4.py`; new robot camera, HNHL and DQK, the identities read from the frames): lock on HNHL (reference = 1370 single-person embeddings of D4 segment 1), config thresholds. Two-person crossing, 3.02 min, 1809 frames at 10 Hz with two or more tracks in every frame: locked 0.998 (per frame) / 0.999 (`hold_similarity`), 0 identity switches (0 per minute), 1 / 0 lost episodes. Walk toward the robot, 2.09 min: locked 0.999, 0 switches. With the 28 Nov crossings that is 4.5 minutes of two-person scenes with 0 switches against the limit of 1 per minute. The outfits differ strongly in this crossing, so it is an easy case; closed-loop following and >= 5 identities remain open.

Same-day rank-1 over 3 identities (`rank1_three_ids.py`, default encoder, single-person frames; KR from D6 s1b, DQK from D6 s2, HNHL from D4 of 2026-11-27, gallery then query within one session): 1.000 per frame (2454 queries; KR 0.998, DQK and HNHL 1.0) and 1.000 with track pooling K = 4, 8, 16, chance 0.33. This is a weak test: the three identities come from three sessions with three different outfits, so the session and the clothes can carry the match; it says the same-outfit case works, not that 5 strangers in similar clothes are separated.

Stress test beyond the design (the entrant's outfit is enrolled at the door, so the pursuit expects the same outfit; a clothes change is not assumed): lock enrolled in outfit 1 and replayed in outfit 2 (`cross_outfit_lock.py`; reference = s1 gallery as recorded at the door, config thresholds 0.70 / 0.05, truth = the track nearest to the same-outfit reference; the earlier lock replays took the reference from the same outfit as the crossing, which is the intended case): default encoder (the one in the pursuit): the lock does not acquire the target in outfit 2 in any segment (locked 0.00 of the frames for KR and for DQK's walk; DQK's crossing 0.01 per frame, 0.87 with `hold_similarity` after one acquisition). PRCC fine-tuned encoder: DQK walk 0.957 / 0.998 (per frame / hold), DQK crossing 0.973 / 0.997, KR walk 0.977 / 0.998, KR crossing 0.297 / 0.550. No frame was locked on the wrong person and there were 0 identity switches in either encoder; the failure is a missed lock, not a wrong lock. Two identities, one crossing each, thresholds not recalibrated for the PRCC encoder.

Door camera to robot camera, lower bound (`door_to_robot.py`; gallery = 417 ESP32 door body crops of 2026-11-14, DQK / HNHL / KR; queries = robot-camera crops of other days and outfits: DQK and KR 2026-11-28 outfits 1 and 2, HNHL D4 2026-11-27; rank-1 over 3 identities, chance 0.33, 2403 crops): default encoder 0.47 per frame (AUC 0.62), Market x0.25 0.33, pursuit ft2 0.34, clothes-independent 0.26, PRCC fine-tune 0.32; track pooling K = 8 changes none of them by more than 0.05. Per group (default encoder): outfit 1 0.10, outfit 2 0.54, HNHL 0.82. Outfit and day differ between the door and the robot recordings, so this mixes the camera gap with a clothes change and is a floor, not the design case; it shows that a door crop of another day does not lock the robot. The same-day, same-outfit pair (ESP32 enrolment, then robot walk) is not recorded.

Target lock: `TargetLock` re-scored appearance every frame, so a similarity dip dropped the lock. `tracking.hold_similarity = 0.50` (new, optional) keeps the already-locked ByteTrack id down to that similarity (state RELOOK) unless another track beats it by the margin at lock level. Replay of the real lock on D6 at `lock_similarity` 0.70 (`lock_replay.py`, 6 passes, 2 people, 10 Hz): locked fraction 84-92 % to 98.7-99.8 % on the new-clothes session, 97-98 % to 99.7-99.8 % on the first; 0 id switches in both. The crossings were easy (no full occlusion, stable ByteTrack ids) and the thresholds come from 2 identities (target 0.62-0.84, other person at most 0.69); not yet tested on the robot in closed loop.

Lunge: the area rule fires 7 times in 275 s of walking negatives (7.6 per 5 min), most on the walk-toward and hard-negative sets; target is at most 1 per 5 min. Pixel CNN best recall 89 % at about 20 false alarms per 5 min (D4 cross-validation, oracle threshold). Neither method reaches 90 % recall with at most 1 false trigger per 5 min on this camera; the limit and the evidence are in `week-08/lunge_pixels/README.md`. The robot keeping 1.2 m stand-off in pursuit is the main defence. Harmony4D labels are heuristic (20 fps assumed).

## Acceptance criteria status (Implementation Plan section 4.3)
- Motion calibration (carry-over C5): NOT closed. Spin ratios scatter about +-12 % around 0.95; the forward drive was 0.68 / 0.38 / 0.62 m for the same 2 s command and the drift changes sign. In the spin segments the board-based forward position reads -0.01 to -0.26 m although the robot does not move, so the measurement noise (about 0.2 m with 25-40 px boards at 1.3-1.8 m) is as large as the 0.4 m drive. DQK decided on 2026-11-23 to stop here and report these as limits. A tape-measure forward test (5 drives, reset between them) was proposed and not done.
- Camera calibration: `calib/camera.json` unchanged; pitch only (+0.48 deg), the mount is unstable (tightenable), refit after any bump.

## Blockers / risks
- **Camera slot CAM0 on the Jetson is faulty or its cable end is bad** (2026-11-23): on CAM0 the sensor probes but delivers no frames (CSI lane errors, `No cameras available`, even after reseating and a reboot); on CAM1 (`imx219 8-0010`) it streams at about 20 FPS. The camera must stay on CAM1. Cause not established. Tell the supervisor (school property).
- **Robot crashed repeatedly a few seconds after boot** (reported 2026-11-23; uptimes of 1-9 min seen all afternoon). The 6-pin cable tested fine with a DT-830 (0.1-0.2 Ω per wire after the 0.3 Ω probe offset, no break in the wiggle test); battery 12.41 V idle, 12.25 V at turn-on. A live probe slipped and caused a spark with a power drop, then the robot recovered (do not probe live pins by hand). Since then the robot ran on one boot for 48 minutes (same boot id in the log, including both motion runs; 12.09 V at the end) in 5 W mode. Cause NOT found; the boot logger is running. Tegrastats shows no 5 V input power on this L4T.
- The robot's boot crashes may be linked to the camera slot fault: not tested.
- The unsigned control packets limit stays (no `data/control.key`, C15).

## Next week
- Stage A and the engine build wait for HNHL's ONNX; D3 and D4 need all three people; the evasion trials need the floor session (Thu 11-26, phone at 240 fps on a tripod): wheel angle and delay per strike, with the pivot design question (C12) in view.
- Decide whether to run the tape-measure forward test.
- Commit the uncommitted files (sentry_ui, boot logger, notes, calibration files) after the user says which ones.
- Re-measure `min_pwm` and gains on the new robot; outsider identities for re-ID (at least 5 people) and the ESP32 face session; 15+ min of fresh walking negatives.

## Hours
-
