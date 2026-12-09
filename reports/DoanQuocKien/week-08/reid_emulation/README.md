# Body re-ID on an emulated robot view (Market-1501, 100 identities), 2026-11-27

Setup: Market-1501 `bounding_box_test`, 100 random identities (seed 0), 1962 crops, session = camera (c1-c3 calibration, c4-c6 test),
first tracklet per identity = gallery, the rest queries, scored with `tools.evaluate_reid` (GPU laptop, default config weights).
Emulation (`build_market_manifest.py`, MODE env var): `lower` = keep the lower 60 %; `down` = 60 px height + JPEG q60; `fish` = person
re-projected through the calibrated equidistant fisheye (`calib/camera.json`) at a random bearing +-45 deg; `emul` = all three.
Not modelled: upward tilt, motion blur, real lighting. Emulation severity is an assumption, not a measurement.

| view | osnet_ain_x1_0 rank-1 | osnet_x0_25 rank-1 |
|---|---|---|
| clean | 0.686 | 0.903 |
| lower 60 % | 0.446 | 0.665 |
| downscale 60 px | 0.481 | 0.824 |
| fisheye warp | 0.560 | 0.800 |
| all three | 0.227 | 0.295 |

Caveats: osnet_x0_25 was trained on Market-1501, so its clean 0.903 is leaky; the clean gap to osnet_ain_x1_0 is not a model ranking.
`recommended_model` is null in every run (no run met the acceptance rule). 100 identities is a harder gallery than the 3-5 whitelist
people, so these are relative drops, not the expected rank-1 on the robot. Real robot crops are still needed (Saturday protocol).

## Update 2026-11-28 - pursuit model, clothes-independent model, masked robot view
Scripts in `scripts/` (run from the repo root with the sentry env; paths are edited at the top of each), tables in `results/`, checkpoints `results/osnet_x0_25_*.pth` (not for commit). Fixed epochs, no test-based selection; test ids are disjoint from every training id.

Cross-view rank-1 (door-style clean gallery vs robot-view query; 100 ids / random 5-id galleries):

| Model | Market | Market severe | MSMT17 | MSMT17 severe |
|---|---|---|---|---|
| ain_dg (deployed default) | 0.07 / 0.43 | 0.02 / 0.30 | 0.09 / 0.51 | 0.03 / 0.32 |
| x025 Market weights | 0.11 / 0.51 | 0.02 / 0.28 | 0.03 / 0.33 | 0.02 / 0.29 |
| x025 emulation fine-tune (Market only) | 0.63 / 0.92 | 0.22 / 0.71 | 0.06 / 0.39 | 0.03 / 0.32 |
| **x025 pursuit model** (`finetune2.py`, Market + MSMT17) | 0.59 / 0.90 | 0.30 / 0.79 | 0.20 / 0.68 | 0.11 / 0.56 |
| x025 clothes-independent (`finetune3.py`, clothing recoloured/greyed) | 0.54 / 0.90 | 0.35 / 0.82 | 0.09 / 0.54 | 0.06 / 0.48 |

Clothes masked in the robot view (`matrix_maskemul.json`): the clothes-independent model reaches 0.42 / 0.84 (Market) and 0.05 / 0.46 (MSMT17); the unmodified weights sit at chance (about 0.02 / 0.3). The gain does not transfer to MSMT17.
Door set (3 people, `results/ft3_door.log`): the clothes-independent model ranks perfectly (rank-1 1.000, AUC 1.000) but its calibration threshold gives TAR 0.75 at FAR 0.
Caveats: emulated robot view (no upward tilt), Market/MSMT17 are not our room, 5-id galleries mimic the whitelist; real robot-view labelled data (docs/ReID Collection Protocol.md) is still the deciding test for the 85 % rank-1 row.
