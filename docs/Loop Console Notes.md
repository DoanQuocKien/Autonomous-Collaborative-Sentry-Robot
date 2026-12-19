# Loop console notes (2026-12-19)

`python -m tools.loop_console` (`--dry-run` for stand-in processes). Operator window for the full loop: find door and place Tower, Tower watch decides who enters, Sentry chases the rejected person, the chase stops when the Tower sees the door empty for 2.5 s after the intruder decision (`sentry/app/door_empty.py`, `monitor_door --exit-stop-file`, `pursue_live --stop-file`). Chase ends on 30 s lost target otherwise.

Status: logic tested (`tests/test_loop_console.py`, `tests/test_door_empty.py`), dry run reviewed by DQK on screen 2026-12-19 ("looks good"). NOT yet run on the Sentry or the Tower: the live exit signal with a real intruder decision and `pursue_live --stop-file` on the robot are untested.

## Later
- Make the UI look modern (DQK, 2026-12-19). It is plain tkinter now.

## Known limits (check at home)
- The exit signal is identity-free: a second person staying in the Tower view masks it; the chase then ends on the 30 s lost-target rule.
- If the Tower sees the door empty before R1 is held, the chase would stop at once (the console shows a red warning).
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
