# Checklist Saturday 2026-12-19 (room 08:00-16:00; HNHL from 08:00, KR from 10:00)
Plan with details: `docs/Session Plan 2026-12-19.md`. Claude runs the commands; tick a line when it is true, not when it was said.

## Tonight (DQK, before sleep)
- [ ] Sentry battery charging (read `python -m tools.jetbot_status auto` in the morning: >= 11.4 V or charge), gamepad charged
- [ ] Tower: both GENUINE cells charged and measured at rest (4.1-4.2 V each; the "Panasonic 4200 mAh" cells stay out), buck set to 4.9-5.1 V with the pack, pack wired, USB OFF
- [ ] Multimeter in the bag (DCV 20 range), 10 ohm 5 W resistor if bought (optional)
- [ ] Foam padding for the Sentry front + a soft pad for the lunger's hands
- [ ] 0.6 m floor tape, a roll of tape for marks, laptop charger, power strip
- [ ] Laptop: sentry env works (`python tools/check_env.py`), `JETBOT_PASSWORD` set, laptop Wi-Fi power-save fix still on (12-10), phone hotspot ready (2.4 GHz)
- [ ] D: has 20 GB free for raw frames (`data/session_1219`), nothing else heavy running
- [ ] Tell HNHL: 08:00, enrolment at the door (face the Tower at 2 m, hair and glasses as on the day); KR: 10:00, plain jacket, not in any whitelist
- [ ] The room is the same classroom as 12-15 (door range `ref_range_m` 1.96 m in `data/entrance/class_door/entrance.json` is for that door; another room: measure it again before the full loop)
- [ ] Not committed or pushed: `calib/camera_pose_tower_*.json`, frames, faces

## Room 08:00 (setup, DQK + HNHL)
- [ ] Hotspot on, Sentry and Tower joined (`--ip auto`), battery read and noted
- [ ] Tower on (pack, USB off), ping answers (voltage readings and the 4 h recorder dropped, done at home)
- [ ] Tower pose: `sentry_ui` key T -> `calib/camera_pose_tower_1219_1.json`
- [ ] Gamepad armed (Start 1.5 s), R1 test with wheels off the floor

## Per block (pass = from the record, Claude reads it)
- [ ] 1a Door known: HNHL enrol 5/5 poses; HNHL and DQK each accepted >= 6 of 8 valid entries; raw video saved
- [ ] 2a Lock 4 x 45 s, target kept, switches per minute pooled (12-10: 2.67, target <= 1); search 2 x 40 s re-lock
- [ ] 3a Lunges HNHL x 10: automatic strikes counted from `strikes.json` (source), evade pulse executed
- [ ] 1b Door stranger: KR 10 entries, 0 accepted; scored entries counted; raw video saved
- [ ] 2b Crossing 2 enrolled (KR.npz in the folder) + 2 not enrolled (KR.npz parked, put back after)
- [ ] 3b Lunges KR x 10 + 5 min walking false-trigger count
- [ ] Break: verdicts read, reruns listed, Sentry charging
- [ ] 6 Reruns (what failed for a fixable reason), lunges up to 20 total, lock 4 x 90 s
- [ ] 7 Full loop x 2 (KR then HNHL as intruder), `ref_range_m` present in `data/entrance/class_door/entrance.json`
- [ ] 8 Dorm group LAST, only if time: D hug, E map + floor check, H sweet-spot, I repulsion

## Wrap 15:30
- [ ] `jetbot_status` final voltage noted, Sentry clean shutdown, charger plugged
- [ ] Backup: `robocopy data\session_1219 D:\CS532\classroom_1219_backup /E` (PowerShell)
- [ ] Evidence copy without frames or faces to `reports/DoanQuocKien/week-11/session_1219/`
- [ ] Return checklist in `docs/JetBot Notes.md` updated
