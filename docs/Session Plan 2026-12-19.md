# Session Saturday 2026-12-19 (DQK + HNHL + KR, Sentry + Tower, room 08:00-16:00)

Written 2026-12-15 evening from the 12-15 session log (`data/session_1215/session_log.jsonl`), `docs/Session Plan 2026-12-15.md` (what was dropped), the Tower stability records (`reports/DoanQuocKien/week-11/session_1215/esp32_stability/`) and `docs/Task Status.md`.
**Fixed 2026-12-16 (DQK):** the room is immersive 08:00-16:00 (8 h, so the long blocks below fit and the cut order is a fallback only); no outside volunteer; the thresholds are decided by the home tests (below), whatever suits the plan best; the foam padding is ready. Still open: that HNHL and KR are both there from 08:00 (assumed).

## How the day is run (changed on 2026-12-15)
**Claude orchestrates; the session window is no longer the controller.** On 12-15 the window started prompts without starting the tool (a whole run walked with nothing recording), launched the same step twice and lost a retried step's end event. This time:
1. **Announce, then ready.** Before every step Claude says in one line what runs, who does what, which hardware is needed (Tower / Sentry) and how long. The people reply "ready". Nothing starts before that.
2. **Claude starts the tool** (background process, or its own PowerShell window for the key-press tools: `pursue_live` key `e`, `explore_live`, `session_run` key `p`), then **checks that it records** before saying GO: process alive, output folder created, for the door `session.json` written (the models need about 12 s), for the Sentry runs `data/.../live_status.json` moving and R1 held. GO = three beeps plus the prompter text.
3. **People follow a countdown, not a person.** `tools/prompter.py` (to build before Saturday, 60 lines, one `cv2` window, shows the protocol from `tools.session_ui.PROTO`, starts on a trigger file that Claude writes only after step 2). The session window `tools.session_ui` is not used. `tools.sentry_ui` key T (Tower pose) stays.
4. **Claude reads the record, not the people.** After each run Claude derives the result from the files (`entries.jsonl`, `summary.json`, `strikes.json`, `log.csv`), says pass / fail / limit with the numbers, and appends it with `python -m tools.session_verdict --log data/session_1219/session_log.jsonl`. People only type what no file holds (contact yes/no, whether a person really walked).
5. **One thing at a time, no silent restarts.** Claude stops only processes it started (by id), never restarts a killed job without saying so, and never changes a threshold on the day (recommend, DQK decides).
6. **Raw frames and per-frame logs for every run** (`--save-raw`, `--save-frames`); faces stay in the gitignored `data/` and the local backup.

## Rules (unchanged from 12-15)
Battery `python -m tools.jetbot_status auto` at start, between long tests, end (>= 11.1 V OK, < 10.5 V stop; live tools refuse < 11.4 V: charge the Sentry and its gamepad the night before). The Sentry moves only while R1 is held after arming (hold Start 1.5 s); speed cap 0.3; never `--no-estop`; wheels-off for anything new. `--ip auto` everywhere. The Tower runs from the **genuine** 2-cell pack through the buck (USB unplugged); the new "Panasonic IRC18650 4200 mAh" cells are not used (fake, 12-15).

## Clock for the 8 h room (08:00-16:00), HNHL from 08:00, KR from 10:00 (DQK 2026-12-18)
| Time | Block | Who | Note |
| :-- | :-- | :-- | :-- |
| 08:00-08:20 | 0 SETUP | DQK, HNHL | battery, pose, e-stop |
| 08:20-08:50 | 1a DOOR known | DQK, HNHL | HNHL enrolment (hi-res), 8 HNHL + 8 DQK entries, `--save-raw` |
| 08:50-09:30 | 2a LOCK, no distractor | DQK R1, HNHL target | lock 4 x 45 s, then search / re-acquire 2 x 40 s |
| 09:30-10:00 | 3a STRIKE, HNHL lunges | DQK R1, HNHL | 10 padded lunges (DQK spots by eye and presses `e` only when the Sentry does not dodge) |
| 10:00-10:10 | KR arrives | all | brief, show the prompter |
| 10:10-10:35 | 1b DOOR stranger | KR, HNHL | KR 10 entries (not in any whitelist) at the Tower, `--save-raw` |
| 10:35-11:20 | 2b LOCK with distractor | DQK R1, HNHL target, KR crosser | crossing 2 enrolled + 2 not enrolled (KR.npz parked) |
| 11:20-11:50 | 3b STRIKE, KR lunges | DQK R1, KR, HNHL spots | 10 padded lunges, then 5 min walking false-trigger count |
| 11:50-12:30 | break + data check | Claude | every verdict read from the files, list of reruns; charge the Sentry |
| 12:30-14:00 | 6 RERUNS | as needed | what failed for a fixable reason: door runs, lunges up to 20, lock set of 4 x 90 s |
| 14:00-14:45 | 7 FULL LOOP x2 | all | KR intruder, then HNHL intruder (roles swap) |
| 14:45-15:25 | 8 DORM-GROUP, last priority | DQK | D, E, H, I in this order of value, only if the floor check (task E) passes and time is left |
| 15:25-15:30 | buffer | | |
| 15:30-16:00 | 9 WRAP | DQK | |

Battery: `jetbot_status` before 0, 2a, 3a, 2b, 6, 7, 8 and at the end. Stop below 10.5 V, live tools refuse below 11.4 V.

**Home results, 2026-12-18 (decide nothing on the day):** `person_confidence` stays 0.25 and `min_sharpness` 25 in the config. The 12-15 door videos hold no raw frames, so accept rates cannot be replayed; 12-15 numbers (`reports/DoanQuocKien/week-11/session_1215/person_conf_faceframes_1215.json`): with a face visible, a person box was found in 89 % of DQK frames at 0.25 (92 % at 0.15, 94 % at 0.10) but only in 31 % of the stranger's frames at 0.25 (41 % at 0.15, 50 % at 0.10, 66 % at 0.05). Lowering the floor helps the stranger case but does not fix it (the cause is not proven: the overlay video may show a tighter crop, or a different pose, for the stranger; compare the Saturday raw frames), and its cost (wrong boxes, false accepts) cannot be measured without raw frames. So: Saturday records raw frames for every door run, and the person floor (0.25 / 0.10 / 0.05) and the blur limit (25 / 20 / 15) are replayed offline on them; the config changes only if known accepts rise with no new stranger accept. The strike study stays as 12-15 recorded it (0 automatic strikes in 2 trials, the offline study says no rule meets the row): Saturday collects 20 trials.

## Time budget of the first pass (about 145 min of work + 25 % overhead + 30 min buffer = 3.5 h)
| Block | Min | Who | Content |
| :-- | :-- | :-- | :-- |
| 0 SETUP | 20 | DQK, HNHL, KR | battery, pose, e-stop |
| 1 DOOR | 30 | all three | HNHL enrolment (hi-res), 8 + 8 entries, KR as stranger 10 entries |
| 2 LOCK | 30 | DQK R1, HNHL target, KR distractor | lock 4 x 45 s, crossing 2 + 2 |
| 3 STRIKE | 22 | DQK R1, KR lunges, HNHL spots | 10+ padded lunges, 5 min walking false-trigger count |
| 4 DEMO | 28 | all three | search / re-acquire 2 x 40 s, full loop with KR as the intruder |
| 5 WRAP | 15 | DQK | battery, backup, evidence copy, shutdown |

**Cut order if time runs out (first to go first):** walking false-trigger count, search demo, full loop, crossing runs 3-4. Never cut: door entries, lock runs, lunges.

## Before Saturday (home, no robot)
| Who | Work | Why |
| :-- | :-- | :-- |
| Claude | build `tools/prompter.py` + one test; copy `data/session_1215/wl_dqk` to `data/session_1219/wl_dqk` on the day | countdown without the session window |
| Claude | person-detector confidence test on the saved door frames and the 12-15 lunge frames (offline, 0.25 / 0.15 / 0.10): do heads and chests get a person box and a face association | the stranger run had 43 of 45 records with no face |
| Claude | blur-limit study: accepted faces had sharpness median 33-42 against a limit of 25, the volunteer 20-24; measure accepts and false accepts at 25 / 20 / 15 on `raw.avi` of the next door run | `min_sharpness` partly measures skin texture |
| Claude | strike study on `lunge_1215_1/frames` (0 automatic strikes in 2 trials) and update `docs/Task Status.md` + `docs/Implementation Plan.md` from the 12-15 log | ledger |
| DQK | charge the Sentry battery, gamepad, both genuine cells (4.1-4.2 V), buy a 10 ohm 5 W resistor; foam padding for the Sentry front; 0.6 m tape on the floor; decide the two thresholds below | |
| HNHL / KR | confirm time and place; bring: foam pad (soft, 2 hands), second laptop not needed | |

**Decisions DQK takes before Saturday (Claude recommends after the home tests):** (1) `[door_live] person_confidence` 0.25 vs lower; (2) `min_sharpness` 25 vs lower (changes the false-accept claim: HNHL reviews). Neither is changed on the day.

## The day, step by step (what Claude runs; `$T` = Tower stream, found with `tools.session_runner.find_tower`, the IP changes)
### 0 SETUP (20 min)
1. `python -m tools.jetbot_status auto`; battery >= 11.4 V or charge. Sentry power mode 5 W.
2. Tower: USB unplugged, pack in. Voltage readings are dropped (DQK, 12-19: done at home). Claude pings the Tower once. The 4 h reachability recorder is dropped (DQK, 12-19): the Tower already ran clean for 2 x 30 min on 12-15, and a longer run is done at home.
3. Tower pose: `python -m tools.sentry_ui` key T registers the tower faces (DQK, 2 min) -> `calib/camera_pose_tower_1219_1.json` (not committed).
4. Gamepad: hold Start 1.5 s, strip yellow ARMED; R1 test with the Sentry wheels off the floor for 5 s.
**Pass:** battery ok, Tower answers, pose file written, estop armed. **Fail:** Tower not answering after 60 s: stop and check the buck (Claude lists the checks), nothing Tower-related until it holds 5 minutes.

### 1 DOOR (30 min, Tower, no Sentry)
Door protocol: 12 s per entry (walk in 5 s, stand 3 s facing the Tower at 2 m, leave 4 s). Entry lines are shown by the prompter.
1. **HNHL enrolment:** `python -m tools.enroll_door --url $T --person-id P02 --out-dir data/session_1219/wl_hnhl --seconds 90 --display --synthetic --face-model adaface_ir50 --hires` (Tower SVGA q12 during the run, VGA q25 restored after). HNHL stands 2 m in front of the Tower picture on the laptop screen; Claude reads the printed sharpness values. If it ends with fewer than 5 of 5 poses: look at the numbers first, then retry once.
2. Both whitelists in one folder: copy `wl_dqk/P01.npz` and `wl_hnhl/P02.npz` into `wl_both`.
3. **Known entries:** `python -m tools.monitor_door --url $T --whitelist data/session_1219/wl_both --out-dir data/session_1219/door_both --seconds 220 --display --save-overlay --save-raw --diagnostics --face-model adaface_ir50 --synthetic-enrol --decision-frames 6 --inference-hz 10`; prompter: 8 HNHL entries, then 8 DQK entries.
4. **Stranger entries:** same command, `--out-dir .../door_stranger`, `--seconds 140`; KR (in no whitelist) walks 10 entries.
**Judged from the record:** accepted / entries valid per person (an entry the prompter showed before `session.json` existed does not count), decision latency, the rejection reasons. **Pass:** DQK and HNHL each accepted in >= 6 of 8 valid entries; strangers 0 of 10 accepted. Anything else is a measured limit, not a failure of the day. **FAR is stated only with the number of scored entries.**

### 2 LOCK (30 min, Sentry on the floor, R1 held by DQK)
Galleries `data/galleries/body_1215/{DQK,HNHL,KR}.npz` exist (built 12-14); task 7 (volunteer gallery) is no longer needed: target = HNHL, distractor = KR.
1. **Lock x4**, 45 s each: `python -m tools.pursue_live --label lock_1219_<k> --ip auto --camera-pose <pose> --seconds 45 --search --lost-end-s 30 --reid-similarity 0.65 --jump-gate --probe-top 0.45 --relative-score --enrolled-dir data/galleries/body_1215 --enrolled-target HNHL --out data/session_1219/pursuit` (own window). Protocol `lock45` for HNHL; KR walks 2 m to the side in the same direction and crosses behind HNHL once at 25 s. **Judged:** `tools.reid_passes` switches per minute pooled over the 4 runs (12-10: 2.67, target <= 1), target kept.
2. **Crossing x4**, 45 s: runs 1-2 with KR's gallery in the folder, runs 3-4 with `KR.npz` moved to `data/session_1219/gallery_parked` (put it back after). Protocol `cross45` with KR as the crosser. **Judged:** did the lock stay on HNHL, switches per run, and the same for enrolled vs not enrolled.

### 3 STRIKE: DROPPED 2026-12-19 (DQK: three weeks of tuning, no improvement; ledger stays NOT MET). The steps below are kept only as a record, do not run them.
1. **Padded lunges, 10+ trials:** `python -m tools.pursue_live --label lunge_1219 --ip auto --camera-pose <pose> --evade --evade-pose --lost-end-s 30 --seconds 180 --out data/session_1219/pursuit` (own window). KR lunges (one fast step with a soft pad held in both hands, stop 0.5 m short), HNHL spots and counts aloud, DQK holds R1 and presses `e` when the Sentry does not dodge. Protocol `lunge6` extended to 10 trials of 15 s. **Judged:** automatic strikes (`strikes.json` source not `manual_key`) over trials, evade pulse executed, back move from `log.csv`. 12-15: 0 automatic, 3 manual pulses executed; the plan row needs recall >= 90 %.
2. **Walking false-trigger count, 5 min** (skip first if time is short): `--evade --evade-pose --seconds 300`, all three people walk naturally in front, no lunge. **Judged:** `strike_events` in `summary.json` = false triggers per 5 min (offline study: 0.5-1.4 for the best rules).

### 4 DEMO (28 min)
1. **Search and re-acquire**, 2 x 40 s: the lock command with `--seconds 40` (`--label search_1219_<k>`), protocol `search40` with HNHL (walk, hide 10 s behind the door or wall, return). **Judged:** did it re-lock the same person (`lock_state`, `reacquires`).
2. **Full loop** (Tower + Sentry): `python -m tools.session_run --label loop_1219 --camera-pose <pose> -- --handshake data/handshake/class_door_front --handshake-from-robot --tower-place --wait 120 --aim-deg -7 --out data/session_1219/deploy` (own window, key `p` after STANDBY). KR is the intruder (not on any whitelist). `ref_range_m` in `data/entrance/class_door/entrance.json` must exist (checked in setup). 12-12: find-door 4 of 5.

### 5 WRAP (15 min)
`python -m tools.jetbot_status auto`; backup `robocopy data\session_1219 D:\CS532\classroom_1219_backup /E` (PowerShell, not Git Bash); copy summaries / strikes / session.json (no frames, no faces) to `reports/DoanQuocKien/week-11/session_1219/`; Sentry clean shutdown; update the return checklist in `docs/JetBot Notes.md`. Not pushed or committed without DQK asking.

## Prompter commands (Claude starts them after the tool is confirmed recording; then writes the epoch into the start file)
`python -m tools.prompter --protocol <p> --name <OLD=NEW> --start-file data/session_1219/go_<step>` (window on the laptop screen facing the people; the file is written by Claude, never by a person).
| Step | Protocol and names |
| :-- | :-- |
| HNHL enrol | `enrol` (no names) |
| Door known | `door_both --name VOLUNTEER=HNHL` (192 s) |
| Door stranger | `door_stranger --name VOLUNTEER=KR` (120 s) |
| Lock, HNHL target | `lock45 --name VOLUNTEER=HNHL` (45 s) |
| Search | `search40 --name VOLUNTEER=HNHL` (40 s) |
| Crossing, KR crosses | `cross45 --name "DQK: stand still, R1 held=KR: stand still" --name VOLUNTEER=HNHL --name DQK=KR` (45 s; DQK holds R1 in every run, the text says KR stands still) |
| Lunges | `lunge10 --name LUNGER=HNHL` or `=KR` (150 s per 10 trials; the pursue run is 180 s so the last trial has margin) |
| Walking false triggers | `walk300` |
| Full-loop intruder | `intruder --name VOLUNTEER=KR` (60 s) |
Door runs last longer than their protocol on purpose (220 s and 140 s in the monitor command): the monitor stops by itself, people stop at DONE.

## What is deliberately not on Saturday
Dorm tasks D, E, H, I are in the 8 h clock (block 5) only if the room floor passes the floor check of task E; if it fails they stay unscheduled. Task 7 (no outside volunteer), 360-degree scan and path following (#158, no tool), obstacle layer wire session, C15 key (optional at home: `data/control.key` is missing, control packets go out unsigned).

## Answered 2026-12-16
1. Room 08:00-16:00, immersive. 2. No outside volunteer. 3. Thresholds: Claude decides from the home tests (Wed-Thu) and tells DQK before Saturday; rule: change a value only if the saved data shows more known accepts with no new stranger accept, otherwise keep 0.25 and 25 and report the limit. 4. Foam padding ready.
Open: HNHL and KR both there from 08:00?

## What actually ran on 2026-12-19 (written the same evening; evidence in `docs/Task Status.md`, `docs/Loop Console Notes.md`)
- **Orchestration:** Claude ran the steps by hand with announce / ready / GO and logged each verdict to `data/session_1219/session_log.jsonl`; `tools.session_ui` was not used.
- **Enrolment:** the Tower's VGA/SVGA face is 40-60 px at 1.2-1.5 m, under the 80 px gate; XGA 1024x768 q12 worked for both people at 1.3 m (5/5 poses, `wl_hnhl_xga`, `wl_dqk`). The door ran at VGA q25 with the XGA-enrolled whitelists (`wl_both`: P01 DQK, P02 HNHL), adaface_ir50 synthetic, threshold 0.416, decision_frames 6.
- **Body gallery:** `data/galleries/body_1219/` (KR as the enrolled target, re-ID gate 0.65).
- **Strike:** dropped (DQK, 2026-12-19); no strike runs.
- **Full loop:** find door, place Tower, Tower watch, chase: three attempts, see `docs/Loop Console Notes.md`. The chase has not been verified against a real intruder.
- **Not run:** crossing runs (skipped), dorm tasks H and I, task E floor check FAILED (reflective floor).
