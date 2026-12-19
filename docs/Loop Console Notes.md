# Loop console notes (2026-12-19)

`python -m tools.loop_console` (`--dry-run` for stand-in processes). Operator window for the full loop: find door and place Tower, Tower watch decides who enters, Sentry chases the rejected person, the chase ends on a 30 s lost target, the 120 s cap, STOP, or R1 release. The Tower door-empty exit signal (`sentry/app/door_empty.py`, `monitor_door --exit-stop-file`) was removed from the console on 2026-12-19: leaving the Tower's view does not mean leaving the door (DQK); the code stays.

Status: logic tested (`tests/test_loop_console.py`, `tests/test_door_empty.py`), dry run reviewed by DQK on screen 2026-12-19 ("looks good"). Run on the Sentry and the Tower three times on 2026-12-19 (see below); the chase has not yet been verified against a real intruder.

## Later
- DONE 2026-12-19 (home): UI restyle, flat light theme (page background, flat coloured buttons, bordered panes, larger type); logic untouched, 17 console/preview/door-empty tests pass, dry run checked on a rendered screenshot of the window.

## Known limits (check at home)
- Stage 1 (`session_run`) has no clean-stop input: STOP kills its process tree; the robot's watchdog stops the motors.
- Tower URL comes from a network scan; type it if the scan fails. Tower serves one stream client: stage 1 and the Tower watch must not overlap.
- Each run records to `data/session_1219/loop_<time>/` (private, faces): events.jsonl, notes.jsonl, logs, door/, pursuit/, loop_summary.json with a to-do list.

## Full loop, 2026-12-19 (records: `data/session_1219/loop_134141`, `loop_140109`, `loop_140325`, `loop_140704`; private)
- Attempt 1 (`loop_134141`): stage 1 failed on the Tower-placement window (marker read 0.31-0.32 m, window was 0.20-0.30) and the Tower stream dropped 37 times in 230 s (5 fps). The chase never started: `--wait 900` is refused above 600 (fixed to 600). The "intruder left" exit signal fired 13 s after the rejection, not when the person left the door: removed (DQK). The chase now ends on 30 s lost target.
- Attempt 2 (`loop_140325`): placement passed (window now 0.15-0.40 m) but the Tower camera pointed at a wall corner, door inliers 7-10 against 60; the reader also died on a stream timeout and never reconnected (fixed: it reconnects; console shows the live Tower view and the inlier count).
- Attempt 3 (`loop_140704`): stage 1 first try failed ("distance bound ... range estimate still 2.27 m", not a console bug), second try STANDBY reached. Door: HNHL AUTHORIZED 0.49, KR REJECTED 0.17/0.16/0.20 plus 10 "no decision" entries. Bugs found in the log:
  1. The chase started 0.5 s after it loaded because R1 was still held, 20 s BEFORE anyone entered, and ran 120 s on nobody (43 % of it Tower-avoid manoeuvres). Fix: `pursue_live --go-file`; the console writes `go.flag` only when the Tower rejects the intruder.
  2. The 0.8 m door limit never applied: it sat after the Tower-avoid branch, which returns early, and the log had no pose columns. Fix: the clamp now also covers the avoid branch; `log.csv` has `pose_x_m`, `pose_y_m`, `door_limit`. Live DR pose not yet verified on the robot (replay does not integrate).
  3. Minor: `Finish` writes `loop_summary.json` several times (harmless). Battery 11.72 V at the chase start (12.44 V at 13:30): charge before the next session.

## Door log analysis of attempt 3 (`loop_140704/door/entries.jsonl`, written at home, no robot)
- 14 entries: 1 authorized (HNHL, P02), 3 queued as intruder (KR), 10 unresolved. No wrong decision.
- The 10 unresolved are person-box fragments with 0 face samples (9) or 2 samples (1), `end_trigger` person_gap, reason `insufficient_face_evidence`; none was scored against the whitelist, so none could be a false accept. The one with 2 samples (t=0 s) was HNHL before his entry, entry score P02 0.555.
- HNHL authorized: frame scores 0.56 / 0.49 / 0.44, entry score 0.495 against threshold 0.416 (margin 0.08; the last frame is 0.03 above). 53 `truncated_face` rejections at the door line.
- KR queued: entry scores P02 0.12 / 0.10 / 0.20, P01 0.17 / 0.16 / 0.20; best frame 0.24. The gap to the threshold is about 0.18, so the door separates HNHL from KR in this run; one run is not a rate.
- KR appears as three queued entries (t=43.6, 46.9, 78.1 s): tracker splits and re-entries, only the first became the chase target (`active_target`).
- Open: the HNHL margin is thin; more entries at the 2 m line are needed before any threshold change (DQK decides).

## Setup card (home, 2026-12-19; `tools/loop_setup.py`, `tests/test_loop_setup.py`)
- Missing steps found in the code: the console used a fixed Tower pose file (no registration, no warning if the Tower moved), a fixed door-view folder, never checked `ref_range_m` in `data/entrance/class_door/entrance.json`, the whitelist or the chase-target gallery, and never ran `jetbot_status` (live tools refuse below 11.4 V).
- The window now shows one row per registration with a dot (green = registered today or present, amber = DEMO or missing): Tower tilt, door view (Tower sweep), door range (Sentry eye), whitelist faces, chase-target gallery, Sentry battery. The DEMO set is what exists today: pose `camera_pose_tower_1219_1`, handshake `class_door_front`, `ref_range_m` 1.96 m, `wl_both`, `body_1219`.
- Buttons: Register Tower tilt (opens `tools.sentry_ui --mode tower`, press T, 4 faces, writes `calib/camera_pose_tower_<date>_<n>.json`; the console then uses the NEWEST pose file), Register door view (`tools.handshake_test sweep --name class_door_<MMDD>`, a new folder, the demo one is never overwritten; used once it holds 20+ frames), Re-scan, Check Sentry battery (also at start).
- [1] needs the door range; [2] needs tilt, whitelist and gallery (DEMO counts). Not automated yet: door range enrolment (`tools.enroll_entrance`, needs a taped distance, see `docs/ESP32-CAM.md`), face enrolment (`tools.enroll_door`) and the body gallery (`tools.build_body_gallery`): they need a person and choices, so the card only shows their status. NOT tested live: the two Register buttons (dry run only prints the command).
