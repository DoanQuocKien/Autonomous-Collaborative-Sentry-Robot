# Door face verification: why 0.835 and what moves it (agent F, 2026-12-14)

Numbers and code only (no images). Code: `tools/ident_f_*.py`, test `tests/test_ident_f_aug.py`. Raw results: `step1_decomposition.json`, `results_grid.json` (45 variants), `results_final.json`, `results_entry_margin.json`, `results_whitelist.json`. Caches (crops, embeddings) are in the session scratch dir, not in the repo. Seed 1214.

## Protocol
- Probes: the 807 ESP32 frames of the 12-05 "<NAME> s1 door" walk-ins (3 entries). Gallery source: 11-14 session only (5 evenly spaced 1.8 m straight frames per person, as `face_crossday.py`), or all real 11-14 frames for a ceiling row.
- Selection and thresholds: 2-fold cross-fit over 24-frame blocks (even blocks = DEV supply every threshold and the variant choice, odd blocks scored; then swapped). tau = max impostor score on DEV frames (p against gallery q != p). Nothing is tuned on scored frames. The dev ranking (fold 0) picks `ir50 plain5+aug` (dev 0.965, held-out 0.980), the same variant as B2 below.
- FAR also on 26 000 public strangers (LFW + CFP-FP, none from the team). Counts and Wilson / cluster-bootstrap (24-frame blocks) CIs are in the json; frames inside a walk-in are strongly correlated, so CIs are optimistic.

## 1. Failure decomposition (diagnostic, deployed buffalo_s, thr 0.38, 807 frames)
| bucket | frames | share |
|---|---|---|
| accepted | 674 | 83.5 % |
| detector miss | 92 | 11.4 % |
| embedding miss (face found, genuine score < 0.38) | 41 | 5.1 % |

- **All 92 detector misses are the first 0.9-3.6 s of each walk-in (DQK 45, KR 36, HNHL 11), YOLOv8-pose finds no person in any of them (0/92).** The segment starts before the person enters the view; after the first face appears, 715 of 715 frames have a face. These are not detector failures and no detector can recover them (fallback detectors l640 / 2x / thr 0.2 find a face in 10 of the 92, all below 0.38). The 0.835 headline counts 92 empty frames as misses.
- Conditional on the person in view: TAR 674/715 = **0.943** (buffalo_s), 684/715 = 0.957 (IR50) at 0.38, FAR 0.0014 / 0.
- Embedding misses (41) are pose and detection-confidence driven, not resolution: median face width 98 px (not low-res; 714/715 faces are >= 60 px). They sit in the entry transient: 29 of 41 in the first 5 s; by |yaw| ratio: 0-0.1 14/573 miss, 0.1-0.2 9/112, 0.2-0.35 10/19, > 0.35 8/11; by pitch ratio < 0.45: 7/576, 0.45-0.55 15/113, > 0.55 19/26; det score 0.5-0.7: 26/35 miss, 0.7-0.9: 15/680. Brightness is flat (120-160 for all but 2 frames). Per identity: DQK 18, KR 15, HNHL 8 embedding misses.
- Webcam whitelist as gallery (`data/whitelist`, the deployed enrolment) is worse than the 11-14 ESP32 enrolment: in-view TAR 0.908 [0.884, 0.927] at 0.38, FAR 0/1430. Matching the probe camera in enrolment helps; enrolment images are not kept, so the webcam-to-probe synthetic transform could not be tested directly.

## 2-3. Variants (cross-fit over all 807 frames, tau from the other half; n in-view = 715, impostor pairs 1430, public 26 000 per fold)
| variant | TAR all (92 empty counted) | TAR in view [boot CI] | FAR team (pairs) | FAR public | 6-frame chunk top3 TAR / FAR team |
|---|---|---|---|---|---|
| A0 buffalo_s plain5 (deployed model) | 0.829 | 0.936 [0.879, 0.976] | 1/1430 | 0/26000 | 0.974 / 1 of 234 |
| A1 IR50 plain5 | 0.851 | 0.961 [0.919, 0.988] | 2/1430 | 0 | 0.983 / 1 |
| B1 buffalo_s + 33 synthetic variants per crop | 0.835 | 0.943 [0.895, 0.978] | 1/1430 | 0 | 0.983 / 1 |
| **B2 IR50 + synthetic variants** | 0.861 | **0.972** [0.939, 0.994] | 1/1430 | 0 | **0.992** / 2 of 234 |
| B3 IR50 geometric only (yaw/pitch/roll) | 0.856 | 0.966 | 1/1430 | 0 | 0.992 / 2 |
| B4 IR50 photometric only (down-up, blur, JPEG, gamma, cast) | 0.853 | 0.962 | 2/1430 | 0 | 0.983 / 2 |
| B5 IR50 5 per-source prototypes | 0.853 | 0.962 | 1/1430 | 0 | 0.983 / 2 |
| C1 buffalo_s all real 11-14 frames (ceiling for real enrolment) | 0.850 | 0.959 | 1/1430 | 0 | 0.974 / 1 |
| C2 IR50 all real 11-14 frames | 0.863 | 0.973 [0.936, 0.996] | 6/1430 | 0 | 0.992 / 1 |
| D2 buffalo_s + IR50 score fusion, +aug | 0.853 | 0.962 | 1/1430 | 0 | 0.992 / 1 |
| D3 IR50 + aug, cohort S-norm (K=200 public) | 0.850 | 0.959 | 1/1430 | 0 | 0.992 / 2 |
| D4 IR50 + aug, detector chain (l640, 2x, thr 0.2) | 0.863 | 0.960 | 1/1450 | 0 | 0.975 / 1 |

Paired against A0 (same frames): IR50 plain +20/-2; IR50 + aug +26/-0; IR50 + aug against IR50 plain +8/-0 (about 1 point, inside the CI). Not helpful (no gain or negative): test-time flip, k-medoids / mean prototype, top-k pooling, S-norm, score fusion over IR50 alone, buffalo_l R50, detector fallbacks, 2x upsample. The ceiling of "TAR all" is 0.886 (715/807); 0.95 cannot be reached on that denominator by any method, and the shortfall to the ceiling (0.861 vs 0.886) is 20 frames.

Threshold margin (tau = dev max + m; B2): m 0 TAR 695/715, FAR 1/1430; m 0.02 693, 0; m 0.04 689, 0; m 0.06 685, 0 (public 0 at all). Impostor errors are one pair: HNHL scored as DQK (1-2 frames of 251).

## Entry level (3 walk-ins; each scored with two taus; one decision on the first K x 6 detected frames, top3 mean, impostors 2 per entry)
| variant | K=1 (~0.5 s after the face appears) genuine / impostor | K=2 | K=4 |
|---|---|---|---|
| A0 buffalo_s plain5 | 2 of 6 / 0 of 12 | 4 of 6 | 6 of 6 / 0 |
| A1 IR50 plain5 | 3 of 6 / 0 | 4 of 6 | 6 of 6 / 1 of 12 |
| B2 IR50 + aug | 6 of 6 / 0 | 6 of 6 | 6 of 6 / 0 |
| C2 IR50 all real | 5 of 6 / 0 | 6 of 6 | 6 of 6 / 0 |
Only 3 distinct entries: this is an existence check, not a rate. The earlier "any chunk during the whole walk-in" rule falsely accepted one impostor entry (HNHL as DQK) in one fold: decide on the first chunk, do not accumulate maxima over a long walk-in.

## Answer
- The 95 % target is met conditional on the person being in view with a face detected: IR50 + enrolment variants 0.972 (boot CI 0.939-0.994) in view at FAR about 0.1 % on team impostors and 0/26 000 on strangers; entry-level 3/3 within 0.5 s. It is not met on the original denominator (92 empty frames counted as misses, ceiling 0.886), and the in-view CI lower bound is 0.94.
- Caveats: three identities, three entries, one session pair (same camera, 3 weeks), pairs HNHL/DQK are the only lookalike errors, FAR on 1430 correlated pairs cannot show 0.1 % reliably. No live measurement.
- Task 4 (fine-tune / ArcFace head) was not run: the remaining in-view gap (28 frames of 715) is entry-pose frames and the 3 point improvement is inside the CI; training cannot be validated on 3 identities.

## Deployable recipe and cost
IR50 (AdaFace WF4M, 43.6 M params, 5.0 ms median RTX laptop, ONNX exists) with 5 real enrolment crops plus 33 synthetic variants each (about 165 vectors per person, gallery matmul trivial), max cosine, threshold from impostors with a +0.02 margin, decide on the first 6 detected frames (top3 mean). Detector stays buffalo_s det_500m. Nano cost: IR50 will be the heaviest face model (43.6 M vs about 2 M params, FLOPs and TensorRT time not measured on the Nano); buffalo_s + the same gallery augmentation gives 0.943 in view (+0.7 point) and needs no extra runtime. The augmentation runs once at enrolment on the laptop (cv2 only).

## Next experiments
1. Re-enrol with a guided multi-pose protocol on the ESP32 itself (yaw +-20, pitch +-15) and re-test cross-day: real pose diversity (C1/C2) is worth as much as the synthetic variants and does not need a transform.
2. Measure live, with the tower, the lead time from first face to first accept (0.4-1.4 s offline) and add 6-10 more walk-in entries per person on a different day to get an entry-level FAR with a usable CI.
3. IR50 vs buffalo_s on the Nano through TensorRT FP16 (parity against ONNX Runtime) before choosing; if IR50 is too slow, check IR18 (24 M params, 2.2 ms) on the same grid.
