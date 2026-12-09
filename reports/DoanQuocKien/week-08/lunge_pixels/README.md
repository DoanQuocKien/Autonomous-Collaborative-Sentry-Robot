# Lunge detection on pixels (2026-11-28)
Question: can a small CNN on 10-frame grey crops (48x48, box = 1.4 x pose bbox, last frame + 9 differences) catch lunges that keypoint methods and the area rule miss, from the one low camera?
Method: D4 labels, 15 folds = every pair of the 6 lunge sets held out (4 sets train, 2 validate), held-out walking negatives (segments in `D4/pose-neg`), 2 seeds (`cnn_res_s0/1.json`), then `scripts/cnn_report.py` (threshold chosen on the held-out data = favourable to the method; K = consecutive clips above threshold, 0.1 s per clip).
Scripts: `cnn_prep.py` -> `cnn_cv.py <seed>` -> `cnn_report.py 0 1` (K env var); `cv_all.py` / `cv_h4d.py` are the keypoint baselines (cv_h4d adds Harmony4D, see `../harmony4d/`). They import `lunge_methods.py` and expect the scratchpad layout; paths inside are absolute.

| Method | Lunges caught (of 240 held-out, 2 seeds) | False triggers / 5 min |
|---|---|---|
| Keypoint features, leave-two-out | 21 % | 20 |
| CNN, thr 0.9 | 89 % | 19.7 |
| CNN, thr 0.999 | 52 % | 5.3 |
| CNN, thr 0.9, K=3 | 78 % | 9.5 |
| CNN, thr 0.999, K=3 | 31 % | 2.5 |

No setting meets recall >= 90 % with <= 1 false trigger per 5 min. Limits: one lunger (HNHL), one room, about 5 min of walking negatives; fresh >= 15 min walking (Sat 11-28) is the real test. Decision 2026-11-28: no extra sensor (course is computer vision); report the limit honestly, evade override + the 1.2 m standoff hold are the defence.
