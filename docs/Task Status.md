# Task Status (single ledger, last updated 2026-12-09)

One place for "is this done?". Update it in the same commit that finishes or changes a task; the plan (`Implementation Plan.md`) keeps the reasoning, this file keeps the state.

Status words: **DONE** (evidence meets the criterion), **PARTIAL** (measured or built, incomplete or below the threshold), **NOT MET** (measured and failed), **OPEN** (not run yet), **DECIDED** (changed or dropped by a team decision, with the date), **UNVERIFIED** (the plan and reports give no result; check before claiming anything). Evidence is a file or a plan row; a row without evidence stays UNVERIFIED.

## Carry-over rows (Implementation Plan section 5)
| # | Task | Status | Evidence / what is left |
| :-- | :-- | :-- | :-- |
| C1 | Week 7 package leftovers | DONE | closed before 2026-11-24 |
| C2 | Laptop-path link-loss stop <= 350 ms | PARTIAL (2026-12-10: robot watchdog fired 307-316 ms after the last packet in 10 of 10 valid trials; video upper bound 0.51-0.85 s, median 0.63 s, includes video delay; wheels on a table, spin in place, laptop path only, `week-10/c2_1210_summary.json`) | only the upper bound 0.48-0.52 s is recorded (R1 release 35 ms); no new measurement in the plan or reports |
| C3 | D3 (re-ID gallery, ID switches, re-lock) | PARTIAL | 12-10 first moving run with HNHL (blue polo, target) + KR (dark jacket, distractor), 90 s, robot following, no strikes (`data/pursuit/d3_1211_1`, local, faces): the lock stayed on HNHL through both crossings (0-66 s), then went to KR at 66.7 s (side by side) and was back on HNHL by 85 s: 1 wrong lock + 1 recovery in 90 s, NOT MET against <= 1 switch per minute if both count; exact recovery time not verified (frame montage `lock_check.jpg`). Tracker ids fragment (13 ids) but the lock held. Earlier stand-ins: stand-ins: D4 11-27 (DQK+HNHL crossing 3.0 min, 0 switches), D6 11-28 (DQK+KR, 2 outfits). Missing pair: HNHL+KR |
| C3b | Door-to-robot handoff, same person, same outfit | PARTIAL | done 2026-12-05: door walk-ins, rank-1 0.80 (DQK 0.99, KR 0.77, HNHL 0.42), lock replay negative (see the 12-05 rows below); floor value was 0.47 on mismatched days |
| C4 | Re-ID model choice, real-data re-runs | PARTIAL | encoders compared on real crops (week-08) and on the 12-05 r_det frames: no encoder beats osnet_ain_x1_0 on this data; model not formally frozen; KR's re-runs of sector logging / Phase 2 replay / ByteTrack on real data UNVERIFIED |
| C5 | Uplink p95, min_pwm, 3 m dead reckoning (issue #159) | PARTIAL | 3 m run stopped 12-02 (`week-09/pursuit-trials-1202.md`); open: min_pwm re-measure, two 120 s uplink runs per network, optional tape forward test |
| C6 | Phase 1 end to end on the robot (issue #160) | PARTIAL | explore and map ran 12-02, stuck detector added; open: stuck detector on a real hug, walls from the camera, map against tape, sweet-spot 5/5 |
| C7 | Pursuit band and hold on the robot (issue #156) | ABANDONED 2026-12-09 (DQK): a slow walker is hard to control and gives no useful data; kept as NOT MET with the data below. Old status: PARTIAL (data exists, target not met) | 4 live runs on 12-02 (`week-09/pursuit-trials-1202.md`, `data/pursuit/live_1202_*`): in band 56.6 % (29.7 s partial) / 20.7 % / 36.9 % (partial) / 23.5 %; target 80 % not met in any run, also 9.4 % and 18.1 % on the old robot; TARGET_STATIONARY events logged in 3 of 4 runs (hold entry not timed against the walker's real stop, no ground-truth clock); simulation and KR's replay (#154: 30.6 % to 44.2 % with kp 3.0, v_max 0.92) say the 0.3 cap and the +/-0.2 m band limit it, so more runs with the same gains repeat the result; a new run is worth doing only for new gains after the walking-speed and gain decision (open); G3 Mon 12-07 |
| C8 | Handshake 10/10 and 10/10, find-door | OPEN | best 9/10 and 7/10; session Mon 12-14 |
| C9 | Obstacle layer: wires, D5 session, exploration T2 | OPEN | wire recall 0.000; exploration never run on the robot |
| C10 | Face verification with outside people | DECIDED | outside volunteers dropped 2026-12-05 (DQK): 3 team identities, reported as a limit |
| C11 | FP16 against FP32 on the RTX 4050 | OPEN | only the RTX 5060 exists |
| C12 | Strike pulse, wheel model | PARTIAL | measured 11-28 on the floor (front centre 12.6 cm, heading +79 deg; model 8.6 cm, 72 deg); padded-lunge trials open |
| C13 | Docs and report-plan sync | DONE | 2026-11-21 (KR's week-03 log stays KR's) |
| C14 | Demo footage with overlays | OPEN | W12 |
| C15 | Signed control packets | OPEN | first to be cut; `data/control.key` missing |

## Acceptance rows (Implementation Plan section 4.3)
| Feature | Status | Evidence |
| :-- | :-- | :-- |
| Video uplink (p95 < 50 ms) | NOT MET (re-measured 2026-12-10 on the new robot, phone hotspot, clocks synced RTT 3 ms: two 120 s runs p50 21 / 23 ms, p95 90.5 / 95.6 ms, 19.7 / 19.3 fps, 31 / 88 sequence gaps; `week-10/c5_uplink_1210_run*.log`); old row:  128 ms measured 11-11 (plan C5, old robot); new robot: clocks not synced, timing spread alone has p95 18-91 ms, above 50 ms in 3 of 5 recordings (HINT, `week-09/codebase_audit.md`) |
| Control link (stop <= 350 ms) | PARTIAL | see C2: watchdog 307-316 ms in the robot log (stop command issued, not mechanical braking); video bound 0.51-0.85 s |
| Fisheye calibration (RMS < 1.0 px) | DONE (old robot) | `calib/camera.json` rms_px 0.829, 52 views, 2026-10-11; same robot and camera, no recalibration needed (DQK 2026-12-10) |
| Camera tilt self-calibration | DONE | 2026-10-14 numbers in the row |
| Obstacle distance | NOT MET | `week-06/experiment_B/results/judge_org_ft.json`: fine-tuned median relative error 6.6 % but 8 of 24 objects found (worst errors 42-58 %); deployed detector 1 of 24 |
| Obstacle repulsion | OPEN | never run on the robot (C9) |
| Floor-level obstacles | NOT MET | wires recall 0.000; other classes UNVERIFIED |
| Entrance recognition, classroom door | DONE | TPR 1.00 / FPR 0.00 on 2026-10-12 |
| Motion calibration + dead reckoning | PARTIAL | old robot 2026-10-24: 14.5 cm with ArUco (met), 98 cm open loop (not met); new robot not measured |
| Sweet-spot selection | PARTIAL | 6 counted T2 runs (4 on 10-30, 2 on 11-14); all six by DQK's rule (furniture within 1.5 m accepted), only 11-14 runs 8 and 9 meet the strict 1 m wording (wall 0.30 / 0.45 m, door 2.94 m, near the 3.0 m edge); declared room from tape, not a self-built map; selector logic: `tests/test_declared_room.py`; C6 5/5 on a built map stays open |
| ESP32 handshake | NOT MET | best 9/10 and 7/10 |
| Face verification | PARTIAL; deployed threshold lowered 0.45 to 0.38 on 2026-12-09 (DQK); offline re-measure on the 12-05 walk-ins (enrol 11-14, 715 genuine / 1430 impostor pairs): buffalo_s TAR 0.835 at FAR 0.0014 (was 0.805 at FAR 0), IR50 0.848 at FAR 0; still below 95 % TAR, not measured live (`week-10/face_crossday.json`); model name now in config `[face]`; | TAR 0.937 at FAR 0 of 1754 against >= 95 %; team only |
| OSNet re-ID | PARTIAL | now >= 3 identities (DECIDED 12-05); same-day 3-person per-distance data in `week-09/session-1205.md`; the design case (door to robot) waits for C3b; clothes change breaks the match |
| Sector logging | PARTIAL (synthetic only) | 99.7 % / 100 % come from synthetic trajectories (`tools/evaluate_sector_accuracy.py`, `tools/replay_phase2.py`); no real D2 track scored |
| Tracking (<= 1 switch/min) | DONE on stand-ins | 4.5 min two-person scenes, 0 switches (D4, D6); not a robot-following run |
| Pursuit PD | NOT MET, no further runs (C7 abandoned 2026-12-09) | 4 runs 12-02: 20.7-56.6 % (full runs 20.7 and 23.5 %), 80 % target; 11-16 9.4 %, 11-20 18.1 % |
| Hold detector | DONE | simulation (T0) |
| Standoff hold | PARTIAL | hold events logged 12-02 (3 of 4 runs), trigger delay and re-centre time not measured against the walker's real stop |
| Strike detection | NOT MET (live wiring missing, #155) | 7.8 false triggers per 5 min on D4 against <= 1; recall 89 % at about 20 per 5 min. 12-06 offline re-score on D6 s1/s1b/s2 and D7 (32 min of walking, strikes merged within 1 s): 32 events, 5.0 per 5 min (D6 2.6-4.1, D7 8.5); `week-10/strike_negatives.py`, `strike_neg_*.json`; d3b_1205 (55 min recording, 11 strikes, 0.99 per 5 min of recording but only about 1000 s have a person in view, so about 3.3 per 5 min of person time) added 12-09 |
| Room map | UNVERIFIED | map error against tape not recorded |
| Coverage planner | OPEN | `nav/coverage.py` (W9, KR) |
| Search and re-acquire / Search exhausted / Full loop | OPEN | W10-W12 |
| GPU budget | PARTIAL | `week-06/gpu_rtx4050_1113`: peak VRAM 0.89 GiB; 19.23 FPS only with the door pipeline at 5 Hz (9.20 FPS with every model every frame); the 5 Hz schedule exists only in the profiler |
| Edge conversion parity | DONE | 2026-10-16 public photos; Stage A ONNX parity 919/919 boxes (#143) |
| Edge latency and load | DONE (person in view) | 10-24 old robot p95 78.1 ms (`week-03/edge_deploy/person_bench.out`, 1.36 people per frame); 11-13 MAXN p95 89.2 ms; 12-10 new robot p95 73.3 ms with 1.57 people per frame (`week-10/jetson_bench_1210/`); live ESP32 door frames not benched on the new robot |
| Edge obstacle layer, Stage A | NOT MET | G2 not met 2026-11-29 |
| Edge pursuit, Stage B (issue #161) | OPEN | G3 decided Mon 12-07 |
| Edge safety | OPEN | |

## Week 9 / Saturday 2026-12-05 session
| Task | Status | Evidence |
| :-- | :-- | :-- |
| 3-identity decision (>= 3, outside volunteers dropped) | DECIDED | plan, `config.toml` `min_eval_identities`, protocols |
| ESP32 holder corrected (DQK, not KR) | DONE | plan, `CLAUDE.md`, memory |
| r_det, 3 people (`data/rdet/kr_2`, `hnhl_1`, `dqk_1`) | DONE (provisional) | cross-scored: single threshold 4.2 / 2.4 / 4.2 m (DQK / KR / HNHL); `week-09/rdet_cross.md`; `detection_radius_m` NOT changed (waits for the lock threshold; decision in issue #157) |
| Offline improvements: pooling, far-view gallery, per-distance threshold, encoders, face by distance | DONE | `week-09/session-1205.md`, `rdet_*.py` |
| Public-pool threshold (step 1) | DONE | flat 0.60-0.64, teammates false-accept close up; floor only |
| PRCC fine-tune retrain (step 2) | DONE, no gain | checkpoint `data/reid_work/ft/osnet_x0_25_prcc_ft.pth`; worse than osnet_ain_x1_0 on the 12-05 frames (r_det 1.2/1.8/1.8 m at one threshold), no clothes-change gain on a full outfit change; `week-09/session-1205.md` |
| C3b door walk-ins (ESP32, 3 people) | DONE | `data/d3b_1205` (segments `<NAME> s1 door`), person found 81-90 %, head+chest only; extra robot query passes dropped (the r_det runs are the queries) |
| C3b door-to-robot score | PARTIAL | rank-1 0.80 over 3 identities (DQK 0.99, KR 0.77, HNHL 0.42; KR and HNHL both in black jackets); `week-09/session-1205.md`, `door_to_robot_rdet.py`; lock replay from the door enrolment still open |
| C3b lock replay from the door enrolment | DONE, negative | lock never acquires at 0.70; sweep 0.45-0.65: KR 0.44 locked at best, HNHL 0.07 with 36.6 % wrong person; door enrolment cannot drive the lock for similar jackets, enrol from the robot view at the handoff; `week-09/door_lock_replay.py/.json`, `session-1205.md` |
| HNHL r_det re-run (`data/rdet/hnhl_2`) | DONE, same frame-rate drop | 13.1 to 4.3 fps over 120 s (first run 19.3 to 4.4); gallery 121 vectors; r_det 3.0 m at 0.70 (first run 4.2 m); cause unproven (leftover recorder was running, Wi-Fi -56 dBm); report 3.0-4.2 m with the caveat |
| C2 link-loss stop | PARTIAL, rechecked 12-05 | 11-23 video bound 0.49-0.60 s (includes video delay), 11-12 watchdog seen 0.28-0.30 s, R1 release 7 ms; missing: robot-log measurement with Wi-Fi off |
| C5 uplink / min_pwm | OPEN, rechecked 12-05 | only `latency_1111` (old robot, p95 128 ms); `min_pwm` 0.12 is the old robot's value and zeroed the new right wheel on 11-28; no new-robot data |
| 360 deg in-place scan, path following on the saved map, 3 m path error (issue #158) | OPEN | no tool and no data |
| D3b crossing HNHL+KR | DONE (recorded 12-05: `data/d3b_1205`, segment 'HNHL s1 cross with KR', 60 s; used by the lock replay row) |  `tools.reid_passes d3b_1205 --person HNHL --session s1 --passes cross:KR` (60 s) |
| Door head-and-chest person model (find a suitable detector + re-ID for ESP32 crops that show only head and chest at 2 m) | OPEN | decided 2026-12-05 (DQK): the ESP32 sees only head+chest at 2 m (full body would need a vertical FOV of about 47 deg); first data on 3 frames (`data/esp_view_1205d/e/f.jpg`, conf 0.05): yolov8n 0.42 / 0.05 / 0.17, yolov8s 0.67 / 0.55 / 0.90, yolov8n-pose 0.59 / 0.79 / 0.80; the deployed threshold is not checked against these; then OSNet/face on such crops vs robot full-body crops (C3b). 2026-12-09, 102 walk-in frames of `data/d3b_1205` (`week-10/door_person_detectors.py`, `.json`): person found at conf 0.25 / 0.50: yolov8s 0.86-0.94 / 0.79-0.85 (best), yolov8n-pose 0.77-0.94 / 0.65-0.91, yolov8n 0.27-0.82 / 0.12-0.69 (DQK worst); yolov8n is not usable at the door, yolov8s or the pose model is |
| Live strike detection (LungeDetector to STRIKE to EVADE in the live loop) | OPEN, BLOCKED | no live runner produces STRIKE from the camera: `pursue_live --evade` is keypress `e` only, `deploy_live` has no strike code; detector (HNHL, `sentry/perception/pose.py`, on `origin/main` only; this branch is behind) and EVADE (KR) exist; issue #155 assigned to KR, HNHL reviews, DQK runs trials; found 2026-12-05 |
| Evasion trials with a person (T2) | BLOCKED by #155 | the pulse itself is measured (C12: 11-23 wheels off, 11-28 floor); live lunge trial waits for the wiring |
| C7 pursuit and hold trial (last) | NOT NEEDED TODAY unless new gains are chosen | evidence in C7 row; the G3 decision needs the walking-speed and gain choice, not more runs with the old gains |
| HNHL re-recording (frame-rate drop 19.5 to 7 fps at 30 s) | OPEN, only if needed | cause unproven |

## Sunday 2026-12-06 (laptop only, no robot)
| Task | Status | Evidence |
| :-- | :-- | :-- |
| Face model comparison (public sets) | DONE | AdaFace IR50 beats buffalo_s at 14-28 px (+4 to +9 points) and on XQLFW (94.9 against 92.4 %); IR18 equals buffalo_s; IR50 ONNX parity cos >= 0.9999998, 174 MB FP32 against 13 MB; TensorRT on the Nano not tested; `week-10/face_*.json`, `face_onnx_parity.json` |
| Face cross-day check (enrol 11-14 door, test 12-05 walk-ins) | DONE, below target | 5 enrolment frames per person; face found in 715 of 807 walk-in frames; TAR at the deployed 0.45 / FAR 0: buffalo_s 0.805, IR50 0.834 (at FAR 0 threshold 0.828 / 0.849); the 92 faceless frames are the first ~12 % of each clip (door closed or opening, nobody in view, checked on a montage), not detector misses: detector sweep (det_thresh 0.2-0.5, size 320-960, 2x upscale) changes the found rate only 87-90 %; TAR among frames with a face found: buffalo_s 0.909 / IR50 0.941 at 0.45, 0.934 / 0.958 at the FAR-0 threshold (in-sample impostors, optimistic); same-session enrolment gave 1.000 (optimistic, same clip); walking frames, not the D2 look-at-lens protocol, so not comparable with 0.937; `week-10/face_crossday.json`, `face_door_check.json` |
| Strike rule variants (offline, D4 cal/test + D6/D7) | NOT MET, limit | deployed area rule recall 1/12 (cal) and 4/12 (test); persistence, width-and-height and longer windows cut false triggers to about 0.5-1.4 per 5 min but recall falls to 0; no bounding-box variant meets both targets; shoulder-width keypoint rules reach recall 0.25-0.67 but 13-55 false triggers per 5 min on D4; arming only after a still period barely helps (2.6 to 2.3 per 5 min on test); the D6/D7 'extra' column is invalid for keypoint rules (keypoints not passed); the pose CNN gave 89 % at about 20 per 5 min; D6 s1/s1b/s2 + D7 pooled 5.0 events per 5 min (d3b_1205: 0.99 per 5 min of recording, about 3.3 per 5 min of person-in-view time); `week-10/strike_variants.py/.json`, `strike_negatives.py` |
| Pursuit standoff hysteresis | BUILT, not run on the robot | `sentry/nav/standoff.py` (stop within 0.08 m, restart beyond 0.18 m) wired in `tools/pursue_live.py`; 1-D simulation (hypothesis) at walk 0.10 m/s with kp 3.0 / v_max 0.80: in-band 0.67 to 0.89 (0.15 m/s: 0.42 to 0.56; old gains: no change, 0.32 to 0.34); `week-10/sim1d_hysteresis.py`, `tests/test_standoff.py`; needs 3 robot runs |
| Face threshold transfer (day A 11-14 thresholds, day B 12-05 walk-ins) | DONE, IR50 meets on this data | threshold from FAR 1 % on the 11-14 door session applied to the 12-05 walk-ins: IR50 TAR 0.965 (frames with a face) at FAR 0.42 % (threshold 0.329); at the FAR-0 threshold 0.954 at FAR 0 (0.387); buffalo_s 0.943 at FAR 0.14 % (0.381) and 0.934 at FAR 0 (0.413), below 95 %; the deployed 0.45 is above all of these (buffalo_s 0.909); 3 identities, one ~22 s clip each, walking frames; `week-10/face_thr_transfer.json` |
| Link-loss measurement (C2) | BUILT, not deployed | `jetson/robot_udp.py` prints `watchdog stop: N ms since the last valid packet`; test in `tests/test_controller.py`; deploy to the robot and run 10 wheels-off trials |
| Robot-view enrolment lock replay | DONE, caveat | TargetLock enrolled from the r_det gallery, 12-05 crossing replay: locked 59-61 % at 0.70, 74-77 % at 0.50-0.65, wrong person 0-0.4 %, 0-2 switches per min; the two gallery halves are near identical (cos 1.0), so the oracle is circular; `week-10/robot_enrol_lock_replay.py/.json` |
| G3 (Stage B) | NOT PASSED (accepted by DQK 2026-12-09) | needs G2 (not met 11-29) and the pursuit, hold and strike rows; keep pursuit on the laptop; record at the 12-07 decision; `week-10/gap_analysis.md` |
| Thursday 12-10 robot session plan | READY | `docs/Session Plan 2026-12-10.md` (solo, no floor, 2026-12-09: C2 10 trials, C5 uplink and min_pwm, handshake references, Jetson load; no pursuit) |
| Decisions 2026-12-09 (DQK) | DECIDED | face threshold `whitelist_cosine` 0.38; `detection_radius_m` 2.4 m (issue #157); G3 not passed; C7 abandoned (no more pursuit runs, the standoff hysteresis stays built and untested) |
| Link problem 2026-12-09/10 | RESOLVED | laptop Wi-Fi 'Leisure Power Save' Auto -> Low (Realtek RTL8852BE) took the video from 2.4 fps to 20.0 fps, ping 11 ms; cause was the laptop receive side, not the robot or our code (raw TCP, old code restored, `week-10/uplink_diagnosis_1209.md`); the setting may revert after a Windows or driver update |
| min_pwm per wheel, new robot | MEASURED on a table (2026-12-10) | first moving step (2 ramps each): left fwd 0.10/0.08, left rev 0.06/0.08, right fwd 0.14/0.10, right rev 0.08/0.12; step 0.02, picture-motion method (`tools/min_pwm_probe.py`, `week-10/min_pwm_1210/`); right wheel needs about 0.03 more than left; robot's 0.12 left unchanged; recheck on the classroom floor before any change |
| Jetson load bench, new robot | MEASURED (2026-12-10) | MAXN, Stage C with the door thread, 120 s, still image for the door, the person detector counted 1.57 people per frame (`avg_people` in `b_c_1210.out`; who or what was in view is not recorded), motors untouched: 19.78 fps (26 of 2375 skipped), compute 40.9 ms mean / p95 65.6, capture to result 50.3 / p95 73.3 ms, door 68.3 ms per run (595 runs); RAM 2.07 GB mean (2.18 max), GPU 47 % mean (99 peak), 32.5 C max, battery 12.37 to 12.36 V; robot back in 5 W; `week-10/jetson_bench_1210/` |
