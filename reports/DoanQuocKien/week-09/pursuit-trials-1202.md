# Pursuit trials, 2026-12-02

Live pursuit trials are stopped for today. The best full 60 s live run reached 23.5 % in band against the 80 % target.

## 1. Setup

- Date: 2026-12-02. Classroom floor. New JetBot.
- Camera pose: from the ESP32 tower registration, `calib/camera_pose_tower_1202_1.json`. Pitch -2.02 deg. Camera height H 0.100 m. Roll not measured (stored 0.0).
- Command: `tools.pursue_live --camera-pose calib/camera_pose_tower_1202_1.json --seconds 60 --no-obstacles --search --lost-end-s 30`.
- Speed cap on the robot: 0.3 (`max_speed_cap` in the summary config).
- E-stop armed. R1 held.
- Target: one person walking in a narrow room.
- Battery: 11.92 V to 12.23 V across the runs. Above the 11.1 V limit.

## 2. Runs

Band is 1.2 m +/- 0.2 m. Centred means bbox centre within 10 % of the frame width. Shares are of the full run span unless the column says tracked.

| Run | Length | Tracked share | In band, share of run | In band, share of tracked | Centred, share of run | Hold events (stationary at, moving at) | Reacquires | End reason |
|---|---|---|---|---|---|---|---|---|
| live_1202_1_1 (partial; summary does not record `--search`) | 29.7 s | 83.1 % | 56.6 % | 68.7 % | 77.4 % | none | 0 | target lost for 5.0 s |
| live_1202_2_1 (full) | 60.1 s | 80.1 % | 20.7 % | 26.0 % | 64.2 % | 11.53 s, 13.03 s | 5 | time limit |
| live_1202_3_1 (partial) | 40.4 s | 99.0 % | 36.9 % | 37.7 % | 89.0 % | 7.27 s, 12.41 s | 1 | R1 released |
| live_1202_3_2 (full) | 60.1 s | 99.7 % | 23.5 % | 23.9 % | 92.9 % | 21.88 s, 22.00 s | 7 | time limit |
| ui_dry_1202_3 (dry run, no motor commands) | 60.1 s | 100.0 % | 90.0 % | 99.2 % | 88.4 % | 2.22 s, 13.80 s and 25.58 s, 26.16 s | 0 | time limit |

- Acceptance target: in band at least 80 % over 60 s. No run met it.
- Earlier runs on the old robot: 9.4 % (11-16) and 18.1 % (11-20).
- The dry run has no motor commands. Its in-band share shows where the person stood, not robot control.

## 3. Findings

**Measured (from the five summary files)**

- Tracking and centring are good. Run 3_2: tracked 99.7 %, centred 92.9 %.
- In band is low. Run 3_2: 23.5 % of the run, 23.9 % of tracked time.
- The hold rule is set to speed below 0.1 m/s for more than 2.0 s, with a 0.5 s window. In the dry run a hold started at 2.22 s. In run 3_2 the only hold ran from 21.88 s to 22.00 s. No hold event falls in the 35-42 s stop step.
- Run 3_2 ended at the time limit with 7 reacquires.

**Measured (computed from the per-frame `log.csv` files, not in the summary files)**

- Run 3_2 distance split, share of frames: 37 % nearer than 1.0 m, 24 % in band, 38 % further than 1.4 m. Run 2_1: 14 %, 21 %, 44 % (the rest had no distance).
- Run 3_2 command split: 37 % reverse, 36 % forward, 27 % zero. Run 2_1: 12 % reverse, 41 % forward, 47 % zero.
- Target ground speed, regression over a 0.5 s window on the dry run `ui_dry_1202_3` (robot not moving, so no compensation needed): median 0.02 m/s in 0-10 s (100 % of frames below 0.1 m/s), 0.137 m/s in 10-35 s, 0.148 m/s in 35-42 s (33 % below 0.1, longest continuous stretch below 0.1: 0.0 s), 0.188 m/s in 42-60 s. The person was not still in the stop step of the dry run.
- Not computed for the live runs: the robot moves there, so the speed needs the robot pose.

**Code facts (read from `sentry/nav/controllers.py` and `sentry/nav/hold_detector.py` on 2026-12-02)**

- `PursuitController` in `sentry/nav/controllers.py` outputs 0 inside the band. Outside it, the output is at least +0.45 forward or exactly -0.45 reverse. The config values `v_min_forward` 0.45 and `v_min_reverse` -0.45 match this. With the 0.3 cap, the controller has one slow speed in each direction.

**Hypotheses (not proven)**

- At the minimum command, the robot moves slower than a slow walk. The old robot's calibration gives about 0.06 m/s at an effective command of 0.135. The new robot's speed is not measured.

**Limits**

- The room is too narrow for a straight walk longer than a few metres.
- The person changed pace and stopped so the robot could catch up.
- Control packets were unsigned (no `data/control.key`).
- The image has a pink colour cast. Its effect is unknown.
- One person only.

## 4. Decision

- Live pursuit trials stop for 2026-12-02.
- Next: measure the new robot's real speed on a straight run of about 3 m (tape forward test, plan row C5) in a wider space.
- Then consider a command that grows with distance, kept within the 0.3 cap. It is tested by replay and a unit test before any live run.
- The G3 decision is on Sunday 2026-12-06. The in-band result is 23.5 % against the 80 % target.

## 5. Evidence (local only, gitignored, not committed)

- `data/pursuit/live_1202_1_1/`
- `data/pursuit/live_1202_2_1/`
- `data/pursuit/live_1202_3_1/`
- `data/pursuit/live_1202_3_2/`
- `data/pursuit/ui_dry_1202_3/`

## Straight 3 m dead-reckoning protocol, new robot (2026-12-02, stopped)

Runs `data/dr_path/c5_1202_s1` (1.2 m model drive, 4.3 s, v=0.7) and `c5_1202_s2` (3.0 m at expect-scale 0.9, 11.8 s commanded). Board marker 0 at 3.735 m, centre 0.207 m (page bottom on the floor), `data/dr_anchors_1202.csv`. Open loop, battery 11.40 and 11.38 V.

Measured (marker range and pose from the saved frames, no tape; marker range at 2-4 m has a per-frame spread of about 0.06 m):
- Forward speed: range falls at 0.25 m/s (bootstrap 5-95 %: 0.23-0.27) in both runs, about 0.90 of the old-robot wheel model (0.279 m/s).
- Veer: both runs turn left. The marker-derived heading was about 27 deg after about 1 m (run 1) and about 50 deg after about 1.6 m of range change (run 2, last frame with the marker); the lateral estimate scatters by 0.3 m, so only the heading trend is used. Order of magnitude 0.5 rad/m, to be confirmed.
- Run 2: the marker left the view after about 7 s; the operator released R1 by hand because the robot had drifted too far to the left (last frames show the wall at the lens). The command log still shows 11.8 s because the laptop kept sending after the release.

Not measured: end error against the 15 cm / 40 cm thresholds (no tape reading, run 2 ended at the wall). The open-loop result is not an acceptance run.

Decision (DQK, 2026-12-02): the straight 3 m protocol gives nothing more to work with and is stopped. The earlier result (2026-10-24, old robot: 14.5 cm closed loop, 98 cm open loop) stays the recorded figure. The speed (0.25 m/s) and the left veer are inputs for the distance-scaled pursuit command and for the closed-loop steering; the waypoint follower waits for the coverage planner.

## r_det, single-person session and offline impostor check (2026-12-02)

Valid run: `data/rdet/r2_1` (gallery 240 vectors from the 12 s turn at 1.2 m; marks 1.2-4.8 m on tape, 8 s holds, robot still). Similarity of the largest person to the gallery, median / 10th percentile: 1.2 m 0.98/0.97, 1.8 m 0.94/0.94, 2.4 m 0.93/0.92, 3.0 m 0.89/0.88, 3.6 m 0.85/0.84, 4.2 m 0.85/0.82, 4.8 m 0.81/0.79; the person detector found him in every scored frame. Run `r1_1` is invalid (the 4.2 m mark was walked through to 1.2 m) and has no frames.

Threshold correction: the session tool first used 0.45, which is the FACE threshold (`[thresholds] whitelist_cosine`). OSNet has no fixed threshold; it is calibrated against impostors (`tools/evaluate_reid.py`, FAR <= 1 %). Offline check with the 12-02 gallery against the D7 walks of 11-28 (other day, queries every 2nd frame): DQK median 0.81-0.85, 10th percentile 0.75-0.80; KR (impostor) median 0.59-0.61, 90th percentile 0.63-0.64, maximum 0.69. At 0.45 every KR frame would match (FAR 100 %); a threshold in 0.70-0.75 separates the two with a margin of about 0.06 (one impostor, three walks; not a calibration). The tool default is now 0.70, provisional. With 0.70 or 0.75 the single-person r_det of `r2_1` is still the farthest mark (4.8 m), so the distance limit lies beyond the tape: the impostor risk, not the self-match, is what sets the usable radius. `config.toml` `detection_radius_m` is not changed (placeholder 3.0 m).

Still open: the 3-person run with HNHL and KR at the same marks (impostor similarity against distance, cross-day gallery), then the lock threshold from `tools.evaluate_reid`.

## 1-D pursuit simulation of the C7 protocol (hypothesis, 2026-12-02)

Script `sim1d_pursuit.py` (run from the repo root with `PYTHONPATH=.`; seeds 0-19). It drives `PursuitController` with the pursue_live dead band (median of 5 ranges inside 1.2 +/- 0.2 m: stand still), the wheel model x 0.90, range noise 0.12 m, 0.15 s latency, the 60 s protocol (10 s still, 25 s walk away, 7 s still, 18 s walk). No yaw, no hold detector, guessed noise and latency, scale from two runs: a design hint, not evidence.

Why the controller is slow: `kp_distance` 0.8 gives v = 0.8 x error, which is below the 0.45 forward minimum for any error under 0.56 m, so the robot almost always drives at the minimum, 0.159 m/s on the old-robot wheel model (about 0.14 m/s here). `v_max` 0.55 is 0.21 m/s (0.19 here); the speed cap of 0.3 m/s is reached at v about 0.80.

In-band fraction of 60 s (mean of 20 seeds) against the speed of the person when walking:

| person m/s | now (kp 0.8, v_max 0.55) | kp 1.5, 0.55 | kp 2.0, 0.70 | kp 3.0, 0.70 | kp 3.0, 0.80 |
|---|---|---|---|---|---|
| 0.10 | 0.32 | 0.35 | 0.49 | 0.58 | 0.67 |
| 0.15 | 0.25 | 0.30 | 0.31 | 0.35 | 0.42 |
| 0.20 | 0.19 | 0.24 | 0.30 | 0.30 | 0.31 |
| 0.25 | 0.18 | 0.18 | 0.27 | 0.28 | 0.30 |
| 0.35 | 0.18 | 0.18 | 0.18 | 0.18 | 0.21 |

The current setting reproduces the measured 0.235 (run `live_1202_3_2`) at about 0.15 m/s (0.25 simulated), one data point only. Reading: a higher gain and `v_max` raise the in-band time at slow walking speeds, but nothing reaches 80 % once the person walks faster than about 0.1 m/s with the 0.3 m/s cap; the +/-0.2 m band and the cap are what limit it, not only the gains. Options for G3 (decision for the team, not taken here): state the acceptance walking speed (the plan does not give one), raise the gain and `v_max` within the existing 0.3 m/s cap and re-run the live trial with that stated speed, or report the measured limit. The speed cap itself is a safety decision (plan section 3) and is not changed here.

## Stuck detector on the wall-contact frames (2026-12-02)

`stuck_on_dr_path.py` runs `MotionGauge`/`StuckDetector` (noise 1.85, margin 0.8, so stuck below 2.65) over the 93 frames of `data/dr_path/c5_1202_s2` with the logged commands. The score stays at 3.6-12.5 while the robot drives toward the wall (it falls from about 6 to about 3.6-4.0 over the last 3 s as a blank wall fills the view) and rises to 17.9 in the last frame (the operator's hand). Nothing is flagged: the robot was released before it pressed into the wall, so this is NOT a test of a real hug. It does show that a plain wall at close range lowers the score to about 3.6, 1.0 above the threshold: the false-stuck margin on a blank wall is about 1.0 on this camera. The real-hug test is still open.
