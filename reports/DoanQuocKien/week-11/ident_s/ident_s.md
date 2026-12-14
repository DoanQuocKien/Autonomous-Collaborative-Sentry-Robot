# Agent S: identification model scout and public-data benchmark (2026-12-14)

Scope: literature/model scouting plus cheap benchmarks on PUBLIC data only (LFW, CFP-FP, XQLFW, Market-1501, PRCC). No private door/robot recordings were touched, no training was done, nothing was committed. Candidate list with sources: `candidates.md`. Code: `tools/ident_models.py` (`load(name)` -> `embed(list_of_BGR_crops, flip=False)`), `tests/test_ident_models.py`, scripts and raw numbers in this folder (`bench_face.py`, `bench_enrol.py`, `bench_body.py`, `bench_letterbox.py`, `export_check.py`, `*.json`, `tables.py`).
Tags: [V] checked at the source today, [M] from memory, [E] estimate. Weights: `data/public/models/` (gitignored), HF cache `D:\huggingface`.

## 1. What was measured and how far to trust it
- Face: 2000 random pairs per set (seed 0). Degradation: area-shrink to NxN then bilinear back to 112 (`sym` = both images, `asym` = only the probe, the clean image playing the enrolment photo). Metric TAR at FAR 1 % (pooled; flip TTA) with 10-fold accuracy in brackets. 2000 pairs gives about +-1 point of sampling noise at 0.99 and +-2 points at 0.7; the FAR operating point (1 %) is far looser than our FAR ~0 target, so read it as a ranking, not as the door TAR. Synthetic shrink is not the ESP32's JPEG/tile/GC2145 artefacts.
- Body: Market-1501 standard protocol (3368 queries, 15913 gallery), PRCC test (71 ids, gallery cam A, query cam C = clothes change). Probe-only degradation (gallery stays clean like a door enrolment): `h64` / `h32` = 64 / 32 px high, `low60` = bottom 60 % of the box. Crops are stretched to 256x128 as the repo's `preprocess` does. Gallery size 15913 is far harder than our 3-5 identities; use only the relative differences. All MSMT17-trained weights are zero-shot on Market and PRCC (no leakage); `osnet_ain_x1_0_deployed` is the weights in `weights/` (training set not documented in the repo, treat as unknown).
- PRCC images are about 275x77 (aspect 0.28) and are stretched to 0.5, which hurts every model; PRCC numbers are a clothes-change stress test, not a ranking.

## 2. Faces (TAR@FAR 1 %, flip TTA; accuracy in brackets)
| model | lfw clean | lfw sym28 | lfw sym20 | lfw sym14 | lfw asym20 | lfw asym14 | cfp_fp clean | cfp_fp sym20 | cfp_fp asym14 | xqlfw |
|---|---|---|---|---|---|---|---|---|---|---|
| adaface_ir50 | 0.996 | 0.996 | 0.988 | 0.891 | 0.993 | 0.945 | 0.992 | 0.815 | **0.700** | 0.915 |
| buffalo_l (R50 w600k) | 0.996 | 0.996 | 0.981 | 0.858 | 0.991 | 0.943 | 0.992 | 0.654 | 0.587 | **0.933** |
| edgeface_s | 0.996 | 0.990 | 0.956 | 0.734 | 0.981 | 0.860 | 0.981 | 0.602 | 0.451 | 0.890 |
| buffalo_s (deployed) | 0.994 | 0.985 | 0.935 | 0.682 | 0.981 | 0.858 | 0.981 | 0.436 | 0.392 | 0.850 |
| adaface_ir18 | 0.992 | 0.989 | 0.959 | 0.726 | 0.983 | 0.893 | 0.967 | 0.509 | 0.393 | 0.812 |
| edgeface_xs | 0.995 | 0.979 | 0.929 | 0.736 | 0.961 | 0.796 | 0.950 | 0.511 | 0.298 | 0.824 |
| sface | 0.994 | 0.980 | 0.901 | 0.673 | 0.947 | 0.710 | 0.957 | 0.419 | 0.283 | 0.789 |

Read-out
- Same ordering as the week-10 result, now with more candidates: AdaFace IR50 > buffalo_l > edgeface_s ~ buffalo_s ~ IR18 > edgeface_xs > sface once faces are small AND off-angle (cfp_fp asym14: IR50 0.70 against buffalo_s 0.39 at TAR@1 %, accuracy 0.873 against 0.799). On near-frontal LFW the gap at 14-20 px is 3-9 points; buffalo_l is as good as IR50 there (0.943 / 0.945 at asym14) but loses 11 points on profile.
- EdgeFace-S is the only buffalo_s-class model that beats buffalo_s (+6 points at cfp_fp asym14, +0.2 to +2 elsewhere) at 3.65 M params and 0.15 GMACs; weights CC-BY-NC-SA (fine for the course project, no redistribution). XS and SFace are worse than buffalo_s: drop them.
- Flip TTA (embedding of crop + mirror): +0 to +2 points at 14-20 px, up to +5 for buffalo_s on cfp_fp, never harmful by more than 1 point. Cost 2x one forward pass, free of training. Adopt.
- AdaFace feature norm as a quality gate (drop the 30 % of pairs with the lowest min(norm)): IR50 asym14 TAR 0.944 -> 0.979 on LFW, 0.686 -> 0.726 on cfp_fp (unflipped) (`gate70` in `face_bench.json`). Free for AdaFace, so use `norm` to weight/skip bad door frames and enrolment photos. Not available for the buffalo models (their norm is not a trained quality cue).
- Enrolment-domain mix (`enrol_bench.json`, LFW, probe shrunk, template = mean of embeddings of the clean enrolment photo plus its 28/20/14 px copies): TAR@1 % at probe 14 px: IR50 0.945 -> 0.954, buffalo_s 0.858 -> 0.879, edgeface_s 0.860 -> 0.906; at probe 20 px it is neutral to slightly negative (buffalo_s 0.981 -> 0.963). A copy shrunk to exactly the probe size ("matched") is clearly worse than the clean photo (IR50 0.945 -> 0.891 at 14 px), so never replace the clean enrolment photo, only add copies, and only matters below ~16 px. Small, untested on real ESP32 frames.
- Cost, ONNX opset 11 (TensorRT 7.1 limit) with onnxruntime parity: IR50 167 MB FP32, plain Conv/BN/PReLU (cos >= 0.9999998, week-10); IR18 96 MB 2.6 GMACs; EdgeFace-S 14.8 MB, 0.15 GMACs, cos 0.9999996 but 18 Erf + 52 ReduceMean (LayerNorm decomposed) + 91 MatMul: runs in TensorRT 7.1 only if LayerNorm/GELU stay accurate in FP16 (check against ORT as `docs/Edge Deployment.md` demands); SFace plain convs. For the door, one verification needs 1-3 face crops, so IR50 at an estimated 40-80 ms per crop on the Nano FP16 [E, untested] is affordable; the door does not need video-rate face recognition.

## 3. Bodies (rank-1 / mAP, flip TTA)
| model (params, GMACs) | Market native | h64 | h32 | low60 | low60+h64 | PRCC-C native | h64 | h32 | low60 |
|---|---|---|---|---|---|---|---|---|---|
| personvit_s_msmt17 (22.4 M, 2.93) | **0.814/0.626** | **0.790/0.607** | **0.638/0.489** | **0.506/0.391** | **0.487/0.377** | 0.188/0.227 | 0.209/0.240 | 0.201/0.231 | **0.144/0.192** |
| osnet_ain_x1_0_deployed (2.7 M, 0.98) | 0.730/0.460 | 0.687/0.427 | 0.479/0.283 | 0.080/0.057 | 0.076/0.055 | 0.260/0.280 | 0.232/0.253 | 0.192/0.209 | 0.068/0.097 |
| osnet_ain_x1_0_msmt17 | 0.706/0.436 | 0.688/0.420 | 0.476/0.284 | 0.075/0.060 | 0.075/0.061 | 0.258/0.263 | 0.244/0.248 | 0.171/0.176 | 0.084/0.116 |
| osnet_x1_0_msmt17 (2.2 M) | 0.672/0.404 | 0.648/0.389 | 0.417/0.245 | 0.074/0.051 | 0.076/0.053 | 0.242/0.238 | 0.222/0.219 | 0.173/0.173 | 0.121/0.140 |
| osnet_x0_5_msmt17 (1.2 M, 0.27) | 0.651/0.375 | 0.630/0.362 | 0.438/0.253 | 0.072/0.047 | 0.075/0.048 | 0.218/0.227 | 0.196/0.212 | 0.134/0.165 | 0.092/0.099 |
| osnet_x0_25_msmt17 | 0.601/0.340 | 0.583/0.331 | 0.352/0.203 | 0.059/0.039 | 0.069/0.044 | 0.231/0.224 | 0.200/0.198 | 0.163/0.156 | 0.080/0.100 |

PRCC cam B (same clothes) for osnet_ain_x1_0_msmt17: rank-1 0.989 native, 0.860 at h32, 0.556 at low60; with clothes change (cam C) 0.258 / 0.171 / 0.084. Clothes change costs about 0.7 rank-1 for any of these models: none of them is clothes-invariant.

Read-out
- PersonViT-S (MSMT17, LUPerson-pretrained, Apache-2.0 [V]) is the one clear win: +8 to +16 points on Market at every resolution against the OSNet family, and a different regime for partial-body probes (low60: 0.51 against 0.075-0.08 for every OSNet; mAP 0.39 against 0.06). This matters for us because the door gallery is head+chest only while the robot sees mostly torso/legs from below: OSNet effectively cannot match a partial crop to a different body region, a ViT with a learned position embedding partly can. The collapse is not a stretch artefact: with aspect-preserving letterboxing the OSNet-AIN probe only moves 0.075 -> 0.100 and PersonViT goes 0.506 -> 0.441 (`letterbox_bench.json`), so the stretch used by the repo's `preprocess` is not what breaks OSNet.
- PersonViT is not better on clothes change on PRCC (0.19 against 0.26 native; equal at h32), and PRCC's 0.28 aspect hurts it more than OSNet (unverified reason). So it is a better partial/low-res matcher, not a clothes-change fix.
- OSNet size ladder on Market: x0.25 0.60, x0.5 0.65, x1.0 0.67-0.73 at native; at h32 x0.25 collapses (0.35 against 0.48). Going below x1.0 costs 5-15 points here, so a Nano x0.25 export is the weakest option.
- Flip TTA is worth +0.2 to +0.8 rank-1 (small, free).
- Cost: PersonViT-S 3x the MACs of OSNet-AIN x1.0 (2.93 against 0.98 GMACs) and 8x the parameters; ONNX opset 11 export, ORT parity cos 1.0, only MatMul/Softmax/Erf/ReduceMean/Gather (the attention is already matmul + softmax, so the rewrite in `tools/export_edge_onnx.py` is not even needed). Nano TensorRT 7.1 FP16 latency not measured [E: 25-60 ms per crop, batch 1]; ViT-S in FP16 usually survives, but LayerNorm `Pow`/`ReduceMean` can overflow: verify cos against ORT. `InstanceNormalization` in OSNet-AIN is supported by the TensorRT 7 parser but is the usual FP16 trouble spot [M].

## 4. Probe-time tricks (what was and was not tested)
| trick | status | result |
|---|---|---|
| flip TTA (face, body) | measured | +0..2 pts face at 14-20 px, +0.2..0.8 pts body; free |
| AdaFace norm quality gate | measured (public) | +3 to +4 pts TAR at asym14 after dropping 30 % lowest-quality pairs; use it to pick enrolment photos and door frames |
| enrolment-domain mix (down-up copies) | measured (public) | +1..+4.6 pts only below 16 px, neutral/negative at 20 px; clean photo must stay |
| tracklet pooling (mean of N embeddings), S-norm, k-reciprocal re-ranking | NOT measured | needs tracklets; Market/PRCC have no ordered frames; k-reciprocal needs a large gallery (ours 3-5 ids). Agents F and R should test quality-weighted tracklet means on their recordings |
| multi-scale / multi-crop TTA | not measured | skipped, flip captures most of it in the literature [M] |

## 5. Datasets (what can be pulled now)
- Downloaded: PRCC (272 MB, extracted, used), VC-Clothes 675 MB and Real28 12.5 MB (zip, not used yet) in `data/public/clothes_change/` from HF `e8035669/reid-datasets` [V]. Licence terms of the third-party mirror are not stated; academic-use datasets, no redistribution.
- Pullable, not pulled: LTCC with face crops (HF `Paipile/ltcc-h5`, 2.2 GB + 0.38 GB, gated "auto", accept the terms in a browser first), SCface mirror (HF `34data/scface_dataset`, 1.56 GB parquet, licence unknown; SCface is the best public match for door-distance surveillance faces at 1 / 2 / 3 m).
- Manual (Google Drive / request form; gdown failed earlier): TinyFace (about 2 GB [M]), QMUL-SurvFace, Celeb-reID.
- Robot-viewpoint candidates: JRDB (robot-mounted cylindrical camera, tracking IDs, academic licence, tens of GB [M]) and TPT-Bench (arXiv 2505.07446 [V], robot-egocentric target-person tracking incl. panoramic images, 48 sequences, size not checked) are the closest to "low camera, person following". Both probably exceed 10 GB: listed, not pulled. Aerial-ground sets (AG-ReID.v2, DetReIDX, G2A-VReID) are looking DOWN, the wrong geometry.
- No public set has a 10 cm camera looking up through a 160-degree fisheye; the private robot recordings stay the only true test.

## 6. Recommendations
1. Faces: replace buffalo_s with AdaFace IR50 for the door (it is the only candidate that wins on both small and off-angle probes), keep flip TTA, and use its feature norm to weight/skip frames and pick enrolment photos. If the Nano cannot hold IR50, edgeface_s is the only buffalo_s-class alternative that beats buffalo_s (+6 points on profile at 14 px), at a LayerNorm/FP16 risk. Skip sface, edgeface_xs, IR18.
2. Bodies: test PersonViT-S as the re-ID encoder behind the lock on the robot-view and door recordings, particularly door-to-robot (partial vs partial). Keep OSNet-AIN as the Nano-safe fallback.
3. A part-matched gallery is the cheaper fix for the head+chest enrolment: crop the robot-side probe and the gallery to the same region before embedding (OSNet needs it, PersonViT tolerates less of it).
4. Fusion: z-normalised face + body scores, face dominant when a face >= 20 px is found, body score as tie-break/gate otherwise; reject as unknown when the best score is below threshold or the margin to the second identity is small (references in `candidates.md`).

## 7. Reproduce
`python -m tools.ident_models --smoke` (loads every model that has weights), then the scripts in this folder from the repo root with `PYTHONPATH=.:reports/DoanQuocKien/week-11/ident_s` and the sentry env. `bench_face.py` about 60 min on the shared laptop GPU, `bench_body.py` about 6-12 min per model (image loading dominates). Seeds fixed (pair subset seed 0). GPU memory stayed below 1.5 GB, RAM below 3 GB.
