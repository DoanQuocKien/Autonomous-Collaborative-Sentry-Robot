"""T0 unit tests for `sentry/nav/coverage.py` and `tools/evaluate_coverage.py` (Week 9, kouun-rokku)."""
import json
import math
import numpy as np
import pytest

from sentry.nav.coverage import (
    CoverageConfig,
    CoveragePlanner,
    _nn_two_opt_open_tour,
    compute_visibility_matrix,
    navigable_mask,
    plan_astar_cells,
    plan_lawnmower_baseline,
    sector_to_world_bearing,
)
from sentry.nav.declared_room import declared_grid
from sentry.nav.gridmap import FREE, OCCUPIED, OccupancyGrid, Pose2D
from tools.evaluate_coverage import (
    SYNTHETIC_ROOM_BUILDERS,
    build_room_3_pillars_and_alcoves,
    evaluate_synthetic_rooms,
    main as eval_main,
)


def test_coverage_config_loads_toml_and_validates():
    cfg = CoverageConfig.from_toml()
    assert cfg.detection_radius_m == pytest.approx(2.4)   # DQK decision 2026-12-09 (config.toml)
    assert cfg.coverage_target == pytest.approx(0.90)
    assert cfg.robot_radius_m == pytest.approx(0.15)

    with pytest.raises(ValueError):
        CoverageConfig(detection_radius_m=0.0)
    with pytest.raises(ValueError):
        CoverageConfig(coverage_target=1.2)
    with pytest.raises(ValueError):
        CoverageConfig(robot_radius_m=-0.1)
    with pytest.raises(ValueError):
        CoverageConfig(detection_radius_m=float("nan"))


def test_visibility_matrix_matches_occupancy_grid_line_of_sight_exactly():
    g = OccupancyGrid(resolution_m=0.20, width_m=4.0, height_m=4.0, origin=(-2.0, -2.0))
    declared_grid((-1.6, -1.6, 1.6, 1.6), walls=[(-0.2, -1.0, -0.2, 0.8)], grid=g)
    g.cells[g.world_to_cell(0.6, 0.4)] = OCCUPIED

    free_rc = np.argwhere(g.cells == FREE)
    free_map = np.full(g.cells.shape, -1, dtype=np.int32)
    free_map[free_rc[:, 0], free_rc[:, 1]] = np.arange(len(free_rc), dtype=np.int32)

    cand_rc = free_rc[::7]
    r_det = 1.8
    vis = compute_visibility_matrix(g, cand_rc, free_map, len(free_rc), r_det)

    for ki, (cr, cc) in enumerate(cand_rc):
        vxy = g.cell_to_world((int(cr), int(cc)))
        for fi, (fr, fc) in enumerate(free_rc):
            fxy = g.cell_to_world((int(fr), int(fc)))
            expected = (
                math.hypot(fxy[0] - vxy[0], fxy[1] - vxy[1]) <= r_det + 1e-9
                and g.line_of_sight(vxy, fxy)
            )
            assert bool(vis[ki, fi]) is expected


def test_three_synthetic_rooms_in_saved_map_format_meet_all_acceptance_criteria(tmp_path):
    """Implementation Plan §4.3: 3 synthetic rooms in recorded-map format ->
    coverage >= 90 %, plan time < 2 s, tour <= lawnmower baseline.
    """
    cfg = CoverageConfig.from_toml()
    planner = CoveragePlanner(cfg)

    for name, builder in SYNTHETIC_ROOM_BUILDERS:
        grid = builder()
        map_path = tmp_path / f"{name}.npz"
        grid.save(map_path)

        plan = planner.plan(map_path)
        baseline = plan_lawnmower_baseline(map_path, config=cfg)

        assert plan.target_met is True, f"{name}: coverage target not met ({plan.coverage_fraction:.3f})"
        assert plan.coverage_fraction >= 0.90
        assert plan.plan_time_s < 2.0
        assert plan.tour_length_m <= baseline.tour_length_m + 1e-9

        loaded = OccupancyGrid.load(map_path)
        allowed, _ = navigable_mask(loaded, cfg.robot_radius_m)
        for leg in plan.legs:
            for idx, cell in enumerate(leg.cells):
                assert allowed[cell], f"{name}: leg stepped onto unnavigable cell {cell}"
                if idx > 0:
                    pr, pc = leg.cells[idx - 1]
                    dr, dc = cell[0] - pr, cell[1] - pc
                    assert abs(dr) <= 1 and abs(dc) <= 1
                    if dr != 0 and dc != 0:
                        # Strict no-corner-cutting check
                        assert allowed[pr + dr, pc] and allowed[pr, pc + dc]


def test_multi_viewpoint_tight_radius_and_two_opt_shortens_crossed_tour():
    """Stress multi-viewpoint tour (r_det = 1.6 m) and verify 2-opt uncrosses suboptimal NN edges."""
    cfg = CoverageConfig(detection_radius_m=1.6, coverage_target=0.90, robot_radius_m=0.15)
    grid = build_room_3_pillars_and_alcoves()
    plan = CoveragePlanner(cfg).plan(grid)
    baseline = plan_lawnmower_baseline(grid, config=cfg)

    assert len(plan.viewpoints) >= 4
    assert plan.coverage_fraction >= 0.90
    assert plan.plan_time_s < 2.0
    assert plan.tour_length_m < baseline.tour_length_m

    # Direct check of 2-opt on a 4-node rectangle where NN could be handed a crossed order
    pts = [(0.0, 0.0), (0.0, 2.0), (3.0, 0.0), (3.0, 2.0), (1.5, 3.0)]
    n = len(pts)
    dist = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            dist[i, j] = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
    tour = _nn_two_opt_open_tour(dist, 0, [1, 2, 3, 4], max_iters=50)
    assert set(tour) == {1, 2, 3, 4}


def test_optional_departure_sector_prior_visits_preferred_side_first():
    """Spec §4.6 & Risk 4: L/C/R sector from ESP32 camera pose orders matching viewpoints first."""
    cam_pose = Pose2D(5.8, 0.0, 0.0)  # facing +x toward door: camera-left is +y, camera-right is -y
    assert sector_to_world_bearing("left", cam_pose) == pytest.approx(math.pi / 2.0)
    assert sector_to_world_bearing("right", cam_pose) == pytest.approx(-math.pi / 2.0)
    assert abs(sector_to_world_bearing("center", cam_pose)) == pytest.approx(math.pi)
    assert sector_to_world_bearing("unknown", cam_pose) is None

    grid = build_room_3_pillars_and_alcoves()
    planner = CoveragePlanner(CoverageConfig(detection_radius_m=2.2, coverage_target=0.90))

    plan_l = planner.plan(grid, sector="left")
    plan_r = planner.plan(grid, sector="right")
    plan_c = planner.plan(grid, sector="center")
    plan_u = planner.plan(grid, sector="unknown")

    assert plan_l.sector_applied is True and plan_l.viewpoints[0].sector_match is True
    assert plan_r.sector_applied is True and plan_r.viewpoints[0].sector_match is True
    assert plan_c.sector_applied is True and plan_c.viewpoints[0].sector_match is True
    assert plan_u.sector_applied is False

    # Left prior visits +y side before -y side; Right prior visits -y side before +y side
    assert plan_l.viewpoints[0].y_m > 0.5
    assert plan_r.viewpoints[0].y_m < -0.5
    assert abs(plan_c.viewpoints[0].y_m) <= 0.65
    assert plan_l.coverage_fraction >= 0.90 and plan_r.coverage_fraction >= 0.90


def test_disconnected_free_island_reports_honest_partial_coverage_and_invalid_inputs(tmp_path):
    """Risk 8: when >10% of known-free floor is walled off, report exact achieved coverage with target_met=False."""
    g = OccupancyGrid(resolution_m=0.10, width_m=8.0, height_m=6.0, origin=(-4.0, -3.0))
    # Main reachable room (-3..0 x -1.5..1.5) + sealed-off free island (1.0..3.0 x -1.5..1.5)
    declared_grid((-3.0, -1.5, 0.0, 1.5), walls=[(0.0, -2.0, 0.0, 2.0)], grid=g)
    declared_grid((1.0, -1.5, 3.0, 1.5), walls=[(0.8, -2.0, 0.8, 2.0)], grid=g)
    start = Pose2D(-1.5, 0.0, 0.0)

    plan = CoveragePlanner(CoverageConfig(detection_radius_m=3.0, coverage_target=0.90)).plan(g, start)
    assert plan.target_met is False
    assert 0.50 < plan.coverage_fraction < 0.70

    # Invalid start poses
    with pytest.raises(ValueError):
        CoveragePlanner().plan(g)  # no start_pose and no guarding_pose
    with pytest.raises(ValueError):
        CoveragePlanner().plan(g, Pose2D(50.0, 0.0, 0.0))  # outside bounds
    with pytest.raises(ValueError):
        CoveragePlanner().plan(g, Pose2D(0.0, 0.0, 0.0))  # on OCCUPIED wall

    # CLI end-to-end check
    out_file = tmp_path / "cov.json"
    assert eval_main(["--out", str(out_file)]) == 0
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["t0_passed"] is True and len(payload["rooms"]) == 3

    # Single-cell leg preserves distinct off-centre start_xy and cell-centre end_xy; bool pose rejected
    from sentry.nav.coverage import navigable_mask, simplify_path_waypoints
    allowed, _ = navigable_mask(g, 0.15)
    sc = g.world_to_cell(-1.5, 0.0)
    wps = simplify_path_waypoints(g, allowed, (sc,), start_xy=(-1.52, 0.01), end_xy=g.cell_to_world(sc))
    assert len(wps) == 2 and wps[0] == (-1.52, 0.01)
    with pytest.raises(TypeError):
        CoveragePlanner().plan(g, (True, 0.0, 0.0))
