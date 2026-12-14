# External data and methods for strike (lunge) detection, 2026-12-14 (issue #167, research only, nothing trained)

Problem: detect a person's aggressive forward lunge/strike toward the low 160 deg fisheye camera early enough to evade (recall >= 90 %, <= 1 false trigger per 5 min, latency <= 150 ms). Our data: 36 lunges, 7401 s of negatives; best held-out rule 0.64 recall at 1.38 FT / 5 min (`strike_research_1214.md`).

Honest summary: no public dataset has "person lunges at a low, forward fisheye camera". The closest are (a) NTU RGB+D two-person classes (punch/slap, kick, push, walk towards) with ~900 samples per class, (b) HARPER (people punch/kick/touch a quadruped robot, low viewpoint, mocap skeleton), (c) boxing/fight video. They can supply many more examples of the arm/body motion, not the camera geometry. Use them to pretrain a pose-sequence model; the closing-range cue (box height growth + bottom-edge drop) must still come from our own data or from synthetic viewpoint augmentation.

## Candidates

Viewpoint match: H = high, M = medium, L = low relative to "low, forward, wide-angle, target walks/lunges toward the camera".

| name | what it gives | licence / access | size | viewpoint match | downloaded | path |
|---|---|---|---|---|---|---|
| NTU RGB+D 60/120 (PYSKL pre-extracted skeletons) | 2D COCO-17 HRNet keypoints (`ntu120_hrnet.pkl`) and Kinect 3D joints (`ntu120_3danno.pkl`) for all 120 classes. Relevant: A50 punch/slap, A51 kick, A52 push, A59 walking towards, A60 walking apart, A106 hit with object, A111 step on foot (negatives: all single-person classes, A8 sit down, A9 stand up). ~900-950 samples per class (3 camera views of each performance) | NTU: research-only, official form at rose1.ntu.edu.sg; PYSKL files are a public mirror (code Apache-2.0); course use fine, no redistribution | 1.24 GB + 2.08 GB | M: 3 fixed Kinect views at ~1-1.3 m height, subject 2-3 m away, frontal views exist (camera 2/3 at +-45 deg, camera 1 frontal). 2D keypoints are COCO-17, the same layout as our yolov8-pose. No fisheye, no low camera | yes (see below) | `data/ext/ntu_pyskl/` |
| RWF-2000 (sliced mirror, HF `A1mal/RWF-2000-Dataset`) | 2000 five-second surveillance clips, Fight / NonFight, train + val | original: research use, request form; HF mirror tagged MIT (not the original owner's grant), course use only | 2.6 GB | L: elevated CCTV, many people, fights not directed at the camera. Useful only to harvest punch/swing frames with yolov8-pose or as hard negatives (crowd motion) | yes | `data/ext/rwf2000/` |
| HARPER (Univ. Verona / Glasgow, IROS 2024) | 17 subjects, 15 actions with Spot; 10 contact actions incl. punches, kicks, soft touches, staged collisions; 120 Hz OptiTrack 21-joint 3D skeletons (<1 mm), Spot stereo/gripper RGB-D from ~0.5 m height, pose forecasting benchmark | code GPL-3.0; data on a OneDrive share, no scripted download (the `download/harper_downloader.py` is stated unmaintained; the 3D-only downloader named in the README does not exist on main) | not stated (3D-only is small, RGB-D large) | H: best viewpoint match in the literature (low robot, person striking toward it). Skeleton only gives 3D, we must project it | NO, browser download needed (link in the repo README "Dataset download") | -- |
| HUI360 + SSUP-HRI (FG 2026) | 99 recordings from a mobile robot, ViTPose COCO-17 + Sapiens keypoints per detection and "interaction (approach to touch)" labels, 1M annotations | HF `rlorlou/HUI360` open; raw video gated, academic + GDPR form | CSV 10 MB - 3 GB each, about 100+ GB in all | M: robot-mounted, people approaching and touching, but friendly, 360 deg equirectangular, no strikes. Good source of approach-vs-pass-by NEGATIVES with poses | no (size; smallest CSVs 10-30 MB could be taken for negatives) | -- |
| Real Life Violence Situations (HF `34data/real-life-violence`) | 2000 YouTube clips fight / non-fight | Kaggle original, no explicit licence; HF mirror | 1.9 GB | L | no | -- |
| XD-Violence, UBI-Fights, Hockey Fights, UCF-Crime | violence clips, weak labels (video-level or coarse timing) | various research-only | XD ~ 100+ GB, others 1-10 GB | L (CCTV or broadcast) | no | -- |
| BoxingVI (arXiv 2511.16524) | 6915 punch clips, 6 punch types, from 20 YouTube sparring videos, multi-modal | links / authors' release; check licence before use | not checked | L-M (boxer facing a camera or a partner, sometimes frontal; punches thrown at partner, not camera) | no | -- |
| Kinetics-700 "punching person (boxing)", "punching bag", "slapping", HMDB51 "punch", UCF101 "Boxing" | many web clips | research URL lists; videos need yt-dlp, many dead links | tens of GB | L | no | -- |
| AMASS / BABEL / HumanML3D (SMPL-X motion capture with "punch", "lunge", "fencing thrust", "step forward" labels) | thousands of mocap sequences that can be rendered or projected from any virtual camera, so the low forward fisheye viewpoint can be generated | AMASS: registration, non-commercial research (allowed by team note); BABEL labels CC BY-NC | AMASS ~ 20 GB, we need a few GB | H once rendered (we choose camera: height 0.10 m, fisheye model of our calibration), but domain gap in appearance; only skeleton projection (no rendering) is needed for a pose-sequence model | no (needs account) | -- |
| Mixamo animations (punch, jab, lunge, boxing idle, fencing) | retargetable clips, free with an Adobe account | royalty-free for use; not for redistribution of the clips | MBs | H as above | no (login) | -- |

Methods literature found (not datasets):
- Online skeleton action detection and early recognition: JCR-RNN (Li et al., 2016), InfoGCN++ (TPAMI 2024, predicts the future for online recognition), Ma et al. "Encouraging LSTMs to anticipate actions very early" (monotone detection score loss), CGAP2, PYSKL / PoseC3D (2D keypoint heatmaps, strong with noisy 2D pose, which is our case).
- Pose-anchored flow for earlier anticipation in HRI (PoseOFF, arXiv 2608.25495): local flow around joints, avoids full-frame flow; interesting for the Jetson.
- HRI anticipation from a robot viewpoint: HUI360 baselines, FRPR (arXiv 2610.12245): reports that simple box geometry and tree ensembles stay competitive with pose networks, and that "person faces the camera" transfers across robots while head pitch reverses. This matches our own finding that geometry beats pose.
- Monocular looming and time to contact: tau = s / (ds/dt) from box scale (our height-growth gate is this), refinements in "Forecasting Time-to-Collision from Monocular Video" (arXiv 1903.09102) and the indoor pedestrian TTC work (PMC8321334).
- Humanoid boxing defense (arXiv 2612.08611): punch time to contact down to 0.37 s, which is the reaction budget scale we face; needs depth, we have none.

## Downloaded (all under `data/ext/`, gitignored, never committed, no frames or faces in reports)

See the "Download status" section at the end for final sizes and a structure check.

## Algorithm proposals, ranked by expected gain

1. Pose-sequence classifier pretrained on NTU, fine-tuned on our 36 lunges (expected gain: medium-high for recall, uncertain for false triggers).
   - Data: NTU120 HRNet 2D keypoints (COCO-17) of A50, A51, A52, A106 as positives (one actor of the pair is the aggressor, the other only receives; use the pair member that moves, pick by wrist or ankle speed), A59 walking towards, A60 walking apart, and all single-person classes as negatives. Our 36 lunges plus 7401 s negatives for fine-tuning (our keypoints from the same yolov8-pose at 20 fps).
   - Model: small 1D-TCN or GRU over 8-12 frames (about 0.4-0.6 s) of keypoints normalised by box height and centred on the hip, plus 2 geometry channels (box height and bottom edge, as ratios). Trained with the Ma et al. early-detection loss so the score rises monotonically from lunge onset. Runs in under 1 ms, fine for the Nano.
   - Why first: it is the only option that uses the external data directly and costs one afternoon. Our logistic regression failed partly from 36 positives and a label-protocol mismatch; ~2000 external positives address the first.
   - Risks: NTU actors punch at a partner, not at the camera, arm swing dominates, while our target steps forward; yolov8-pose on a fisheye image at the edge is noisier than NTU's HRNet; NTU labels cover the whole action, not the onset, so "early" must be derived (first 0.3 s after the lead-limb speed exceeds a threshold). Evaluate on the existing 3-fold protocol; the external data only ever enters the training side.

2. Closing-speed / looming from box scale plus range prior, with synthetic viewpoint augmentation (expected gain: medium; best latency).
   - Data: our 36 lunges + AMASS/BABEL or NTU 3D skeletons (`ntu120_3danno.pkl`) projected through our own fisheye model at camera height 0.10 m, with the subject translated toward the camera at 1-3 m/s (lunge) vs 0.5-1.4 m/s (normal walk, A59), to learn a threshold surface on (tau, bottom-edge drop, distance) instead of hand-tuned values. Negatives: walking-in events (D6/D7) already in our set, which are the main false-trigger source.
   - Model: closed-form time-to-contact tau = h / (dh/dt) from the tracked box height, with a Kalman velocity estimate that is NOT smoothed away (the 12-11 finding), plus the ground-distance formula from the camera pose. Trigger when tau < threshold AND closing speed > walking maximum for that range. This is the gate rule made physical and range-aware; the synthetic data decides the thresholds.
   - Risk: people walking toward the camera at 1.4 m/s already look similar at 1.5 m; the discriminating signal is the speed increase over a short horizon (acceleration), which is noisy at 20 fps. The synthetic projection needs a calibrated fisheye model; tilt changes when the robot moves (memory note).

3. Temporal model on box + pose sequences with HRI-style pretraining on HUI360 / HARPER (expected gain: uncertain, highest effort).
   - Data: HARPER 3D skeletons of punches, kicks and touches projected from a low camera (needs the manual download), HUI360 CSV subsets as approach-without-strike negatives, our data for fine-tuning.
   - Model: gradient-boosted trees or a small transformer over 1 s windows with features: box scale rate, bottom edge, skeleton extent, facing-camera flag (the one cue FRPR reports as transferable), wrist speed. FRPR suggests trees remain competitive, so start with LightGBM before any network.
   - Risk: HARPER data not yet in hand; HUI360 is a 360 deg view; both are ordered by effort not by promise. Would only be done if 1 and 2 show headroom.

Evaluation rule for all three: the existing leave-recordings-out folds A/B/C, external data only on the training side, same harness semantics (EVADE entries, 1.4 s refractory), report recall with Wilson and false triggers per 5 min with Garwood intervals. The target (>= 90 % recall at <= 1 FT / 5 min) needs about 33 of 36 lunges, so a gain from 23 to 28+ at equal false triggers is the first checkpoint, not the final answer.

## Risks (domain gap)

- No dataset has the camera geometry: height 0.10 m, forward, 160 deg fisheye, person at 1-3 m. External skeletons only teach arm and body kinematics. Fisheye distortion of keypoints at image edges is absent from every candidate; a person at 1 m from a 0.10 m camera is seen from below, truncated at the legs or head.
- Label semantics differ: NTU "punch/slap" is two people facing each other, mostly arm motion at arm's length; our positives are a step-and-lunge toward the camera. Early onset times must be derived, not read from the labels.
- yolov8-pose keypoints are noisier than NTU's HRNet-on-Kinect-RGB 2D annotations and use different joint confidence behaviour; running yolov8-pose on rendered or video data narrows this but adds work.
- Negatives matter more than positives for the false-trigger target: people entering the frame and walking toward the camera (D6/D7). External data adds almost none of that (only A59 and HUI360 approaches), so negative mining on our own long recordings stays the limiting factor (7401 s = 123 min is only about 25 five-minute windows, and the 1 FT / 5 min target cannot be measured to better than +-0.4 with that).
- Licences: NTU and RWF-2000 are research-only datasets obtained here from public mirrors; use for the course project only, no redistribution, do not commit, do not put clips or frames in reports. HARPER code is GPL-3.0, the data terms are not stated in the repo.
- Even a perfect classifier cannot beat the reaction budget: from lunge onset to contact is roughly 0.3-0.5 s at this range, so with 150 ms latency plus 227 ms measured onset delay, recall at the speed of evasion may be bounded regardless of the model (open question for the team, not tested).

## Recommended first experiment

Proposal 1, box-and-pose TCN pretrained on NTU120 (A50/A51/A52/A106 vs A59/A60 and single-person classes, 2D COCO-17 keypoints from `ntu120_hrnet.pkl`), fine-tuned on our folds. Steps: (1) load the pkl, select the classes, normalise keypoints by hip centre and torso height, 12-frame windows at 20 fps (resample from 30 fps); (2) pretrain, check it separates A50-52 from A59/A60 on NTU cross-subject split; (3) fine-tune on the training folds of our data, scoring on the held-out unit with the existing harness; (4) compare against the 23/36 at 1.38 FT / 5 min gate row, and run the gate AND model ensemble as the second row. Success criterion for continuing: >= 28/36 at <= 1.4 FT / 5 min out of fold. If it only matches the gate, stop and take proposal 2, and in that case record more lunges and long negatives, because the data limit is ours, not external.

## Download status (2026-12-14)

- `data/ext/ntu_pyskl/ntu120_hrnet.pkl` 1,238,461,428 B (1.24 GB) and `ntu120_3danno.pkl` 2,079,477,249 B (2.08 GB): byte counts match the server Content-Length. Source: download.openmmlab.com/mmaction/pyskl/data/nturgbd/.
- `data/ext/rwf2000/` 2.5 GB, git clone of HF `A1mal/RWF-2000-Dataset` (2002 files, LFS filtering finished).
- Total about 5.8 GB. HARPER and HUI360 not downloaded (see table).
- UNVERIFIED: the pkl contents (class counts, keypoint layout) were not opened, because unpickling an untrusted download was refused by the permission check. Open them in a sandboxed or restricted unpickler first; the class ids quoted above (A50-A52, A59, A60, A106) come from the NTU class list, not from the files.
