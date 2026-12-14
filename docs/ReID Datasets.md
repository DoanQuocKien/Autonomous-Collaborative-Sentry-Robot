# Public re-ID datasets to download at home (list only, nothing downloaded yet)

Written 2026-11-27. Status column says what was actually checked today; anything marked "not checked" comes from memory and must be confirmed on the source page before downloading. Put each dataset in its own folder under `data/reid_public/<name>/` (gitignored), keep the licence text next to it, never redistribute, never upload to a cloud service. These are real people's photos released for research only.

## Why we need them
`tools.evaluate_reid` on our own 11-14 door session (3 people, one day, one camera) gives OSNet-AIN rank-1 0.99 calibration / 1.00 test and OSNet x0.25 0.96 / 1.00, but reports `enough_identities: false` (it needs >= 5) and `recommended_model: null`. With 3 people the test is too easy and the false-accept rate is not measurable. Public datasets give hundreds of other identities as impostors/distractors; our own 3 (plus Saturday's volunteers) stay the people to recognise.

## The list (priority order)
| # | Dataset | What it gives | Access (checked today?) | Size / ids | Use |
|---|---|---|---|---|---|
| 1 | Market-1501 | 6 cameras, 751 train + 750 test identities, pedestrian boxes; the domain `osnet_x0_25_market1501.pth` was trained on | Official hosting not re-checked. HF mirrors exist (`aveocr/Market-1501-v15.09.15.zip`, not gated, **no licence stated**: a third-party upload of a research-only dataset, prefer the official source or torchreid's downloader; checked on the Hub listing only) | ~32 k boxes | Impostor/distractor identities for FAR; robot-view emulation (below); sanity check that our pipeline reproduces known OSNet numbers |
| 2 | MSMT17 | 4 k identities, 15 cameras, indoor and outdoor, lighting changes; closest to the domain-general `osnet_ain_x1_0_dg.pth` | HF mirrors listed (`ThanosNagda/msmt17-reid-dataset`, `xianpeijie/MSMT17_V1`, both not gated, **no licence stated**); the official release normally needs a request (not checked today) | ~126 k boxes | Larger impostor pool, cross-camera and lighting stress |
| 3 | LTCC (long-term clothes change) | 152 ids, 17,119 images, 12 cameras, 91 people change clothes (5 outfits on average) | Verified page (naiq.github.io/LTCC_Perosn_ReID.html): needs a signed Database Release Agreement e-mailed to the authors; Market-1501-style folders | 17 k | Clothes-change test: tells us how much OSNet leans on clothing |
| 4 | PRCC | clothes change with a single cross-view pair per person | Google Drive link on the paper list (github.com/wangxiao5791509/Cloth_Change_Person_reID_Paper_List); terms not checked | ~33 k | Optional second clothes-change set |
| 5 | CUHK03 | 1,467 ids, 2 cameras, detected and hand-labelled boxes | Not checked | ~14 k | Optional: detector-box noise |
| 6 | UAV low-altitude re-ID (HF `Mikiee/...`) | CC BY 4.0 (checked on the Hub), but aerial view | Not gated | 1-10 k | **Not recommended**: wrong geometry (looks down, we look up) |

Skip: DukeMTMC-reID (withdrawn by its authors, not checked today), Celeb-reID (celebrity photos scraped from the web, privacy and licence unclear), any scraping of photos of people from the web or social media (no consent).

## Not on the list because it does not exist (as far as we found)
No public re-ID set has a camera 0.10 m high looking up at a person 1.2-3 m away. Emulate it from Market-1501/MSMT17 crops instead: keep the lower 50-70 % of the box, add the keystone/tilt warp of a 10-20 degree upward view, downscale to the 40-80 px heights we see at 2-3 m, then compare rank-1 and the ROC with the unmodified crops. This measures how OSNet degrades in our view; it does not replace Saturday's real data.

## Plan once downloaded
1. Gallery = our 3 members (door 11-14 session, plus Saturday's data); impostor queries = 500+ Market-1501/MSMT17 identities. Pick the cosine threshold on the calibration partition, report TAR and FAR on the held-out one; whole datasets stay on one side (no identity in both).
2. Emulated robot view (above) against the clean view, both OSNet models, then re-run `python -m tools.evaluate_reid` with at least 3 gallery identities (the team; `min_eval_identities` was lowered from 5 on 2026-12-05) so `enough_identities` is true.
3. Record the numbers and the licence/terms per dataset in `docs/Research References.md`.

## Data we already have and can use now (no download)
- `data/door_recog/door_1114` (DQK, HNHL, KR, 1.8/2.4/3.0 m, front and back): used today (417 crops in `data/reid_existing_1127/`).
- `data/D4` walking negatives (DQK and HNHL from the robot's own 0.10 m camera, 35 k frames) and `data/D4_lunges`: person boxes are already in the pose passes. Identity needs a label per pass (segment 4 has two people crossing), so this waits for Saturday's labelled passes or a hand-labelled track.
- The 10-28 cafe session (`data/D2/1028`) has no usable body frames (face close-ups).

# Second survey (2026-11-27, four research agents)
Full tables with the verification status per row (OPENED / PARTIAL / UNVERIFIED) are in the scratchpad `research5/` folder of the session (about 70 re-ID sets, about 25 lunge/motion sources, about 40 community and synthetic sources); this section keeps what matters. Common finding: **no public dataset has a camera at 0.10 m looking up** (every real re-ID set is CCTV 2-6 m high looking down; HARPER is the lowest real robot data, 0.59 m). So the plan is to render or warp public data into our view, and to test on our own recordings.

## Download order at home (re-ID)
1. **PersonX** (MIT; 1,266 Unity identities, 36 viewpoints, 6 backgrounds; ships 3D models and the Unity capture project, Unity 2018.1.8f1 is old; data on Baidu and Google Drive; https://github.com/sxzrt/Instructions-of-the-PersonX-dataset). The only route to real low-camera test images: render a camera at 0.10 m, pitched 10-20 degrees up, 1.2-3 m range.
2. **Market-1501** (1,501 ids, 32,668 boxes, 6 cams; http://www.liangzheng.org/Project/project_reid.html; no licence text on the page) plus **Market-1501 Attribute** (27 per-identity attributes: stratify by clothing colour). Impostor pool and base for the lower-body-crop emulation.
3. **MSMT17** (4,101 ids, 126,441 images, 15 cams): official page blocked when checked, request route unconfirmed; the Hugging Face mirror `ThanosNagda/msmt17-reid-dataset` (88,320 rows, 1.79 GB, no licence) is a stop-gap, prefer the official copy.
4. **RandPerson** (Apache-2.0; 8,000 synthetic ids, 1.8 M images; Drive has a 132 k subset, Baidu the full set) and **UnrealPerson** (Apache-2.0 code, more than 6,000 ids; data licence unstated): synthetic pretraining and impostor pool, domain gap.
5. **PRCC** (221 ids, 33,698 images, 3 cams; direct Drive/Baidu; academic use only) and **LTCC** (signed agreement, see above) for clothes change; **DeepChange** (1,121 ids, 17 cams over 12 months; signed agreement from an institutional e-mail, links last 24 h, faces blocked in publications) only if long-term clothes change matters.
6. **PKU-Reid** (114 ids, 8 orientations each incl. back/side, 128x48, CC BY-NC-SA 4.0) and **GRID** (250 pairs + 775 distractors, low resolution, open zip): small stress tests for orientation and quality; GRID's distractors are good for open-set FAR.
7. Others verified: iLIDS-VID (300 ids, research only), LaST, NKUP, VC-Clothes, Celeb-reID (research only; web-scraped celebrity photos, low priority).
- **Withdrawn/unusable:** DukeMTMC and DukeMTMC-VideoReID (withdrawn), Occluded-DukeMTMC (needs the Duke zip). Cross-modality and aerial sets (SYSU-MM01, RegDB, UAV sets) are wrong for us. "SynPeople" was not found.
- **Unverified leads:** AveRobot (111 people, 8 cams, human-robot interaction, robot-height lead; author pages failed; the 120-150 cm figure comes from a search summary only, check the paper https://www.scitepress.org/Papers/2019/76909/ before relying on it); MARS, PRID2011, LPW, RAiD, VIPeR, Airport pages failed; COCAS request-only.

## Fisheye and view emulation (no download, runs on the CPU)
- **FED fisheye warp** (Pham et al., ICCVW 2025 AI City; r_c = f*tan(r_f/f); code SKKUAutoLab/AIC25 Track 04, licence unchecked) and **Synthesis-AI-Dev/fisheye-distortion** (MIT, OpenCV fisheye model): warp Market/MSMT crops and COCO images, map boxes and keypoints with the same transform. Use our own `calib/camera.json` for the distortion parameters.
- Pose and detector robustness: COCO-WholeBody (CC BY-NC 4.0), Halpe-FullBody, CrowdHuman (non-commercial, no image redistribution), WiderPerson, Open Images V7 person boxes.
- Multi-camera real identities for 3-10 people: **EPFL multi-camera pedestrians** (indoor Laboratory 4 and 6 people, Terrace up to 7, Campus, Passageway; research use) and WILDTRACK (7 HD cameras, about 20 people, licence unstated).

## Lunge and motion data
- **HARPER** (17 subjects, 607 sequences, over 60 k frames; Walk+Crash, Walk+Stop, Walk+Avoid, Walk+Touch, Walk+Kick, Walk+Punch; 21 3-D OptiTrack joints; side cameras 0.59 m, gripper 0.76 m; open OneDrive link on https://github.com/intelligolabs/HARPER; paper CC BY 4.0, repo GPL-3.0, no data licence). Project the 3-D joints into a virtual 0.10 m upward camera: walking negatives, sudden approaches and walk-and-stop in one set.
- **Motion capture to render lunges:** AMASS (11 k+ motions, registration), BABEL labels (lunge/thrust labels not confirmed on the page), CMU Mocap (free, also inside AMASS), Harmony4D (fencing, karate, MMA; open on Hugging Face `Jyun-Ting/Harmony4D`, no licence stated), BoxingVI (6,915 punch clips, COCO keypoints, side/broadcast views).
- **NTU RGB+D 60/120** (A50 punch/slap, A51 kick, A52 push, A106 hit with object; chest-height Kinect; request form needing a faculty supervisor; terms forbid releasing anything derived from it): private comparison set only.
- Not worth it: RWF-2000 (videos unavailable), CCTV-Fights, UCF-Crime, Hockey/Movies Fight, SCVD, UT-Interaction (high CCTV or no skeletons, restrictive or no licence); Kinetics-700 (classes not checked); Human3.6M (walking mocap, access route unconfirmed); HDM05, MADS, UTD-MHAD pages failed.

## Licence decision (DQK, 2026-11-27)
SMPL-X-derived data (BEDLAM, AGORA, AMASS renders, own Blender renders) is **in scope**: this is a course project, non-commercial, not a surveillance product. The SMPL-X licence (https://smpl-x.is.tue.mpg.de/modellicense.html) allows non-commercial research and education; its text excludes "surveillance" use, so the report says "academic use only, course project". Datasets with no licence stated are treated as usable for this coursework. Still true whatever the licence: no redistribution (many terms forbid it), data stays under `data/` (gitignored), request-form and signed-agreement datasets still need the form. BEDLAM's Unreal path needs a workstation beyond the RTX 4050 laptop; its data and Blender renders of a few hundred frames are the realistic scale. GTA-Human is 549 GB: skip.

## Robot-eye, frontal-walk and fisheye sets (fourth agent)
Finding: every fisheye set found is overhead (ceiling) and no page states a robot camera height; the value is robot-eye views, frontal-walk identity sets and distortion examples. Full table (20 rows) in the scratchpad `research5/robot_fisheye_datasets.md`.
1. **HARPER** (already in the lunge list): the repo script `download/harper_only_3d_downloader.py` and an OneDrive link on https://intelligolabs.github.io/HARPER/; the 3D-only download has no robot images and the external RGB videos are a separate item, so check the file list before planning on robot RGB.
2. **JRDB** (register at jrdb.erc.monash.edu.au/register, licence not stated): re-assessed, it is more than walking negatives: 3,500+ time-consistent tracks, JRDB-Pose (600 k 2D skeletons), 5 cylindrical robot cameras plus a top spherical fisheye. Re-ID only within a sequence (no cross-day identities stated); camera height not stated. Use for robot-eye keypoints and occlusion.
3. **BIWI RGBD-ID** (50 subjects, two frontal walks toward a Kinect, 28 people re-recorded on another day, RGB + depth + skeleton): best fit for "identity plus walking toward the camera", but access is **unverified** (the UniPD pages returned 404).
4. **KS20 VisLab** (20 walkers, 5 views incl. frontal, 300 Kinect v2 skeleton sequences): request by e-mail, terms "proprietary and confidential".
5. **SCAND** (8.7 h, Jackal and Spot among pedestrians, Dataverse doi:10.18738/T8/0PRYRH, no person labels, no licence stated): low robot-eye walk-near negatives we would label with our own detector.
6. RGB-D People Freiburg (Kaggle mirror, CC BY-NC-SA 4.0, Kinect tower at about 1.5 m, walking only); DanceTrack (annotations CC BY 4.0, videos non-commercial, HF `noahcao/dancetrack`): ID switches with identical clothing; CEPDOF / WEPDTOF / HABBOF (overhead fisheye, form-based, non-commercial): distortion examples only; BOMNI (omni camera on a room wall, download link unverified); MOT20 (CC BY-NC-SA 3.0).
7. **Follow-Bench 2.0** (synthetic Unreal Engine, 52 humanoid actors): the only route to a camera at exactly 0.10 m if the height is configurable; not confirmed, the paper says the platform "will open-source", licence unstated.
- Still rejected: TBD (top-down trajectories, no appearance identities; release link redirected). Not found: person-following robot datasets with released labels and any HRI "approach a robot" set with identities.

# Download tasks (at home)
`python -m tools.fetch_public_data --list` prints every entry below with size and route; `python -m tools.fetch_public_data <name> ...` downloads the Hugging Face and Google Drive ones into `data/public/<name>/` (gitignored); manual entries only print the steps. Sizes read from the Hugging Face API on 2026-11-27 (nothing downloaded yet; `--dry-run` shows the plan).

| Task | Name in the tool | Size | Route | Blocker |
|---|---|---|---|---|
| 1 | `market1501` | 0.15 GB | Hugging Face mirror, direct | none (mirror, no licence stated) |
| 2 | `msmt17` | 2.56 GB | Hugging Face mirror, direct | none |
| 3 | `osnet_weights_extra` | 0.07 GB | same mirror (OSNet MSMT17 and multi-source checkpoints) | none; compare with `weights/` |
| 4 | `personx_models` | not checked | Google Drive ids from the PersonX README (3D models, 6 backgrounds, images) | Drive quota; Unity 2018.1.8f1 to render a 0.10 m camera |
| 5 | `randperson_subset` | not checked | Google Drive (132 k-image subset; full set on Baidu) | none for the subset |
| 6 | `pku_reid` | small | Google Drive, may need a resource key | possible Drive prompt |
| 7 | `dancetrack` | 17.7 GB | Hugging Face, direct | disk and time; only if ID-switch stress test is wanted |
| 8 | `harmony4d_sword2_test` | 8.8 GB (whole set 352 GB) | Hugging Face, one split only | disk |
| 9 | `harper` | not checked | clone repo, `download/harper_only_3d_downloader.py`; OneDrive link on the project page | 3D only, no robot images |
| 10 | `amass_babel`, `cmu_mocap` | large | register (free) at amass.is.tue.mpg.de / babel.is.tue.mpg.de | registration |
| 11 | `ltcc`, `deepchange`, `ntu_rgbd` | 5-6 GB (NTU60 skeletons) | signed agreement or request form (NTU needs a faculty supervisor) | needs the form and an institutional e-mail |
| 12 | `prcc`, `jrdb`, `epfl_multicam`, `scand`, `boxingvi`, `unrealperson`, `clonedperson` | not checked | links in the table (Drive, registration, Dataverse) | Baidu-only parts need an account |
Total of the direct items 1-3, 5, 8 about 12 GB; everything direct about 30 GB (disk free on D: 166 GB when checked).

## Free CPU tasks that need no download
- Fisheye warp of Market/MSMT/COCO crops with `calib/camera.json` (FED warp, r_c = f*tan(r_f/f), or OpenCV fisheye model): emulated robot view for `tools.evaluate_reid`.
- Project HARPER 3D joints into a virtual 0.10 m upward camera (walking negatives, walk-and-stop, punches/kicks).

## Download status 2026-11-27 (evening)
- Done: randperson_subset (1.4 GB, extracted: 132,145 jpg, 8000 ids, plus point txt), personx_models (models 2.24 GB, backgrounds 1.88 GB, images 0.19 GB, not extracted), market1501 (extracted), msmt17 (zip), osnet_weights_extra, pku_reid (via OpenXLab, 1824 png, 114 ids, 128x48), Market-1203 zip (8569 jpg, from the Drive link, in data/).
- Not yet: dancetrack 17.7 GB, harmony4d_sword2_test 8.8 GB, all manual entries.
- First result: reports/DoanQuocKien/week-08/reid_emulation/README.md (robot-view emulation cuts rank-1 from 0.69-0.90 to 0.23-0.30).
