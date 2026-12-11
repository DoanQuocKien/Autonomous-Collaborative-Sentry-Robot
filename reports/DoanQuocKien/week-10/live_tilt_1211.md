# Live camera pitch without a marker page (2026-12-11)

**Problem.** The 160 deg fisheye sits 0.100 m above the floor. The pitch changes every time the robot moves or is put down, and `CameraGeometry.ground_point` uses a saved pose file. With a camera this low, a small pitch error gives a large range error (exact numbers, `H / tan(atan(H/d) - e)`):

| true range | 0.3 deg pitch error | 1.0 deg pitch error |
|---|---|---|
| 1.2 m | +0.08 / -0.07 m | +0.32 m |
| 1.8 m | +0.19 / -0.16 m | +0.83 m |
| 2.4 m | +0.35 / -0.27 m | +1.73 m |

To keep the floor range within about 10 % out to 2 m, the pitch must be right to about **0.3 deg**. The camera is also rolled (see below), and the roll matters off-centre.

**Recommendation.** Build **(b) person-based pitch**: the prototype is `sentry/perception/person_tilt.py`, tested in `tests/test_person_tilt.py`. When the ESP32 tower is in front, use **(d) tower re-registration** as the absolute anchor, since that code already exists. Drop (a), (c) and (e) as live pitch sources. The prototype is **not wired** into `tools/pursue_live.py` or `tools/explore_live.py`: its accuracy is shown only on static sets, the robot-moving set has no reference, and the 2 deg roll is unverified. The wiring and the measurement that would close these gaps are under "Next".

## What the saved data can and cannot verify

| set | reference | strength |
|---|---|---|
| `data/furniture/person_{A,B,C}_{1p2,1p8,2p4}_1111` (9 x 12 frames, static robot, glossy tile) | pitch -4.11 deg from the ArUco page in the same session (`calib/camera_pose_self_1111_3.json`, spread 0.05 deg); tape 1.2 / 1.8 / 2.4 m from the robot **front** (lens offset not measured) | **Strong for pitch** (independent marker, same spot). Weak for range (tape reference point not known). Only the old robot; all three people stand near the image centre (\|x\| < 0.08), so roll is not tested. |
| `data/motion_check/class_*`, `deploy/t2_1114_*`, `t2_1116_1`, `finddoor_dry2_1`, `tower_rehearsal_1` | per-frame position-based pitch from the 150 mm boards (ids 0-2) or tower faces (10-13) in view, up to 2.5 m | **Strong per frame, including while driving** (spread within a static set 0.07 deg). No standing person in front, so these sets test (a) and (c) only. |
| `calib/camera_pose_tower_1120_{1,2}` vs `data/tower_runs/camera_pose_self_1120_{1..5}` | same session, tower vs 150 mm board | Tower -11.67 / -11.29 vs board -11.25..-11.49: they agree within **0.2-0.4 deg**. This is the evidence for (d). |
| `pursuit/strike_1211_chk_2`, `chk_4` (HNHL, same stance) | none for pitch. Tower -9.86 deg was registered on **12-10**. HNHL's "about 1.8 m" is not referenced to the lens or the front. | Weak: checks consistency only. |
| `strike_1211_walk_1`, `lunge_1` (static robot) | none | Robot static and bearings spread, so these show the roll. |
| `d3_1211_1` (robot moving) | none | Stress set only: availability and stability, no accuracy. |
| `strike_1211_chk_1`, `chk_3` | none | The robot is on a desk and a seated person is in view: a negative control. |

## Comparison (measured on saved frames, laptop RTX 4050)

| candidate | needs | accuracy measured here | glossy floor / failure modes | run-time cost |
|---|---|---|---|---|
| **(b) person: stature + trunk priors, feet contact** | a standing person with the whole body in the frame (in practice about 1.5 m and farther); YOLOv8n-pose; a calibrated feet-row offset | **1111 vs the ArUco page: 7 of 9 sets give an estimate, per-set error -0.18..+0.50 deg, median \|err\| 0.16, RMS 0.23 deg** (offset 3.5 px). The 1.2 m sets give no estimate because the head is cut off. 12-11: chk_2 and chk_4 (same stance, stale and fresh pose files) agree at -9.6 / -10.3 deg. The seated-person desk sets give **0 accepted** frames. | Not floor-dependent: the feet contact is the box bottom, and reflections of the person are below the feet and outside the box. Fails for a seated, bending or lunging person (the two priors disagree, so the frame is rejected) and when the head or feet are cut off. Systematic error comes from the person's true height vs the priors (about +/- 4-6 %) and from the feet-row offset (**1 px = 0.13-0.19 deg**; 0 px instead of 3.5 px moves every set by -0.6 deg). | 0.25 ms per update (median), up to 4.5 ms on a roll refit, plus YOLOv8n-pose at 9.1 ms per frame median (already running with `--range-source trunk`) |
| **(d) tower ArUco re-registration** | tower at 0.3-0.6 m in view (it already is at every placement: `PlacementGate` 0.2-0.3 m) | Four faces agree within 0.13-0.61 deg (spread). The tower matched the board within 0.2-0.4 deg on 11-20. Static `finddoor_dry2_1`: p10-p90 0.07 deg. | Robust: the markers are matte and close. Gives one value per placement only; the pitch after the next move is unknown. | under 5 ms per frame (marker detection) |
| (a) vanishing line (LSD segments, horizontal VPs on one row, roll 0) | lines of walls, baseboards and tile seams | Against the per-frame boards: median \|err\| **0.5-0.9 deg** in the good sets (t2_1116_1, class_1, finddoor_dry2_1), **1.6-27 deg** in the others (chairs and furniture lines, few seams). Only 0-48 % of frames are within 0.5 deg. | Glossy reflections of horizontal edges still vanish on the horizon (harmless). Vertical reflections and chair legs add false intersections. With roll not zero, the VPs left and right of centre sit on different rows. | 10-33 ms per frame (CPU) |
| learned single-image calibration (GeoCalib, ECCV 2024; Perspective Fields, CVPR 2023) | a network | Not run here. Published: pitch within 1 deg on only about half of the images (GeoCalib pitch AUC@1 deg = 55 on LaMAR, 32 on MegaDepth). | Trained on ordinary eye-level photos; our 10 cm, upward-looking fisheye view is far outside that. | heavy |
| (c) ground-plane homography from optical flow while driving | floor texture, frame-to-frame motion | A quick probe (LK tracks below the horizon, RANSAC homography, `decomposeHomographyMat`) against the boards on `class_1123c` / `1123d`: **\|err\| median 21-28 deg, 0 % within 1 deg**. The probe was not checked on synthetic data, so this shows it "not working yet", not "impossible". | 45-130 forward-backward-consistent floor corners per frame, but many are reflections (mirror-image points are not on the floor plane, which breaks the homography) or people's legs. Pitch rocks while accelerating, which is exactly when flow is available. Speed is not needed (the plane normal is scale-free). | about 5-10 ms |
| (e) floor texture / edge statistics | - | Not built: texture statistics carry no metric angle. At best they flag a change in the floor ("re-register now"), which (b) and (d) already detect. | Glare and reflections dominate the statistics on the glossy tile. | - |

### Person-based results in detail (`data/person_tilt_eval_1211.json`)
Per frame, the largest YOLOv8n-pose person, roll 0, feet-row offset 3.5 px, median per set:

| 2026-11-11 set | A (DQK) | B (HNHL) | C (KR) |
|---|---|---|---|
| 1.2 m | head cut: none | -4.29 (1 frame) | head cut: none |
| 1.8 m | -4.27 | -3.96 | **-4.11** |
| 2.4 m | -4.04 | -3.89 | -3.62 |

The reference is -4.11. Within a set, frames vary by under 0.1 deg (p10-p90). The bias depends on the person (C reads 0.5 deg high at 2.4 m), which is the height-prior limit. Effect of the feet-row offset on the median over the 7 sets: 0 px gives -0.57 deg, 2 px -0.23, 3.5 px +0.02, 5 px +0.28. The 3.5 px value comes from the 11-07 bare-feet measurement (2.5-6 px), not from a fit to this data.

12-11 (filter `PersonTilt`, starting from the run's pose file):

| run | start pitch | final pitch / roll | accepted | range read at that pitch |
|---|---|---|---|---|
| chk_2 (stale pose file) | -2.02 | **-9.61 / +3.1** (bearings -0.36..+0.34) | 326 of 374 | 1.93 m |
| chk_4 | -9.86 | -10.34 / 0 (bearings 0.11..0.24: no roll fit) | 299 of 299 | 2.04 m |
| walk_1 (static robot) | -9.86 | -9.83 / +1.7 | 493 | - |
| lunge_1 (static robot) | -9.86 | -10.27 / 0 (bearings 0.01..0.34: no roll fit) | 406 | - |
| d3_1211_1 (robot moving) | -9.86 | -9.97 / +2.6; filter value p10-p90 -10.26..-9.50 | 271 of 448 frames (61 %) | - |
| chk_1, chk_3 (on the desk, seated person) | - | unchanged | **0** | - |

- **The 0.49 m reading on 12-11 came from a stale pose file.** chk_2 and chk_4 show the same stance; the person method gives -9.6 / -10.3 deg for the two runs. The real pitch was about -10 deg in both runs, not -2.02.
- **Roll is about +2 to +3 deg, unverified.** With roll 0 the per-frame pitch falls with the image column x (slope -1.9 deg per unit x in walk_1, -2.3 in chk_2, -2.4 in d3). In synthetic data a +2 deg roll gives -1.9 deg per unit x, so the slope matches about +2 deg of roll, in the sign convention of `ground_point`. The filter's fits are +1.7 (walk_1), +3.1 (chk_2) and +2.6 (d3, robot moving). The 11-20 board poses measured roll -2.5..+1.9 deg (noisy). Without a reference this could also be a lens or calibration effect off-centre. At x = 0.5 (about 27 deg bearing) it is worth 1 deg of pitch.
- **HNHL's "1.8 m"**: the tower pose -9.86 with the 3.5 px offset gives 1.73 m. The person method gives 2.04 m (chk_4). The pursuit log gave 1.47 m because it used offset 0. The 0.3 m gap equals 0.4-0.5 deg, inside the person method's worst set error, and the "1.8 m" was not measured from a defined point. This cannot be settled from the saved data.
- Robot moving (d3): estimates are available in 61 % of frames. The filtered value moves within about 0.8 deg (p10-p90) as the robot changes spot; on the static chk_4 the band is 0.23 deg. Whether that motion is real tilt or noise is unknown (no reference).

## Expected accuracy if built
- Static robot, a standing adult at 1.5-2.5 m near the image centre: **about 0.25 deg RMS**, worst 0.5 deg (measured, 7 sets, 3 people). Floor range at 1.2 / 1.8 / 2.4 m is then good to about +/- 0.07 / 0.16 / 0.3 m (RMS case).
- Only with the feet-row offset calibrated: each px of error adds 0.13-0.19 deg.
- Off-centre bearings need the roll: about 1 deg error at x = 0.5 if roll is ignored (12-11 data).
- No person in view (exploration): the last value is kept. Use (d) at every tower placement as the anchor.
- For pursuit itself, the range to the target can come from the trunk length (`--range-source trunk`), which depends on pitch only through a cosine term. The live pitch matters most for the obstacle and map floor points and for the foot-row range.

## Missing reference and the smallest measurement for the next robot session (about 10 minutes, robot not moving, wheels on the floor)
1. Register the tower (sentry_ui key T) as usual. This is the pitch reference.
2. Without moving the robot, record about 3 s (`tools.pursue_live --dry-run`, frames saved) of **one person standing on tape marks measured from the lens**: 1.8 m centre, 2.4 m centre, 1.8 m with 0.6 m left, 1.8 m with 0.6 m right (tile multiples). Note the person's height.
3. Push the robot 0.6 m forward by hand, register the tower again, and repeat the 1.8 m centre mark.

These recordings give, against the tower, the person method's pitch error, the feet-row offset (range vs tape), the roll (left vs right marks), and how much the pitch changes after one move. That is everything the saved data cannot answer.

## Next (not done)
Wire `PersonTilt` behind a flag (`--live-tilt person`) in `pursue_live` and `explore_live`: feed it the pose model's box and keypoints of the tracked target, log `pitch_deg` and `roll_deg` per row, and keep the pose-file value as the start. Apply the estimates only after step 2 above confirms the method.

## Files
- `sentry/perception/person_tilt.py`: `person_pitch` (one frame) and `PersonTilt` (median filter, roll from the bearing slope).
- `tests/test_person_tilt.py`: synthetic person recovered at 1.5-3 m within 0.1 deg; seated person rejected; stale start pitch and a +2 deg roll recovered.
- `reports/DoanQuocKien/week-10/scripts/person_tilt_eval.py` produces `data/person_tilt_eval_1211.json`. `scripts/vp_horizon_eval.py` produces `data/vp_horizon_eval_1211.json`. Frames stay local (faces).

Sources: Veicht et al., GeoCalib, ECCV 2024 (arXiv 2409.06704; github.com/cvg/GeoCalib, AUC table); Jin et al., Perspective Fields, CVPR 2023; Fei et al., Single View Physical Distance Estimation using Human Pose, ICCV 2021 (camera calibration from human keypoints); Zhai et al., CVPR 2016 and Simon et al., 2018 (a-contrario horizon-first VP detection) for vanishing-line horizons; Arróspide et al., homography-based ground plane detection from an on-board camera (oa.upm.es/10759) for the ground-plane homography.
