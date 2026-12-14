# D3 following run 2026-12-10 (HNHL target, KR distractor), 90 s, robot following

Raw run: `data/pursuit/d3_1211_1` (local only: frames show faces; `lock_check.jpg` there is a montage of the lock at 8 moments).
Here: `summary.json` and `log.csv` (no images). Pose `calib/camera_pose_tower_1210_1.json` (pitch -9.86 deg), `--floor glossy --search`, no strikes, unsigned control packets (no `data/control.key`).
Sequence (tools.trial_ui protocol d3): 0-20 s HNHL walks away; 20-40 s KR crosses twice; 40-60 s HNHL stops 3 s; 60-80 s side by side; 80-90 s KR leaves and returns.
Result (frames checked by eye against polo vs jacket): lock on HNHL 0-66 s incl. both crossings; on KR from 66.7 s (side by side); back on HNHL at 72.26 s (found afterwards by the replay, `d3_lock_1211.md`; 4 identity switches in 90 s live, a second wrong lock at 39.4-39.9 s). Tracker ids fragment (13 ids). 1 wrong lock + 1 recovery in 90 s. The room was tight, which may have affected the side-by-side phase (not tested).
