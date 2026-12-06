# Body re-ID data collection (D3b), Saturday 2026-11-28 and after

Why: OSNet (`config.toml` `[reid]`, `osnet_ain_x1_0`, provisional) has never been scored on our camera. The robot looks up from 0.10 m, so crops show legs and torso, often no head; only 23 of 125 earlier crops were usable. Target: rank-1 >= 85 % with a threshold picked from an ROC (`docs/Implementation Plan.md`, C4).

## Who and consent
- DQK, HNHL, KR only (decided 2026-12-05 by DQK: no outside volunteers; the plan's earlier requirement of >= 5 identities is now >= 3 and is reported as a limit). Consent first (faces and bodies); the data stays in `data/`, never committed or uploaded.
- Each person wears the same clothes for the whole of session 1.

## Sessions (a whole session goes to either calibration or test, never both)
- **Session 1 (calibration):** every person.
- **Session 2 (test):** the same people after a clothes change (jacket on or off, different top if possible), later the same day. Without a clothes change the test is optimistic (say so in the report if it is skipped).

## Per person, per session (robot camera on its lane, motors off, R1 not needed)
1. **Gallery pass** (role gallery, ~20 s): stand at 2.4 m, slow quarter turns (front, left, back, right), 5 s each.
2. **Query passes** (role query, ~2 min): walk toward the robot 3.0 -> 1.2 m, then away, 4 times; keep arms natural, bag in hand once.
3. One **two-person crossing** (~30 s) with a second person from the same session: gives the confusion cases (ID switches).
Record one continuous recording per session with `tools.record`; write the start/end and the person's name in `segments.csv` (`start,<identity> <pass>`).

## From recording to numbers
1. Pose pass (same tool as D4) gives the person boxes: `tools.detect_lunges` machinery, or any per-frame YOLO pass writing `strikes.jsonl`.
2. `labels.csv` (header `t_start,t_end,identity,session,entry_id,camera,partition,role`), one row per pass; `entry_id` unique per pass.
3. `python -m tools.reid_export --recording <rec> --pose <pose> --labels labels.csv --out data/reid_<date> --every 4`
4. `python -m tools.evaluate_reid` on that `manifest.csv` (session-held-out ROC; compare `osnet_ain_x1_0` with `osnet_x0_25`).
5. Report rank-1 on test, the ROC from calibration, and the chosen threshold; label the GPU and the camera.

## Check before leaving
- Each identity has >= 150 usable crops in both sessions (the export keeps only single-person frames with the box clear of the border).
- Every pass appears in `segments.csv`; the recording backed up in a second folder.
