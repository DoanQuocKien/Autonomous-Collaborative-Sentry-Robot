# Tracking id transfer (D3 39.4 s) and person-based pitch in `pursue_live` (2026-12-12)

Everything here is a replay of saved frames (`--replay`, no robot). "Measured" = read from the logs or frames; wrong-person episodes were judged by eye on frames (HNHL blue polo + grey trousers, KR dark jacket + jeans + sandals). No frame is in the repo. The replay cannot show closed-loop behaviour (the robot's motion is baked into the frames). Branch base: `w10-d3-lock-gate` (re-ID gate, 31b4ed1) + `w10-live-tilt` (`person_tilt.py`).

## Task A: the 39.2-39.9 s id transfer

### What the frames show (measured)
Between 39.09 and 39.25 s KR walks across 0.4-1 m in front of the lens. Only legs are visible from 39.15 to 39.9 s (no torso, no head), and ByteTrack's id 5 (replay: 18) jumps from HNHL to the legs of the near person: in the live log the target's floor range goes 1.093 m (39.15) to 0.465 m (39.218), 0.63 m in 0.068 s (9 m/s), with box bottom 315 to 352 px. Then the box is feet-cut or above the horizon (`YAW_ONLY`, no range) until 39.9 s. HNHL (id 23 live / 25 replay) reappears standing at 40.04 s.

### Candidates and verdicts
| candidate | verdict |
|---|---|
| Torso crop from the pose keypoints (upper-body re-ID) | **Not usable here, not built.** During 39.15-39.9 s the frames show no torso at all, so there is nothing to crop; the pose shoulders/hips are not confident (`conf_min` 0.8). Skipping re-ID on a cut crop is already what the gate does on a lock change; a held id is never re-checked (the transfer happens on a held id). |
| Colour histogram on the torso (blue polo vs dark jacket) | **Not built**, same reason (no torso visible in the failing window). It could help at 66.7 s style merges when the torso is in view; untested. |
| Minimum track age | **No.** The transferred id was 5 s old (locked since 34.2 s). |
| **Motion-consistency gate** on the held id (`--jump-gate`) | **Built.** See below. |

### The gate (`Pursuit._jump_check`, default off, `[pursuit] jump_gate*`)
The held id's floor point (CameraGeometry via the pose file) moved more than 0.55 m since the previous frame (frames at most 0.25 s apart), **and** a second person is in view, **and** the nearer of the two floor points is closer than 1.2 m: drop the target, lock nobody for 1.0 s (`event = JUMP_REJECT`). The two extra conditions were added after the first version (distance only) failed:
- Without the second-person condition 3 of 4 fires in d3 were false (a lone person's box-bottom jitter: 1 m "jumps" at 1.5 m range, because the camera is 0.1 m high and looks up).
- Without the range condition one false drop at D4 9.9 s (far person, 5 px box-bottom jitter, 0.09 m per px at 1.6 m) moved the lock to the other person: the gate itself created a switch.
The 0.55 m / 1.2 m values were set **after** seeing this run (largest jump in clean d3 frames 0.50 m). They are tuned on the one event they fix.

### Results (replay, same frames, `--search`, `--no-obstacles --evade --evade-pose`)
Per-set numbers from `scripts/track_eval_1212.py`. Switches = 2 per wrong-person episode, as in `d3_lock_1211.md`.

| d3_1211_1 (90 s, moving) | id changes | JUMP_REJECT | wrong-person episodes (by eye) | wrong-locked s (approx.) | switches / min | locked frames |
|---|---|---|---|---|---|---|
| off | 7 | - | 3: 32.2-33.6 (KR legs), 39.2-39.9 (id transfer), 66.7-72.3 | 7.7 | **4.0** | 0.985 |
| `--jump-gate` | 7 | 1 (39.218) | 2 (32.2-33.6, 66.7-72.3) | 7.0 | **2.67** | 0.979 |
| `--reid-gate` 0.60 (previous work) | 4 | - | 1 (39.2-39.9) | 0.7 | **1.33** | 0.969 |
| both | 4 | 1 (39.218) | none long; residual <0.25 s each: id 6 box on KR's leg at 32.1-32.3, a mixed box at 39.15-39.22 | <0.5 | **0 long / about 0 to 2.7 if the two residuals count** | 0.964 |

With the gate the target is None from 39.218 to 40.23 s (jump-only) or 40.64 s (with re-ID), then HNHL is re-locked; the wrong lock 39.44-39.9 s no longer happens. Cost: about 1 s of no target per catch.

False rejections on the labelled static sets (jump gate on; id changes and JUMP_REJECT counts equal the gate-off runs):

| set | frames / s | pose | gate off: id changes | gate on: id changes, JUMP_REJECT | locked frames |
|---|---|---|---|---|---|
| d3b_1205 "HNHL s1 cross with KR" | 1193 / 60 | tower_1210_1 | 0 | 0, 0 | 1.000 / 1.000 |
| D4 segment 4 "two people crossing" | 3617 / 181 | tower_1127_1 | 0 | 0, 0 | 1.000 / 1.000 |
| D6_reid_1128_s1b crossing | 601 / 30 | tower_1127_1 | 0 | 0, 0 | 1.000 / 1.000 |
| D6_reid_1128_s2 crossing | 600 / 30 | tower_1127_1 | 0 | 0, 0 | 1.000 / 1.000 |
| D6_reid_1128_s1 DQK query | 2400 / 120 | tower_1127_1 | 0 | 0, 0 | 1.000 / 1.000 |

(The 11-28 sets use the 11-27 pose; only the gate's range test uses it.) Static robot: these sets never change id, so they show no false rejection, not that the gate helps.

### Caveats
- **One moving run.** One true event fixed. The identity-switch rates are counts of 2-3 episodes in 90 s; not a statistic.
- The 32.2-33.6 s and 66.7 s cases are not touched by the jump gate (the first is a transfer that happens while a lone box is left; the second is the merged-box re-acquire the re-ID gate handles). The re-ID gate alone is still the better fix for those.
- The gate cannot act when the feet are cut (`YAW_ONLY`, no floor point): a transfer onto feet-cut legs is invisible to it.
- Plan criterion C3 (<= 1 switch/min) stays **NOT MET** by evidence: the combined replay is 0 long episodes in one run, but nothing has been tested closed loop.

## Task B: `--auto-pitch log|apply`

`tools.pursue_live --auto-pitch log` runs `PersonTilt` (`sentry/perception/person_tilt.py`, new class `AutoPitch`) on a **private copy** of the geometry with the pose person that matches the target box (IoU >= 0.4); the live geometry is untouched. `--auto-pitch apply` also moves the live pitch, only when all of these hold: the two person priors agreed this frame, 8 consecutive frames agreed (`[pursuit] auto_pitch_n_consecutive`), the median-filtered estimate is within +-6 deg of the registered pitch (`auto_pitch_band_deg`); the move is an EMA of 0.05 per confident frame. Roll is estimated and logged, never applied (unverified). The obstacle detector keeps its own registered pose. Default off.

New `log.csv` columns (always filled in both modes, blank when there is no estimate): `pitch_reg_deg` (pose file), `pitch_est_deg` (filtered), `pitch_frame_deg` (this frame), `pitch_disagree_deg` (stature vs trunk estimate), `pitch_run` (consecutive accepted frames), `roll_est_deg`, `pitch_used_deg` (geometry now), `pitch_conf` (0/1), `dist_reg_m` (target range from the registered pose, to compare with `dist_m`).

### Estimated pitch time series (replay, registered pitch -9.86 deg unless noted; `pitch_est_deg` statistics over frames with an estimate)
| set | robot | frames with estimate | median | p10 .. p90 | min .. max | confident frames |
|---|---|---|---|---|---|---|
| d3_1211_1 | moving | 1785 of 1789 | -9.78 | -10.20 .. -9.21 | -10.40 .. -9.01 | 741 |
| strike_1211_walk_1 | static | 1030 of 1034 | -10.14 | -10.39 .. -9.92 | -10.60 .. -9.82 | 900 |
| strike_1211_lunge_1 | static | 2510 of 2514 | -10.24 | -10.49 .. -10.11 | -11.27 .. -9.90 | 2319 |
| strike_1211_chk_2 | static | 370 of 374 | -9.75 | -10.28 .. -9.55 | -10.60 .. -9.51 | 305 |
| strike_1211_chk_4 | static | 295 of 299 | -10.34 | -10.47 .. -10.24 | -10.50 .. -10.12 | 292 |
| strike_1211_chk_1, chk_3 (desk, seated person) | - | **0** | - | - | - | 0 |
| chk_2 with its recorded stale pose (-2.02 deg) | static | 370 | -9.75 | same | same | **0** (outside the +-6 deg band) |

(The "frames with estimate" counts the filtered value, which exists once 5 frames were accepted; "confident" needs 8 in a row and the band.) Observations: on static robot sets the estimate sits 0.1-0.5 deg from the registered -9.86 (walk -0.28, lunge -0.38, chk_4 -0.48, chk_2 +0.11). The moving d3 run spreads 1.4 deg (min..max) with p10..p90 1.0 deg. D4/D6/d3b (other pose files, registered -0.9 / -9.86): d3b estimate median -10.80 (-0.94 from -9.86), D4 -0.75 to -1.06, D6 -1.08 to -1.26 (registered -0.9; the 11-28 pitch is unknown). None of these has a reference, so none says anything about **accuracy**; they show only consistency. Seated-person desk sets are rejected as in the 12-11 report.

### Effect on the target range (`--auto-pitch apply` vs the fixed pose in the same log, `dist_m` live minus `dist_reg_m`)
| set | frames | live pitch range | median live / registered range | difference median, p10..p90 |
|---|---|---|---|---|
| d3_1211_1 | 1740 | -10.31..-9.26 | 1.298 / 1.335 m | -0.014 m, -0.13..+0.20 m (max abs 0.83 m) |
| chk_2 | 374 | -10.25..-9.55 | 1.451 / 1.534 m | -0.038 m, -0.11..+0.13 m |
| chk_4 | 299 | -10.47..-9.86 | 1.678 / 1.474 m | **+0.204 m**, +0.09..+0.24 m |

By registered range on d3: below 1 m median -0.012 m; 1-2 m -0.018 m (p10..p90 -0.10..+0.20); 2-3.6 m +0.158 m (-0.29..+0.36). The effect scales with range squared, as in `live_tilt_1211.md`. The lock sequence of the d3 apply run equals the off run (7 id changes), so the correction did not alter who is locked here.

### What the Saturday ground-truth measurement must collect
Whether the +0.2 m on chk_4 is a better or a worse range cannot be said: there is no reference. The recording in `live_tilt_1211.md` "Missing reference" (tower registered as the pitch reference, robot not moving, person on tape marks measured from the lens: 1.8 m centre, 2.4 m centre, 1.8 m with 0.6 m left and right, tile multiples, person height noted; then push 0.6 m, re-register the tower and repeat 1.8 m) is exactly what answers it. Run it with `--auto-pitch log` and compare `pitch_est_deg` with the tower pitch, `dist_m`/`dist_reg_m` with the tape. Until then the flag stays `log`.

## Commands
```
python -m tools.pursue_live --label X --camera-pose <pose.json> --replay <folder of frames> --search --no-obstacles --evade --evade-pose --out <scratch> [--jump-gate] [--reid-gate --reid-similarity 0.6] [--auto-pitch log|apply]
python reports/DoanQuocKien/week-10/scripts/make_segment_replay_1212.py <data folder> "<segment label>" <out folder>   # D3b/D4/D6 segment folders
python reports/DoanQuocKien/week-10/scripts/track_eval_1212.py <log.csv> ...                                    # lock changes, pitch and range statistics
```
Files: `tools/pursue_live.py` (`Pursuit._jump_check`, `--jump-gate`, `--auto-pitch`, new COLS), `sentry/perception/person_tilt.py` (`AutoPitch`), `config.toml [pursuit]` (`jump_gate*`, `auto_pitch_*`), `tests/test_pursue_jump_pitch.py`.
