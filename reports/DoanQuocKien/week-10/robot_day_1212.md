# Robot day 2026-12-12 (DQK, solo classroom session)

Evidence files are in `robot_day_1212/` (summaries, per-frame handshake and run logs; no video frames, no faces). Raw frames stay in the gitignored `data/` folders named below.

## 1. Find-door -> STANDBY (plan C8): acceptance met, 4 of 5 runs

Set-up: Sentry on the 3.24 m mark, `tools.deploy_live --find-door --handshake data/handshake/class_door_front --handshake-from-robot --tower-place --wait 120`, R1 held the whole run, no obstacle check (no `--camera-pose`; the floor was cleared by the operator). The Tower (ESP32) was detached and reattached at a different angle every run. The handshake reference is the Sentry's own fisheye frame at the stand-off, rendered as the Tower's flat, narrow view (`sentry/perception/virtual_view.py`, horizontal FOV 35 deg, +20 deg up-tilt) with an XFeat inlier floor of 60.

| Run | Folder (`data/deploy/`) | `--aim-deg` | Result | Stop reading (detector) | Handshake verified | Tape at the end (after the retract) |
|---|---|---|---|---|---|---|
| 1 | `fd_1212_e_1` | 0 | STANDBY, 44.6 s | 2.25 m, +5.4 deg | 40.3 s, max 83 inliers | not taken |
| 2 | `fd_1212_f_1` | 0 | STANDBY, 42.3 s | 2.15 m, +5.0 deg | 38.0 s, max 85 | 2.54 m, 13 deg left |
| 3 | `fd_1212_g_1` | +8 (wrong sign) | time limit 122 s, no STANDBY | 2.17 m, +10.3 deg | 69 of 664 Tower frames in view, max 79, never held | 2.11 m (at the stop), 16.3 deg left |
| 4 | `fd_1212_h_1` | -7 | STANDBY, 42.6 s | 2.17 m, -10.9 deg | 38.3 s, max 89 | 2.53 m, 3 deg |
| 5 | `fd_1212_j_1` | -7 | STANDBY, 63.9 s | 2.23 m, -9.6 deg | 59.6 s, median 65, max 105 | 2.61 m, 7 deg |

- Discarded: `fd_1212_i_1` (R1 released at 27.2 s, before the Tower was placed; no handshake attempted; deleted at the operator's request). Earlier runs the same day (`a_1`, `a_2`: false obstacle stops with the obstacle check on; `b_1`, `d_1`: R1 released after the stand-off; `c_1`: time limit with the old oblique references) are before the fixes and are not counted.
- Why the old references failed: the stored `class_door_low2` frames show the door from an oblique angle, but find-door stops centred on the door (frontal view), so XFeat found 7-11 inliers against a threshold of 27.
- Detector offset: the detector centres on its inlier centroid, which reads the door 6-8 deg less to the left than the visual centre (run 2: detector +5.0 vs tape 13; run 3: +10.3 vs 16.3). `--aim-deg -7` (new flag) fixed that: the pointing error went from 13 and 16.3 deg to 3 and 7 deg. Run 3 used +8 by my sign error and made it worse.
- Range: detector 2.15-2.25 m at the stop; the one tape taken at the stop (run 3) was 2.11 m against 2.17 m. The other tapes were taken after the back-off and are not stop-accuracy numbers.
- Run 3 failure: not explained. The two Tower frames looked at showed the door filling the frame and cropped at the left. On the saved Tower frames, turning the reference toward the detected bearing or rolling the Tower frames by +-4 deg did not recover the match (best 13 % of frames at 60 inliers or more; rolling by +-8 deg 0-5 %).
- Door range check earlier in the day (4 tape marks, one Sentry placement): tape 3.24 m -> median 2.85 m (13 samples), tape 2.64 m -> 2.48 m; `ref_range_m` stays 1.96.

## 2. `e` pulse check on the floor (plan C12)

`tools.pursue_live --evade-only` with the keypress `e`, run in its own console window (the key is read from the console; a background shell cannot receive it). Command logged: v = -1.0, omega = +0.8 for 7-8 frames (0.30-0.40 s).

| Pulse | Folder (`data/pursuit/`) | Heading | Front-centre move |
|---|---|---|---|
| 1 | `e_1212_2` | 45 deg to the right | 0.14 m back |
| 2 | `e_1212_3` | 45 deg to the right | 0.13 m back |
| 11-28 floor record | `week-08/evasion_floor_1128` | 72-90 deg to the right | 11-14.5 cm |

Distance and direction match the 11-28 record; the heading is about half. Cause not found (wheel power or battery 11.5-11.7 V, floor, or this robot against the 11-28 pulse are candidates). `e_1212_1` is an invalid run (stopped by the harness: no console key). Whether 45 deg is enough to dodge a lunge is untested.

## 3. Hug test (plan C6): the stuck detector misses a head-on push into the padded wall

`tools.explore_live --floor glossy --camera-pose calib/camera_pose_tower_1212_1.json --box 3 --seconds 60`, wall about 1.27 m ahead. The wall is hard but padded to protect the camera (textured fabric filling the image). Three trials, R1 held.

| Trial | Folder (`data/explore/`) | Head-on push | Stuck declared |
|---|---|---|---|
| 1 | `hug_1212_1` (window closed before the log was written; frames and console output only) | about 7 s onward, not recovered when R1 was released at 12.4 s | no |
| 2 | `hug_1212_2` | 8-14.4 s, wheels spinning (dead reckoning ran to the 3 m box edge) | no during the push; once at 58.5 s (side contact, blank view, score 1.6) |
| 3 | `hug_1212_3` (operator: 1 collision) | about 6-14.4 s | once at 52.0 s |

Image-motion score: free driving median 3.58 (range 2.6-7.0), head-on push median 5.55 (trial 2) and 3.99 (trial 3), threshold noise 1.06 + margin 0.8 = 1.86. The score does not separate pushing from driving, so a larger margin would cause false stucks. Hypothesis (unproven): the pushed wall flexes and keeps the picture moving. In trial 2 the Sentry also ran along the wall for about 20 s in a skewed pose ("almost hugging", operator); it was moving, so not stuck.

## 4. C9 exploration with repulsion: could not start on this floor

`explore_live` aborted twice at the start check ("an obstacle is within 0.80 m"). Nothing was within 0.8 m. `robot_day_1212/boxcheck_1212.py` (one frame through the obstacle detector) showed the cause:
- The detector gives every chair on this glossy floor `reflection_unresolved` (no distance).
- `Explorer.blocking` treats a distance-less box whose bottom reaches below 55 % of the image height as "may be very close". Chair feet at any range are below that line (the far wall base is at about y = 285 of 480), so any visible chair blocks the start and the run.
- Chairs at 1.2 m: tight, correct boxes; the left chair was labelled suitcase (class 28, 0.39); the right chair was not detected. With the Sentry turned 180 deg the only blocker was a chair 2.2 m or more away with the operator sitting on it.
- `--floor matte` gave that chair a distance of 1.65 m (operator: at least 2.2 m), so matte distances are wrong here and are not an option.
- Result: the 5 x 3-min repulsion protocol is not run (NOT MET, limit). Needs a floor where chair distances resolve or a change to the unresolved rule. Tape file for the planned chairs: `robot_day_1212/chairs_tape_1212.csv`.

## 5. Strike recording: stopped by decision (DQK)

The offline study (`strike_rule_1211.md`) already shows no rule variant meets the row on held-out data; solo recording could give about 14 lunges and 10 min of walking against the required 35 and 18.5 min, so more data would not change the conclusion. Strike detection stays NOT MET; a better model or algorithm is the open item.

## 6. Robot state at the end

Battery 11.38 V (charge before the next session; live tools refuse below 11.4 V), power mode 5 W, clean `sudo shutdown -h now`. Files changed on the robot today: its own run logs under `/home/jetbot/sentry/` only (`bootlog*.log`, `robot_udp.log`, `camera_pub.log`, `estop.log`, e-stop markers); nothing installed.
