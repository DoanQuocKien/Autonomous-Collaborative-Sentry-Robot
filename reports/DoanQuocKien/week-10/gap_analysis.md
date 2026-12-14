# Gap analysis of the unmet acceptance rows (2026-12-06, read-only desk study)

Scope: rows NOT MET / PARTIAL with a measured number in `docs/Task Status.md` (2026-12-05). Every figure below comes from the file named next to it; anything else is marked HYPOTHESIS. Nothing was run on the robot, nothing was trained, no code or config was changed.
Where: **robot** = needs the JetBot, **ESP32** = tower at the door, **laptop** = new code or a live laptop check, **offline** = existing recordings only.

## 1. Pursuit in band (1.2 +/- 0.2 m, >= 80 %)
| | |
|---|---|
| Gap | Full 60 s runs 20.7 % and 23.5 %, best partial 56.6 % (29.7 s); old robot 9.4 / 18.1 % (`week-09/pursuit-trials-1202.md` table) |
| Cause 1, VERIFIED | Too slow to follow: `kp_distance` 0.8 gives less than the 0.45 forward minimum for any error < 0.56 m, so the robot crawls at the minimum (about 0.14 m/s); `v_max` 0.55 is about 0.19-0.21 m/s (`pursuit-trials-1202.md` sim section; `config.toml [pursuit]`). New robot: 0.25 m/s at v = 0.7 (same file, 3 m section). The sim matches 23.5 % at a walk of about 0.15 m/s (one data point) |
| Cause 2, VERIFIED (code) | The dead band is the whole acceptance band: `tools/pursue_live.py:274` sets v = 0 once the 5-frame median is within +/- 0.2 m, so an approaching robot stops at the band EDGE (1.4 m or 1.0 m) and any step of the person, or range jitter, puts it back out. The comment at `:47` says the foot-row range jitters by 0.2 m when the robot starts or stops, i.e. the full band width |
| Cause 3, HYPOTHESIS | Range bias from pitch: with H = 0.100 m a 1.2 m range is 4.76 deg below the horizon, so +/-0.5 deg of pitch (body rocking on start/stop, mount) moves it to 1.09-1.34 m (geometry, not measured). Run 3_2: 37 % of frames nearer than 1.0 m and 37 % reverse commands (`pursuit-trials-1202.md` "per-frame" lines) fit this or a person walking back toward the robot; not separated yet |
| Fix 1 (laptop, 2 h) | Stop band around the centre with hysteresis: stop when the median is within +/-0.08 m of 1.2 m, restart only beyond +/-0.18 m (two knobs in `[pursuit]`, one unit test). Run it first in `sim1d_pursuit.py` (week-09) with the same seeds |
| Fix 2 (laptop, 0.5 h) | `kp_distance` 3.0, `v_max` 0.80 inside the existing 0.3 cap: sim 0.58-0.67 at 0.10 m/s walk, KR replay 30.6 % to 44.2 % (#154, ledger C7). The cap itself is a safety decision and stays |
| Fix 3 (offline, 1 h) | From the 12-02 `log.csv`: share of `range_src` = trunk vs foot, and range spread in the 0-10 s still segment while the robot starts/stops. If foot-row jitter dominates, force the trunk range during pursuit |
| Measure | sim first (in-band mean of 20 seeds per walking speed), then 3 live 60 s runs at a stated walking speed. Report two numbers: whole run and the still segments after 2 s settling (the plan row says "steady-state distance") |
| Realistic? | NOT over a walking protocol: the sim reaches at most 0.67 at 0.10 m/s and 0.42 at 0.15 m/s with the best gains (`pursuit-trials-1202.md` table). The still-segment score may reach 80 % (HYPOTHESIS). Honest wording: "In band X % over 60 s at a walk of Y m/s; Z % in steady state; the 0.3 speed cap (safety) and the +/-0.2 m band limit following a walker; the 80 % target holds only for a stationary or near-stationary target" |

## 2. Strike detection (recall >= 90 % on D4, <= 1 false trigger / 5 min)
| | |
|---|---|
| Gap | Deployed area rule: recall **9/24 = 37.5 %** on D4 lunges, 7.8 false/5 min on D4 walking (`week-08/d4_eval/README.md`); 12-06 negatives: 32 events in 31.9 min = 5.0/5 min (D6 2.6-4.1, D7 8.5; `week-10/strike_neg_*.json`). The ledger's "recall 89 %" is the pixel CNN at 19.7 false/5 min (`week-08/lunge_pixels/README.md`), not the deployed rule: the ledger row mixes the two |
| Cause, VERIFIED (code) | `origin/main:sentry/perception/pose.py:123-131`: one frame pair with area growth > 0.40 inside 100 ms fires; no persistence, no box-continuity check, ankle cue disabled (`config.toml [strike] ankle_rise_fraction = 0.0`). At 20 fps the 100 ms window is about two frames |
| Cause, HYPOTHESIS | False triggers come from box jumps (arms out, partial occlusion, the largest-person box switching between people: D7 has 11.9 % multi-person frames, `strike_neg_D7_neg_1128.json`) rather than approach; misses come from lunges whose growth spreads over more than 100 ms (wider label window raises recall to 54-62.5 %, `d4_eval/README.md`) |
| Fix 1 (offline, 3 h) | Re-score D4 lunges + D6/D7 negatives from the saved `pose-*` rows (no new inference) with: (a) box height growth instead of area (arms change width, an approach changes height and the foot row); (b) require IoU >= 0.3 with the previous box; (c) growth sustained over 2 consecutive windows; (d) arm only while the target is in HOLD (a lunge starts from the standoff; walking is not HOLD). Grid over window 0.1-0.3 s |
| Measure | recall on the 24 D4 lunges and false/5 min on D4 walking + D6/D7 (32 min) for each variant; pass = >= 22/24 and <= 1/5 min |
| Realistic? | NO by 12-28 (the 11-28 decision already says report the limit; the best CNN setting is 89 % at 19.7/5 min). Live trials stay blocked by #155. Wording: "Strike cue from one 0.10 m camera: recall 37.5 % at 7.8 false/5 min (area rule); CNN 89 % at 19.7/5 min; neither meets 90 % / 1 per 5 min; defence relies on the 1.2 m standoff and the evade override". Report variant (d) separately, it changes what is counted |

## 3. Face verification (TAR >= 95 % at FAR <= 1 %)
| | |
|---|---|
| Gap | Pooled TAR 0.937 at 0.45, FAR 0/1754, clip bootstrap 0.904-0.970 (`week-06/t2_1114/README.md:25,35`) |
| Cause, VERIFIED | Enrolment, not the model: with a door-session gallery buffalo_s gives TAR 1.000 at FAR 0 and FAR 1 % (n_gen 862, n_imp 1724, `week-10/face_door_check.json`); the 0.937 used webcam-enrolled vectors whose images were not kept (`face_door_check.py` docstring). Threshold sweep on the 11-14 data: 0.40 gives TAR 0.990, FAR 0 (`t2_1114/README.md:32`), in-sample |
| Fix (offline, 2 h) | Cross-day check: enrol from `door_1114` straight frames, test on the 12-05 door walk-ins (`data/d3b_1205`, segments `<NAME> s1 door`) at 0.45 and 0.40. Then HNHL decides #118: enrol from the door camera, threshold 0.40 or 0.45 |
| Measure | TAR at FAR <= 1 % on the other-day session, 3 people; pass >= 0.95. Outside-identity support: LFW 10-fold accuracy buffalo_s 0.996, XQLFW 0.924, LFW at 14 px faces (`--down 14`) 0.903 (`face_lfw_*.json`, `face_xqlfw_d0.json`); accuracy, not TAR at FAR |
| Realistic? | YES on the team (door enrolment). Limit wording: "3 team identities, door camera, enrolment and test N days apart; no outside people (C10); public-benchmark accuracy as the outside check" |

## 4. OSNet re-ID (rank-1 >= 85 %)
| | |
|---|---|
| Gap | Door-to-robot rank-1 0.80 (DQK 0.99, KR 0.77, HNHL 0.42), 2191 frames (`week-09/session-1205.md` C3b section) |
| Cause, VERIFIED | Two members in black jackets: own 0.57 / 0.47 vs best impostor 0.55 / 0.48 from a head-and-chest door crop; door enrolment never locks at 0.70 while a robot-view reference reaches p90 0.80-0.83 (same file, lock replay). Clothes change: TAR 0 at every mark (same file, r_det section). Encoder swap and PRCC fine-tune gave no gain (same file, steps 2 and 4) |
| Fix (offline, 3 h) | Score the design the plan already falls back to: robot-view enrolment at the handoff. Gallery = each person's r_det ENROL frames, queries = the unused robot stream of the 12-05 walk-ins (`data/d3b_1205/jetbot`, audit item 5; check the person is in view first) and the HNHL+KR crossing |
| Measure | rank-1 over 3 identities with a 95 % interval; pass >= 0.85. Keep the door-crop result as a separate line |
| Realistic? | Robot-view same-outfit: likely (HYPOTHESIS). Door-to-robot with similar jackets and any clothes change: NO. Wording: "rank-1 X (robot-view enrolment, same outfit, 3 identities, chance 0.33); door head-and-chest to robot 0.80; a clothes change breaks the match (TAR 0)" |

## 5. Video uplink (p95 < 50 ms)
| | |
|---|---|
| Gap | Old robot, clock-synced: p50 46 ms, p95 128 ms, p99 192-199 ms, 19.4-19.6 fps (`week-06/classroom_1111_pm/README.md:83`). New robot: spread alone p95 18-91 ms, over 50 ms in 3 of 5 recordings (`week-09/codebase_audit.md` row 5) |
| Cause, HYPOTHESIS | Wi-Fi tail on the shared 2.4 GHz phone hotspot: the median is near the limit and the tail is 2.8x it; `t_cap` is stamped after the camera read (`jetson/camera_pub.py:76`), so the number is encode + air + decode only; `SNDHWM` 2 already prevents queue build-up (`:115`) |
| Fix (robot, 0.5 h, wheels still) | Two 120 s `tools.log_latency` runs on the new robot at the default (640x480 q60) and two at `--quality 40` (camera_pub option); same spot |
| Measure | p95 per run; pass < 50 ms and >= 20 fps |
| Realistic? | Probably NO on this hotspot (HYPOTHESIS). Wording: "p50 X / p95 Y ms on a shared 2.4 GHz phone hotspot; the 0.5 s freshness guard stops the robot on stale video" |

## 6. Link-loss stop (<= 350 ms)
| | |
|---|---|
| Gap | Only upper bounds 0.49-0.60 s from video (include video delay); watchdog seen 0.28-0.30 s on 11-12 (ledger C2 rows) |
| Cause, VERIFIED (code) | Measurement, not design: `jetson/robot_udp.py` stops after `--watchdog` 0.3 s of silence (`:81,142`) with a 20 ms select tick (`:201`), design bound about 0.32 s; the robot log prints motor changes with ms stamps (`:180`) but not the last packet time |
| Fix (laptop 0.5 h + robot 0.5 h, wheels off) | In `on_tick`, return/print the silence length when the watchdog fires (`"watchdog stop after %.3f s"`, Python 3.6-safe). Drive a constant command, switch the laptop Wi-Fi off 10 times, read the robot log |
| Measure | 10 trials, max silence-to-stop-call <= 0.35 s (motor spin-down is mechanical and reported separately) |
| Realistic? | YES (likely closes C2 in one short session) |

## 7. ESP32 handshake (10/10 accepts, 10/10 rejects)
| | |
|---|---|
| Gap | Valid best 7/10 accepts and 9/10 rejects (10-30); the 11-11 10/10 + 10/10 used reject trials from another pose (rejects INVALID) (`week-06/classroom_1111/README.md:5-7`) |
| Cause, VERIFIED | Placement-specific references: the same refs on the old placement accept 1/10 (`classroom_1111/README.md:7`) |
| Fix (ESP32 + door, 1 h, Mon 12-14) | Refs from the final tower pose; 10 accepts with lift-and-replace before each, 10 rejects turned away and aimed at the glazed partition; live rule unchanged |
| Realistic? | YES if the tower pose is reproducible (HYPOTHESIS). Wording if not: "X/10 and Y/10 with re-placement; references must be retaken whenever the tower moves" |

## 8. Obstacle layer (distance; floor-level wires)
| | |
|---|---|
| Gap | Fine-tuned detector finds 8 of 24 objects (median error 6.6 %, worst 42-58 %), deployed detector 1 of 24 (`codebase_audit.md` row 3); wire recall 0 on D5 dev, 12 wire masks (HNHL mid-term chapter 5); exploration never run on the robot; G2 not met |
| Cause, VERIFIED | Viewpoint: public sets are shot from human height, cables are 1-2 px thick (plan risk 30) |
| Fix (offline, 2 h) | No new model. Turn the UNVERIFIED classes into numbers: per-class recall/precision of the D5 dev candidate (legs, footwear, bags) so the report states which class passes |
| Realistic? | NO for wires and obstacle distance. Wording: "per class P/R as measured; wires not detected from a 0.10 m camera; the obstacle layer was not run in exploration" |

## 9. Stage B on the Jetson (G3, Mon 12-07)
| | |
|---|---|
| Gap | G3 needs the pursuit, hold and strike rows to pass on the edge path AND G2 passed (`Implementation Plan.md:183`); G2 not met 11-29, and none of those rows passes on the laptop |
| Decision | G3 fails by its own definition. Record it, keep pursuit on the laptop (the plan's backup), and move the Stage B effort (plan estimate 8-10 person-days, `:196`) to items 1, 3, 4 and 6 |

## Top 5 actions, 2026-12-06 to 12-13 (ranked by expected gain per hour)
1. **Mon 12-07: record G3 = not passed** (one line in the plan and ledger; frees the Stage B days). DQK, 0.5 h.
2. **Link-loss stop log + 10 wheels-off trials** (#6): small Jetson change, one short robot slot; likely closes C2. Add the 4 uplink runs (#5) to the same slot. Laptop 0.5 h + robot 1 h.
3. **Face cross-day check** (#3): door_1114 enrolment against the 12-05 door walk-ins; HNHL closes #118. Offline, 2 h.
4. **Pursuit dead band at the centre + kp 3.0 / v_max 0.80** (#1): sim and unit test first, then 3 live runs at a stated walking speed with both scores. Laptop 3 h + robot 1 h.
5. **Re-ID robot-view rank-1** (#4) on the unused 12-05 robot stream. Offline, 3 h.
Next after these: strike offline variants (#2, 3 h, report the limit either way); handshake trials Mon 12-14 (#7); D5 per-class table (#8).
Fix in the ledger: the Strike row should quote the deployed rule's recall 37.5 % (9/24); 89 % belongs to the CNN at 19.7 false/5 min.
