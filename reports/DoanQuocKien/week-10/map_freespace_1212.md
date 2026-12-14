# Room map free-space carving and sweet-spot check (2026-12-12)

## Cause (confirmed by running the selector on the saved grids)
`VantageSelector` returns no spot for any of 2401 candidate doors (49 x 49 over +-3 m) on `data/explore/c6_live_1202_1` and `c6_live_1202b_2`. Same on the three other saved c6 grids (625 doors each, no motion or a 0.4 m path).
- `tools/explore_live.py` called `grid.update(pose, obs.ground_points)`: endpoints only, `seen_floor` never supplied (as `declared_room.py` already noted).
- FREE cells exist only as 0.12 m discs under the path. Measured: 255 FREE / 3 OCCUPIED (1202_1), 280 / 6 (1202b_2), 4-12 FREE and 0 OCCUPIED on the dry/short runs.
- `reachable(start, 0.15 m)` is empty on every saved grid: clearance at the start cell is 0.071 m (res 0.1 m; the audit's 0.129 m was at another cell size or measure) against 0.15 m + offset needed.
- Not a selector bug. Separate point: the selector PREFERS proximity to a boundary (spec: "proximity to an adjacent boundary or furniture"); it does not enforce "1 m from". I check "within 1.0 m of a wall/furniture" on the truth.

## Change (all opt-in, default behaviour of live runs unchanged)
- `OccupancyGrid.update(..., carve_obstacle_rays=False)`: True also clears the floor from the lens to each obstacle endpoint (endpoint stays OCCUPIED).
- `sentry/nav/freespace.py`: fan of floor rays at `[freespace] range_m` (1.2 m) from `CameraGeometry.ground_point`, columns under a detection box (+12 px) skipped.
- `tools.explore_live --carve-free` (endpoint rays) and `--carve-fan` (needs --carve-free; adds the fan). Neither flag: identical call as before. Both flags are logged in summary.json. Config `[freespace]` in config.toml.
- `tools/replay_freespace.py` + `tests/test_freespace.py`.

## Offline replay (synthetic room, REAL pose path of the saved log, real camera calibration `tower_1202_1`)
Truth: 5.4 x 4.8 m room, one-cell wall ring, four 0.6 m furniture blocks, tile-multiple coordinates. Candidates: 64 door cells on the walls (0.3 m step). Start (0,0) facing +x. The saved logs contain no detections, so detections are SIMULATED (furniture always; walls only when "walls_detected"; range 4 m): this is a geometry check, not proof that the live detector sees walls. Log `c6_live_1202b_2`, every 6th row:

| walls detected | carving | FREE | false FREE | reachable cells | doors with spot | spot meets truth conditions |
|---|---|---|---|---|---|---|
| no | off (old) | 279 | 0 | 0 | 0/64 | 0 |
| no | endpoint rays | 809 | 0 | 548 | 0/64 | 0 |
| no | rays + fan | 1811 | 59 | 1419 | 20/64 | 12/20 |
| yes | off (old) | 279 | 0 | 0 | 0/64 | 0 |
| yes | endpoint rays | 2319 | 0 | 1715 | 53/64 | 53/53 |
| yes | rays + fan | 2319 | 0 | 1715 | 53/64 | 53/53 |

"Meets truth conditions" = door 1.5-3.0 m, line of sight on the truth grid, within 1.0 m of a truth wall/furniture, spot on truth-free floor with 0.15 m clearance. The 11 doors without a spot were not examined (likely beyond 3 m from the explored region or behind furniture; UNVERIFIED).
Reading: (a) endpoint-ray carving is safe (0 false FREE) and fixes the selector, but only if walls (or the door) become OCCUPIED endpoints; with furniture-only detections no door gets a spot. (b) The fan alone gives spots by carving THROUGH undetected walls (59 false FREE cells, 8 of 20 spots fail the truth conditions, the sampled ones on line of sight): do not use it to satisfy the selector unless wall/floor evidence is added. The second log (`c6_live_1202_1`) was not replayed to completion (UNVERIFIED). A 80-row synthetic path in the unit test: 33/34 spots pass, the miss is a spot 1.12 m from the boundary.

## Tape evaluation (`tools.evaluate_map_tape`)
Synthetic grid (walls detected, endpoint rays) + hand-made 20-row tape (`obstacle_id,label,tape_distance_m,lateral_offset_m`, `--pose=-1.9,0,0`): exit 0, 19/20 within 0.20 m, median 0.112 m, p90 0.119 m, max 0.255 m, both gates met. The 0.11 m median is wall-ring cell centre vs my tape points, not noise.
Real grid + one-row dummy tape: exit 1 with a full report, `count_gate_met` false (needs 20 obstacles), `within_limit_count` 0. Correct behaviour: exit code is `t1_passed`, not "error". Small defects noted, not changed: a tape row with forward distance <= 0 (obstacle behind the pose) aborts with a ValueError traceback (also exit 1, indistinguishable from a failed gate); local tape rows cannot express points behind the pose, use `world_x_m, world_y_m` or `--pose`.

## Still needs the robot
Whether the live detector (YOLO + `semantic_nonfloor`) returns wall / door endpoints at all; false FREE of the fan against a real wall; dead-reckoning drift (+-10 deg/m) smearing carved rays; per-frame cost of the fan in the loop (replay: about 0.4 s per 100 poses incl. selector, not timed per frame); 5 of 5 runs.

## Run command
```
python -m tools.explore_live --label c6 --floor glossy --camera-pose calib/camera_pose_tower_1202_1.json --seconds 180 --carve-free          # endpoint rays (recommended first)
python -m tools.explore_live ... --carve-free --carve-fan                                                                                  # adds the fan (leak risk)
python -m tools.replay_freespace --log data/explore/c6_live_1202b_2/log.csv --camera-pose calib/camera_pose_tower_1202_1.json --every 6
```
Then run `VantageSelector` on the saved `grid.npz` for the measured door position. Seeds: none (deterministic).
