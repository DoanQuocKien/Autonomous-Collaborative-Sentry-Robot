# Agent S interim: ranked candidates (2026-12-14, desk scouting, benchmark numbers follow in ident_s.md)

Tags: [V] read at source today (HF file listing / card / arXiv abstract), [M] from memory, not verified today. No project data left the machine.
Everything below is for `tools/ident_models.py` (`load(name)` -> `embed(list_of_BGR_crops)`), public data only.

## Face at the door (small, off-angle, 3-5 enrolment photos)
Context already in repo: IR50 beats buffalo_s by +4 to +9 pts at 14-28 px (week-10), IR18 equals buffalo_s. So new candidates must beat IR50 or match buffalo_s cost.
| rank | candidate | source / licence | cost | TRT 7.1 risk | why for us |
|---|---|---|---|---|---|
| 1 | AdaFace IR50 WebFace4M (have) + flip TTA | HF minchul/cvlface_adaface_ir50_webface4m [V]; code non-commercial research | 43.6 M, 174 MB FP32 [V from ledger] | low (plain conv/PReLU; ONNX parity done) | best measured on our degraded public sets; Nano cost is the issue (about 10x buffalo_s). Probe-time tricks (flip TTA, feature-norm quality weight) are free |
| 2 | EdgeFace-S gamma 0.5 / XS gamma 0.6 | HF Idiap/EdgeFace-S-GAMMA, -XS-GAMMA [V]; CC-BY-NC-SA 4.0 [V]; PyTorch .pt | 3.65 M / 1.77 M, 154 MFLOPs XS [V] | medium: EdgeNeXt hybrid = LayerNorm, split-depthwise conv, XCA (cross-covariance) attention; no `scaled_dot_product_attention`, but check LayerNorm/GELU at opset 11 [M] | buffalo_s-class cost; TinyFace R1 58.8 / 61.0 [V, 2608.06580 T7]; strongest "small" alternative |
| 3 | SFace (OpenCV zoo) | HF opencv/face_recognition_sface [V]; Apache-2.0 [V LICENSE file present] | 38.7 MB FP32, 9.9 MB int8 [V] | low (ONNX, plain conv) | Nano-friendly ONNX, but older (2021) and likely weaker than w600k_mbf; include as floor |
| - | Not benchmarked: AdaFace ViT-B + KP-RPE (TinyFace 75.8, teacher only), IR101 (teacher), FaceMoE/PETALface (LR fine-tuning needs LR data; code only), octuplet fine-tunes (R100), CCFace/bridge distillation (0.21 M student, weights not found on HF) | | | | training recipes, not drop-ins |

Face quality (FIQA), no training: (a) AdaFace feature norm = quality (built in, free); (b) detector score x face width in px; (c) CR-FIQA-L (HF langminer/CR-FIQA-L mirror, 261 MB R100, licence unclear [V]) too heavy for the Nano; (d) TransFIRA (arXiv 2510.06353 [V]) predicts class-centre similarity, annotation-free, shows quality-weighted aggregation raises BRIAR TAR a lot (0.085 -> 0.598 at 1e-6 FMR [V, +version]); no weights found. Best use for us: weight the 3-5 enrolment photos and the probe track by norm x det-score, drop the worst before averaging.
Enrol-domain trick (no training): the idiap study (2608.06580 [V]) says simple interpolation (down-up) augmentation is the only synthesis that helps; so on the enrolment side add down-up copies (112 -> 28/20/14 -> 112) of each enrolment photo to the gallery (mean/max of cosine over copies). Cheap, testable on the door data by agent F.

## Person re-ID from the robot camera (low, fisheye, 1-4 m, clothes may change)
Prior repo result: ain_dg is at chance on emulated cross-view with 5-id galleries ("0.07 / 0.43" rank-1), x0.25 fine-tuned on emulated views reaches 0.59-0.63; clean models do not transfer. Public clothes-change re-ID is mostly about colour/texture removal, which we cannot get from a 160-deg fisheye at 1-4 m. Realistic wins are (1) a bigger/better pretrained backbone with domain shift robustness, (2) tracklet pooling, (3) fusion with face when the face is visible.
| rank | candidate | source / licence | cost | TRT 7.1 risk | why for us |
|---|---|---|---|---|---|
| 1 | OSNet family on MSMT17 (AIN x1.0, IBN x1.0, x1.0, x0.5; x0.25 already) | HF kaiyangzhou/osnet [V] (torchreid author), MIT [V] | 2.2 M / 1.0 GF (x1.0) ... 0.2 M (x0.25) [M] | low (conv, already exported by `tools/reid_export.py`) | zero integration cost; MSMT17-combined weights are more camera-diverse than the deployed `ain_dg`. Fine-tune base for the Nano |
| 2 | PersonViT ViT-S (MSMT17) | HF maennyn/personvit-reid-msmt17-vit-s [V]; Apache-2.0 [V]; original hustvl/PersonViT arXiv 2408.05398 [V]; HF port is custom-code ("trust_remote_code") | 22 M, 90 MB, about 4.6 GFLOPs at 256x128 [M] | medium: plain ViT, attention must use the matmul+softmax rewrite from `tools/export_edge_onnx.py` (DINOv2 already passed that way [V ledger]) | LUPerson self-supervised pretraining, transformer, better cross-domain; cost about 5x OSNet x1.0 |
| 3 | SOLIDER-REID Swin-S/B (MSMT17) | HF langminer/solider-reid mirror [V]; code MIT [V]; weights 199/352 MB [V] | about 50 / 88 M [M], 384x128 | high (shifted-window attention, relative bias, roll ops) | strongest public re-ID backbone family, but too heavy for the Nano; use as laptop-side teacher/backup. Not benchmarked here |
| - | CLIP-ReID RN50 / ViT-B/16 (mobilint HF ports Market/Duke [V]); BPBreID, PartMBN (part-based, occlusion-robust, weights on Google Drive, not fetchable [V gdown failed earlier]); CAL/AIM/DIFFER/Ortho-ReID (clothes-changing training losses, 2025-26 papers [V], PRCC/LTCC +3-6 pts, code only, need LTCC/PRCC training) | | | | the clothes-change losses need training on PRCC/LTCC/VC-Clothes (downloadable, see below); no weights to test |
Intel person-reidentification-retail-0288 (Apache, tiny, 2.1 M) exists as OpenVINO IR only [V HF listing: no ONNX], OpenCV YoutuReID is 107 MB ONNX [V] (ResNet-ish, Market-trained): skipped.

## Face + body fusion / open-set
- No weights needed. Score-level fusion with per-modality calibrated z-scores and quality weights: QME (arXiv 2508.00053 [V]) learned MoE fusion; identity-conditioned fusion (2610.07366 [V], training-free, FNIR@FPIR gains on CC-ReID sets); TransFIRA+ (2611.23442 [V]) sigmoid-calibrated body weights, improves fused face+body ID on multi-camera data. Recipe for us: s = w_f*z(face cos) + w_b*z(body cos), w from norm/size, with the face term dominant when the face is >= 20 px and the body term only gating when the face is absent; unknown = max over gallery < thr AND margin to second identity < m (open-set reject).
- Closest end-to-end reference: FarSight (2505.04616 [V]): face+gait+body at range with quality-guided fusion on BRIAR (restricted data).

## Probe-time tricks (no training) - tested in ident_s.md where public data allows
flip TTA (both modalities), multi-crop/scale TTA, S-norm / cohort normalisation of cosine scores (needs an impostor cohort: Market/MSMT ids for bodies, any LFW ids for faces), quality-weighted tracklet pooling (norm or det-score), k-reciprocal re-ranking (only useful with a large gallery; ours has 3-5 identities so skip), tracklet median/mean embedding, temporal consistency (lock hysteresis already in `pursue_live`).

## Datasets (sizes from HF API today)
| dataset | where | size | note |
|---|---|---|---|
| PRCC (clothes change, 3 cams) | HF e8035669/reid-datasets `prcc.tar.gz` [V] | 272 MB | licence: academic only [M]; downloading to data/public/clothes_change |
| VC-Clothes (synthetic clothes change, 4 cams) | same repo `VC-Clothes.zip` [V] | 675 MB | downloading |
| Real28 (clothes change) | same repo [V] | 12.5 MB | downloading |
| LTCC (+ LTCC face crops) | HF Paipile/ltcc-h5 [V], gated "auto" | 2.2 GB (+0.38 GB face h5) | needs HF terms click; not pulled |
| SCface (distance 1/2/3 m surveillance faces) | HF 34data/scface_dataset [V] | 1.56 GB parquet | third-party mirror of a licence-restricted set; pull only if the team agrees |
| TinyFace, QMUL-SurvFace, Celeb-reID | Google Drive / request forms | TinyFace about 2 GB [M], SurvFace about 1 GB [M] | Google Drive via gdown failed earlier (log in data/public/_gdrive_log.txt); manual browser download needed |
| DetReIDX / AG-ReID.v2 / G2A-VReID (aerial-ground, top-down) | project pages [V arXiv] | 10s-100s GB | wrong geometry (looking down); > 10 GB: not pulled |

## Update after the public-data benchmark (details and tables: `ident_s.md`, numbers: `ident_s.json`)
- Faces (TAR@FAR1 %, flip TTA, cfp_fp profile pairs, probe shrunk to 14 px, clean enrolment): AdaFace IR50 0.70, buffalo_l 0.59, edgeface_s 0.45, IR18 0.39, buffalo_s (deployed) 0.39, edgeface_xs 0.30, sface 0.28. On frontal LFW at 14 px buffalo_l ties IR50 (0.94). IR50 is the pick; edgeface_s is the only small model above buffalo_s; drop sface/xs/IR18.
- Free tricks measured on public pairs: flip TTA +0..2 pts; AdaFace feature-norm gate (drop worst 30 %) +3..4 pts; adding 28/20/14 px copies of the enrolment photo helps only below ~16 px probes (+1..+4.6) and must not replace the clean photo.
- Bodies (Market-1501 zero-shot, probe 32 px high): PersonViT-S MSMT17 0.64 rank-1 against OSNet-AIN 0.48; on a bottom-60 % partial probe 0.51 against 0.08 (all OSNet sizes). Not better on PRCC clothes change (0.19 vs 0.26). 2.93 GMACs, ONNX opset 11 parity cos 1.0 (attention already matmul+softmax). First thing to test on the robot/door recordings.
- Weights on disk: `data/public/models/{osnet_hf,personvit_s_msmt17,edgeface_s,edgeface_xs,edgeface_src,sface,onnx_ident}`; loader `tools/ident_models.py` names: buffalo_s, buffalo_l, adaface_ir50, adaface_ir18, edgeface_s, edgeface_xs, sface, osnet_{ain_x1_0,ibn_x1_0,x1_0,x0_5,x0_25}_msmt17, osnet_ain_x1_0_deployed, osnet_x0_25_deployed, personvit_s_msmt17. Faces expect aligned 112x112 BGR crops; bodies any BGR crop (resized to 256x128).
