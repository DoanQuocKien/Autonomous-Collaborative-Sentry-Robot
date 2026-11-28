# Scenario runs (pursuit) - protocol

Why: the course page "Làm đồ án robot với JetBot" (HW/69, sec 8.1 and 9) asks for every scenario to be run at least 10 times with the mean and the number of failures, failure videos sorted by cause, and an ablation. One successful video is not a result. Today (2026-11-29) we have no scenario with 10 runs.

## Scenarios (label = `<scenario>_<n>`, `pursue_live --label <scenario>`; the run folder gets the suffix by itself)
| label | what happens | counts as success |
|---|---|---|
| `follow` | target walks a 6 m loop, no other person | plan 4.3 thresholds for the run |
| `stranger` | a second person crosses between robot and target | target never lost for more than 2 s, no id switch |
| `hidden2s` | target hides behind a board for 2 s | re-locks the same person within 3 s |
| `leaves` | target leaves the frame and comes back | re-locks the same person, no wrong lock |
| `twins` | two people in similar clothes walk side by side | locked on the enrolled person for >= 80 % of the run |

Plan 4.3 thresholds: distance 1.2 +- 0.2 m and bbox centre within +-10 % of the frame width, each for >= 80 % of the run (`tools.scenario_table` uses the `of_run` fractions).
Rules: >= 10 runs per scenario, same camera pose file, battery >= 11.1 V at the start (`tools.jetbot_status`), e-stop armed, record the cause of every failure in the run folder (`perception` / `control` / `hardware-battery` / `network`) and keep its video.

## Ablation (same scenario, `stranger`, 10 runs each)
tracker only -> + state machine (HOLD/RELOOK) -> + clothing re-ID lock -> + `hold_similarity` (+ track pooling when it is in the lock).

## Table
`python -m tools.scenario_table --out reports/<handle>/week-NN/scenarios.md` (Wilson 95 % interval of the success rate; scenarios with fewer than 10 runs are flagged TOO FEW).
Extra numbers to add by hand from `log.csv`: id switches, time to find the person again, RMS d(omega)/dt, distance mean and std.

## Offline stand-in (no robot)
The logged tracks of 2026-11-28 give crossing and clothes-change replays (`reid_emulation/results/lock_replay.json`, 2 identities, easy crossings). They show the lock logic, not the closed loop; they do not replace the 10 robot runs.
