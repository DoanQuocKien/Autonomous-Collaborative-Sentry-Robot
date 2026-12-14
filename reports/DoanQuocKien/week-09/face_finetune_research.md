# Face recogniser adaptation for low-resolution faces: research (2026-12-05)

Desk research only: nothing was trained or run on the robot. Tag key: [V] = read at the cited URL today, [M] = from memory or inference and NOT verified today, [E] = estimate, to be measured.

## 0. What our own data already says (repo files, read today)
- Door camera: with a proper door-session gallery, buffalo_s and buffalo_l both reach TAR 0.995-1.000 at 0.45 with FAR 0 (`reports/DoanQuocKien/week-08/face_packs/README.md`). The 0.937 comes from enrolment, not the model. **The door does not need a new recogniser.**
- Robot camera: median face width about 15 px, and SCRFD finds a face in only 51-66 % of frames (`week-08/face_packs/face_robot_view.json`, buffalo_l). TAR 0.35 at FAR 1 %, AUC 0.85. **Detection fails before recognition does. A better recogniser cannot help the missed frames.**
- Already tried on the 2026-11-11 door frames (`week-06/classroom_1111_pm/README.md`): buffalo_l (R50) gives +0.08 to +0.11 AUC over buffalo_s. Upsampling the frame 2x gives no gain.
- So every option below targets the robot camera at 1.8-3 m (faces about 11-23 px). That is the TinyFace regime (average 20x16 px).

## 1. Pretrained checkpoints with low-resolution results
| Model | Params | Train data | Low-res result | Download / licence |
|---|---|---|---|---|
| buffalo_s recogniser (MobileFaceNet `w600k_mbf`) [M] | about 2 M | WebFace600K [M] | none published by InsightFace. EFaR-2023 "MobileFaceNet" scores TinyFace R1 64.29 (a different training, [V] arXiv 2608.06580 Table 7) | in use now |
| AdaFace IR18 | 24 M (96 MB) | WebFace4M | TinyFace R1 66.07 / R5 70.71. IJB-C TAR@1e-4 94.79 [V] | HF `minchul/cvlface_adaface_ir18_webface4m` (PyTorch, RGB, 112x112, mean/std 0.5) [V]. Code: non-commercial research [V] |
| AdaFace IR18 | 24 M | VGG2 / CASIA | TinyFace R1 64.62 / 56.20 [V] | HF `minchul/cvlface_adaface_ir18_vgg2`, `_casia` [V] |
| AdaFace IR50 | 43.6 M | WebFace4M / MS1MV2 | TinyFace not in the rows I read [M] | HF `minchul/cvlface_adaface_ir50_webface4m` [V] |
| AdaFace IR101 | 65 M | WebFace12M | TinyFace R1 72.29. IJB-S Sur-to-Single R1 71.35, 1 % 59.39 [V] | gdrive link in github.com/mk-minchul/AdaFace [V]. Teacher only, too big for the Nano |
| AdaFace ViT-B (+KP-RPE) | large | WebFace4M | TinyFace R1 74.79 (75.75 with KP-RPE) [V] | HF `minchul/cvlface_adaface_vit_base_kprpe_webface4m` [V]. Teacher only |
| EdgeFace-XS (gamma 0.6) | 1.77 M, 154 MFLOPs | WebFace (official) | TinyFace R1 58.77 [V] (2608.06580 T7) | HF `Idiap/EdgeFace-XS-GAMMA` [V]. Weights CC-BY-NC-SA [V] |
| EdgeFace-S (gamma 0.5) | 3.65 M | WebFace | TinyFace R1 61.02. Retrained from scratch with 56 px LR augmentation: 61.40, mAP 52.55 -> 54.68 [V] | HF `Idiap/EdgeFace-S-GAMMA` [V] |
| Octuplet-loss fine-tunes (ArcFace, FaceTransformer, ...) | R100-class | MS1MV2 + downsampling | XQLFW 95.12 % (FaceTransformer), LFW 99.73 % [V] | github.com/martlgap/octuplet-loss (MIT) [V]. Too big for the Nano |
| QMagFace | R100 | MS1MV2 | not checked [M] | skipped: R100 only, quality-weighted MagFace, no LR-specific gain shown |

Caveat [V]: TinyFace numbers move "by tens of points" with the alignment pipeline (2608.06580). Only compare rows from the same table. The two tables above (CVLFace and EFaR/idiap) are different protocols.

## 2. Public datasets (sizes from the HF API today)
| Dataset | IDs / images | Where | Size | Notes |
|---|---|---|---|---|
| CASIA-WebFace 112x112 | 10.6 k / 0.49 M | HF `Pijush22049/casia-webface` (`data/train.rec/.idx/.lst`, CVLFace format) [V] | 2.7 GB [V] | not gated. Built to exclude LFW identities [M] |
| WebFace4M | 205 k / 4.2 M [M] | HF `gaunernst/webface4m-wds-gz`, 121 shards of 81 MB [V] | 9.8 GB [V] | no README/licence on the mirror. Official source is face-benchmark.org (application) [V]. Shards can be taken in part |
| MS1MV3 | 93 k / 5.18 M [V] | HF `gaunernst/ms1mv3-recordio` (`train.rec`) or `-wds` [V] | 29.4 GB / 49 GB [V] | not gated |
| Glint360K | 360 k / 17.1 M [V] | HF `yayoimizuha/Glint360k`, academictorrents [V] | 170 GB [V] | too large for this budget |
| VGGFace2 | 9.1 k / 3.3 M [M] | Kaggle mirrors [M] | about 40 GB [M] | not needed |
| Eval .bin files (LFW, CFP-FP, AgeDB-30, CALFW, CPLFW) | standard pairs | HF `gaunernst/face-recognition-eval` [V] | 0.51 GB [V] | for HR regression checks and synthetic LR copies |
| TinyFace | 5,139 / 169 k native LR, about 20x16 px [V] | Google Drive link on qmul-tinyface.github.io [V] | 148 MB [V] | **main held-out benchmark**. Do not train on its test split |
| XQLFW | 6,000 pairs, 3,743 IDs [V] | martlgap.github.io/xqlfw [V] | small | cross-quality verification, same protocol as LFW |
| SCface / QMUL-SurvFace / IJB-S | surveillance | SCface by licence request, SurvFace public, IJB-S restricted [M] | - | optional. Not needed to decide |

## 3. Training recipes that fit an RTX 4050 6 GB in 1-2 h
Evidence first:
- [V] idiap IJCB-2026 (arXiv 2608.06580, code github.com/idiap/Synthetic-Data-Generation-for-Low-Resolution-Face-Recognition) compared five strategies on EdgeFace-S: down-up interpolation augmentation, HR-teacher KD, a prepended domain transformer, a native 32 px stem with Real-ESRGAN degradations, and a learned SR front-end.
  - Mild 56 px cubic-down/area-up augmentation won on real TinyFace (+1.7 R1).
  - The 28 px setting won on synthetic benchmarks but fell below the HR baseline on real LR.
  - SR front-ends lost to feeding the aligned LR face directly.
  - Conclusion: **validate on native LR data, not on synthetic LR. Expect points, not tens of points.**
- [V] Octuplet loss fine-tunes existing models on HR/LR pairs and improves cross-resolution verification without hurting HR.
- [V] AdaFace: a quality-adaptive margin, and the best published IJB-S / TinyFace results among margin losses.
- [V] A-SKD (ECCV 2022, github.com/gist-ailab/teaching-where-to-look): an HR teacher passes attention maps to an LR student on CASIA, evaluated on TinyFace. I did not read its numbers.

Recipe A, label-free self-distillation (cheapest, lowest risk) [E]:
- Teacher = frozen copy of the starting model on the clean 112 px crop. Student = the same weights on a degraded copy.
- Loss = `1 - cos(student(LR), teacher(HR))`, plus 0.1 x the same term on HR inputs to anchor HR performance.
- No class head, so no labels are needed. The teacher's embedding space is kept, so existing galleries and the 0.45 threshold stay meaningful. Re-check the threshold anyway.
- Degradation per sample: face height s ~ U(12, 56) px with half the mass in 14-30 px (our 11-29 px). Downscale with a random area/cubic/linear filter, then upscale bicubic to 112. Gaussian blur sigma 0-1.2 (p 0.5). JPEG q 30-90 (p 0.7). Gaussian noise sigma 0-6/255 (p 0.3). Brightness/gamma jitter. 30 % of samples stay clean.
- Train the last two stages plus BN at first. Unfreeze everything only if TinyFace improves. AdamW lr 1e-4, cosine, AMP, batch 128, seed fixed, log every 100 iterations.
- Data: about 20 WebFace4M shards (1.6 GB) or CASIA (2.7 GB). Labels are not used.
- Budget: IR18 student plus teacher forward at about 600-1,200 img/s [E, unmeasured] gives 2-4 M samples in 1 h. Do a 200-iteration dry run first. On Windows, JPEG decoding will be the bottleneck: pre-extract to a local folder and use 8 DataLoader workers.

Recipe B, LR-augmented margin fine-tune with a KD regulariser (more gain possible, more risk) [E]:
- Same degradations. New AdaFace head (m 0.4, h 0.333, s 64) over CASIA's 10.6 k classes.
- Warm up the head for 1 epoch with the backbone frozen, then fine-tune the backbone at lr 1e-4, with lambda 1.0 times the Recipe A cosine term to stop the embedding drifting.
- Code: AdaFace `head.py` [V] plus our own loop.
- Risk: a 10 k-class head on a 4 M-class-trained model can lower IJB-C/LFW quality. Watch the HR .bin sets every epoch.

Not recommended:
- Fine-tuning on our 3 identities. That overfits and is also the test set.
- Training on TinyFace. That leaks the benchmark, and earlier notes report it hurts other resolutions.
- An SR front-end, which lost to direct feed [V].
- From-scratch training. idiap needed 100 epochs on 4 GPUs [V].

## 4. Evaluation protocol (3 identities, no volunteers)
1. Freeze the evaluation sets before training:
   - Own robot-view frames: the `face_robot_view.py` s1 gallery and s2 clothes-change queries.
   - The `door_1114` door frames.
   - The 2026-12-05 r_det frames.
   Faces stay local. Only scores and JSON go in the repo.
2. Select the model and checkpoint ONLY on public held-out data:
   - TinyFace Rank-1/5 with the official evaluation code.
   - XQLFW accuracy and TAR@FAR 1 %.
   - LFW/AgeDB/CFP-FP at 112 px and degraded to 14/20/28 px (`generate_lr_bin.py`-style, LR-to-LR and HR-to-LR) as a regression guard: HR must stay within 0.3 pt.
3. Run the own-data test once on the selected checkpoint. Report TAR at FAR 1 % and AUC per distance bin (1.2 / 1.8 / 2.4 / 3.0 m) and per face-height bin. Report the detection rate separately.
4. State the resolution limit: with N impostor scores the smallest FAR that can be resolved is 1/N. Report the actual N.
5. State the population limit: 3 people make 6 ordered impostor pairs. Frames are correlated, so bootstrap by session/clip, not by frame. Write "consistent with", never "TAR >= 95 % at FAR <= 1 % demonstrated".
6. Keep 0.45 unless the public-data ROC moves. Never tune the threshold on the 3 people.
7. Check WebFace4M/CASIA against TinyFace for identity overlap: not known [M]. Report it as a caveat.

## 5. Ranked recommendation
| # | Option | Expected gain | Cost | Disk | Risk |
|---|---|---|---|---|---|
| 1 | **Drop-in checkpoint test**: AdaFace IR18-WebFace4M (and IR50) against buffalo_s/l on TinyFace and our robot frames. No training. | buffalo_s -> IR18: about +2 TinyFace R1 by cross-table comparison [M]. buffalo_s -> l already gave +0.08-0.11 AUC [V]. | 2-3 h | < 1 GB | low. Needs an alignment match: 5-point ArcFace template, RGB input [V] |
| 2 | **Recipe A** label-free LR self-distillation on the winner of #1 (IR18 or MobileFaceNet via onnx2torch [M]) | +1-4 TinyFace R1 [E, from idiap +1.7 and octuplet trends]. Larger at 14-28 px than at 56 px. Robot data unknown. | 1-2 h train + 1 h eval | 2-3 GB | medium-low. Teacher anchoring keeps the embedding space |
| 3 | **Recipe B** AdaFace-margin fine-tune with LR augmentation and KD | possibly larger than #2, possibly negative on HR | 2-4 h | 3-10 GB | medium-high |

Commands to start (`hf` CLI; set `HF_HUB_ENABLE_HF_TRANSFER=1` if it is installed; paths stay under the gitignored `data/`):
```
hf download minchul/cvlface_adaface_ir18_webface4m --local-dir data/public/models/adaface_ir18_wf4m
hf download minchul/cvlface_adaface_ir50_webface4m --local-dir data/public/models/adaface_ir50_wf4m
hf download gaunernst/face-recognition-eval --repo-type dataset --local-dir data/public/fr_eval
hf download Pijush22049/casia-webface --repo-type dataset --include "data/train.*" --local-dir data/public/casia
hf download gaunernst/webface4m-wds-gz --repo-type dataset --include "webface4m-001*.tar.gz" --local-dir data/public/webface4m
```
Also download TinyFace (Drive link on https://qmul-tinyface.github.io/) and XQLFW (https://martlgap.github.io/xqlfw/ -> Download).

For #1, reuse `reports/DoanQuocKien/week-08/face_packs/face_robot_view.py` with a pluggable embedder: SCRFD keypoints -> `insightface.utils.face_align.norm_crop(img, kps, 112)` -> BGR->RGB -> (x/255-0.5)/0.5 -> model. Load the model with the model card's `load_model_by_repo_id` (AutoModel, `trust_remote_code=True`) [V].

Nano note:
- IR18 is plain conv/BN/PReLU and should export to ONNX opset 11 and TensorRT 7.1 [M, untested]. It is about 10x the parameters of MobileFaceNet, so measure FPS before adopting it.
- EdgeFace uses LayerNorm/attention blocks. TensorRT 7.1 support for them is unverified [M].

## 6. Could not verify today
- buffalo_s's exact training set and any TinyFace score for it.
- AdaFace IR50-WebFace4M TinyFace numbers.
- A-SKD and QMagFace numbers.
- The licence and content of the `gaunernst/*` and `Pijush22049/*` mirrors (no README checked).
- Availability of SCface, SurvFace and IJB-S.
- All throughput and time estimates.
- Whether TensorRT 7.1 builds IR18/EdgeFace.
- Identity overlap between the training sets and TinyFace.
- Any gain on our own robot frames: none of the options has been run.

Sources:
- https://github.com/mk-minchul/AdaFace
- https://github.com/mk-minchul/CVLface
- https://huggingface.co/minchul
- https://huggingface.co/Idiap/EdgeFace-XS-GAMMA
- https://arxiv.org/html/2608.06580v1
- https://github.com/idiap/Synthetic-Data-Generation-for-Low-Resolution-Face-Recognition
- https://arxiv.org/abs/2207.06726
- https://github.com/martlgap/octuplet-loss
- https://martlgap.github.io/xqlfw/
- https://qmul-tinyface.github.io/
- https://github.com/gist-ailab/teaching-where-to-look
- HF API tree listings for the datasets named above (2026-12-05)

## 7. Homework checklist (home session, no robot, laptop RTX 4050; added 2026-12-05 by DQK's request)
Order matters: each step decides whether the next is worth the time. Stop at the first step that shows no gain and write the number down.

0. **Setup (15 min).** `python tools/check_env.py`; `pip list | grep -i "insightface\|onnx\|torch\|transformers"`. Make `data/public/` (gitignored). Free disk >= 12 GB.
1. **Download (30-60 min, in the background).** The five `hf download` commands of section 5, then TinyFace (Drive link) and XQLFW. Note the real sizes and any licence text in `data/public/NOTES.md`.
2. **Alignment check (30 min).** Load IR18 with `load_model_by_repo_id`, embed 20 LFW pairs aligned with `norm_crop(img, kps, 112)` and RGB input. Pass condition: genuine cosine mean above impostor mean by a clear margin; if not, the alignment/normalisation is wrong, fix before any measurement.
3. **Option 1, public benchmarks (1 h).** TinyFace Rank-1/5 with the official code, XQLFW TAR at FAR 1 %, LFW/AgeDB/CFP-FP at 112 px and at 14/20/28 px, for buffalo_s, buffalo_l, IR18, IR50. One table, one seed, same detector for all (SCRFD from buffalo_s). Write it to `reports/DoanQuocKien/week-10/face_ckpt_compare.md`.
4. **Option 1, our frames, once (30 min).** `face_robot_view.py` with the pluggable embedder on the frozen sets: week-08 s1 gallery / s2 queries, `door_1114`, the 12-05 r_det frames. Report TAR at FAR 1 %, AUC, per distance bin (1.2 / 1.8 / 2.4 / 3.0 m) and per face-height bin, the detection rate separately, N impostor pairs and the smallest measurable FAR. Do not touch the 0.45 threshold unless the public ROC moves.
5. **Decision gate.** Continue to step 6 only if a checkpoint beats buffalo_s by >= 2 TinyFace Rank-1 AND does not lose on `door_1114`. Otherwise the answer is: keep buffalo_s, the door gallery fix (week-08: TAR 0.995-1.000 at FAR 0) is the real remedy, and the robot-view limit is face detection (51-66 % of frames at about 15 px), not the recogniser. Record that as the result.
6. **Option 2 (2-3 h wall time, mostly training).** Label-free self-distillation on the step-3 winner: frozen teacher on the clean 112 px face, student on a degraded copy (shrink to 12-56 px and back, blur, JPEG q 20-80, noise), cosine loss, small slice of CASIA/WebFace4M (2-3 GB), seed fixed, log every epoch, checkpoint each epoch under `data/reid_work/face_ft/`. Evaluate exactly as steps 3-4; the HR regression guard must stay within 0.3 pt.
7. **Write-up (30 min).** Result table, the limits of section 4 (3 identities, 6 ordered impostor pairs, bootstrap by clip not frame, never "demonstrated"), what was not verified (section 6), and update `docs/Task Status.md` row "Face verification" with the evidence path.
8. **Do not** train or tune thresholds on the 3 team identities; do not commit faces or checkpoints; Nano export (ONNX opset 11, TensorRT 7.1) only after a winner exists.
