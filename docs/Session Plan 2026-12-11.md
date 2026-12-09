# Classroom session Friday 2026-12-11 (DQK, HNHL, KR; floor available; assumed 150 min, adjust to the real slot)

Written 2026-12-10 from `docs/Task Status.md`, `docs/Implementation Plan.md` (Week 10) and issues #158-#161. Ranked by importance to the final demo, tasks that need all three people first. Left out: anything done, abandoned (C7, pursuit runs, C10 outside volunteers) or needing design work first (door head-and-chest model, strike rule variants, wire recall, door-detector refinement).

Robot state: new code deployed 2026-12-10 (session id, watchdog log), `min_pwm` 0.12, battery 12.40 V. Start with `python -m tools.jetbot_status auto`, stop below 10.5 V. e-stop armed with Start 1.5 s, R1 held. Record every task (raw frames and per-frame logs; faces stay local).

## Ranked tasks
| # | Task | Who | Min | Pass criterion | Command / tool | Issue |
| :-- | :-- | :-- | :-- | :-- | :-- | :-- |
| 1 | **Live strike to evade with a padded lunge** (the live wiring from PR #162 has never run on the robot): HNHL lunges at the robot with a foam pad, KR spots and logs, DQK holds R1 | all three | 30 | STRIKE fires on lunges (count of N), evade pulse runs, 0 contacts, false triggers per 5 min of normal walking logged (offline: 7.8 against <= 1, so a miss is expected data, not a failure of the session) | `python -m tools.pursue_live --evade` | C12, plan T2 evasion |
| 2 | **D3 re-ID following run with the missing pair HNHL + KR** (C3 only has DQK pairs): two people walk with the robot following, 3 min, DQK drives | all three | 20 | ID switches per minute, re-lock after a crossing; records go to `data/d3_1211` | `python -m tools.pursue_live` (record on) | C3, C4 |
| 3 | **C6 leftovers**: stuck-detector hug test (robot driven into a wall), map against tape (KR's script, tape on the floor), sweet-spot 5/5 on a map the robot builds | DQK robot, KR tape and script, HNHL observer | 40 | stuck detector fires on a real hug; map error against tape recorded; sweet-spot 5 of 5 | `python -m tools.explore_live`, KR's map-vs-tape script | #160, C6 |
| 4 | **C8 handshake 10/10 + 10/10 and find-door** at the final tower position | DQK, KR | 30 | 10 of 10 accepts and 10 of 10 rejects (best so far 9/10 and 7/10) | `python -m tools.handshake_test` (ref, sweep, trials, eval), then `tools.deploy_live --find-door` | C8 |
| 5 | **C9 exploration T2 with obstacle repulsion**, 5 runs of 3 min, furniture placed by HNHL and KR | DQK, HNHL, KR | 25 | 0 collisions in 5 x 3 min (never run on the robot; wires stay a known miss) | `python -m tools.explore_live` | C9 |
| 6 | **Edge load with a person in view** (feeds the G4 decision, Sun 12-13): HNHL stands in front of the robot, MAXN bench | HNHL, DQK | 10 | p95 capture to result with a person in view (nobody-in-view figure: 73 ms, 2026-12-10) | `bash bench_1113.sh <tag> 120 --mode stageC --door-thread` on the robot | Edge latency row |
| 0 | **Setup, run first, in parallel with the others' preparation**: fisheye recalibration on the new robot (UNVERIFIED in the ledger, every distance depends on it), camera pose from the tower UI (key T), `min_pwm` recheck on the floor (table: left 0.06-0.10, right 0.08-0.14), and the 3 m tape forward test if time | DQK + one helper | 25 | rms < 1.0 px; pose JSON saved; floor min_pwm per wheel | `python -m tools.calibrate_fisheye`, `python -m tools.sentry_ui`, `python -m tools.min_pwm_probe --label mp_1211 --wheels-on-ground-ack` | C5 |

Order on the day: 0, then 1 and 2 while everyone is there, then 3 to 5 as people free up, 6 at the end.

## Cut order (if the slot is short)
6, then 5, then 4. Keep 0, 1, 2 and 3.

## Not classroom tasks yet (no tool or runner exists)
Search and re-acquire on the robot, the two-intruder full loop, path following and the 360 deg scan (#158). They need code first; a team session cannot run them.

## After the session (home)
Update `docs/Task Status.md` rows C3, C6, C8, C9, C12, Edge latency; comment on #159, #160. Re-run `tools.evaluate_face_roc` for the final face number.
