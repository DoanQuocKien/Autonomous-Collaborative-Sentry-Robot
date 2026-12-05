"""Evaluate `sentry.nav.coverage.CoveragePlanner` on 3 synthetic rooms in recorded-map (.npz) format.

Acceptance target (`Implementation Plan.md` §4.3, Week 9):
  - 3 synthetic rooms saved & loaded via `OccupancyGrid.save` / `OccupancyGrid.load`
  - coverage >= 90 % of known-free cells
  - plan time < 2.0 s per room
  - tour length <= lawnmower baseline

Usage:
    python -m tools.evaluate_coverage --out reports/kouun-rokku/week-09/coverage_planner_eval.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import tempfile
from typing import Any, Callable, Dict, List, Tuple

import numpy as np

from sentry.nav.coverage import (
    CoverageConfig,
    CoveragePlanner,
    navigable_mask,
    plan_lawnmower_baseline,
)
from sentry.nav.declared_room import declared_grid
from sentry.nav.gridmap import FREE, OCCUPIED, UNKNOWN, OccupancyGrid, Pose2D


def _mark_box_state(grid: OccupancyGrid, box: Tuple[float, float, float, float], state: int) -> None:
    x0, y0, x1, y1 = box
    rows, cols = np.indices(grid.cells.shape)
    wx = grid.origin[0] + (cols + 0.5) * grid.resolution_m
    wy = grid.origin[1] + (rows + 0.5) * grid.resolution_m
    grid.cells[(wx >= x0) & (wx <= x1) & (wy >= y0) & (wy <= y1)] = state


def build_room_1_classroom_clutter() -> OccupancyGrid:
    """Room 1: 6.5 m x 5.2 m classroom with central table, chairs, and floor clutter."""
    g = OccupancyGrid(resolution_m=0.10, width_m=10.0, height_m=10.0, origin=(-2.0, -4.0))
    walls = [
        (0.0, -2.6, 6.5, -2.6),
        (0.0, 2.6, 6.5, 2.6),
        (0.0, -2.6, 0.0, 2.6),
        (6.5, -2.6, 6.5, 2.6),
    ]
    declared_grid((0.0, -2.6, 6.5, 2.6), walls=walls, door_xy=(6.5, 0.0), grid=g)
    # Central table and scattered chair/backpack obstacles
    _mark_box_state(g, (2.6, -0.5, 3.8, 0.5), OCCUPIED)
    _mark_box_state(g, (1.4, 1.2, 1.9, 1.7), OCCUPIED)
    _mark_box_state(g, (1.4, -1.7, 1.9, -1.2), OCCUPIED)
    _mark_box_state(g, (4.7, 1.3, 5.2, 1.8), OCCUPIED)
    _mark_box_state(g, (4.7, -1.8, 5.2, -1.3), OCCUPIED)
    # Guarding pose ~2.1 m inside room facing the door at (6.5, 0.0) -> yaw = 0.0
    g.guarding_pose = Pose2D(4.4, 0.0, 0.0)
    return g


def build_room_2_partitioned_l_shape() -> OccupancyGrid:
    """Room 2: 7.2 m x 6.0 m L-shaped room with unknown corner cutout and interior partition."""
    g = OccupancyGrid(resolution_m=0.10, width_m=12.0, height_m=12.0, origin=(-2.0, -5.0))
    walls = [
        (0.0, -3.0, 7.2, -3.0),
        (0.0, 3.0, 4.2, 3.0),
        (4.2, 0.6, 7.2, 0.6),
        (4.2, 0.6, 4.2, 3.0),
        (0.0, -3.0, 0.0, 3.0),
        (7.2, -3.0, 7.2, 0.6),
        # Interior partial divider forcing an A* detour and multi-viewpoint LOS coverage
        (2.4, -3.0, 2.4, -0.4),
    ]
    declared_grid((0.0, -3.0, 7.2, 3.0), walls=walls, door_xy=(7.2, -1.2), grid=g)
    # Cut out upper-right quadrant (x > 4.25, y > 0.65) as UNKNOWN (outside L-wing)
    _mark_box_state(g, (4.25, 0.65, 7.5, 3.2), UNKNOWN)
    # Re-stamp L-corner wall cleanly
    for r in range(g.cells.shape[0]):
        for c in range(g.cells.shape[1]):
            wx, wy = g.cell_to_world((r, c))
            if (4.15 <= wx <= 4.25 and 0.55 <= wy <= 3.05) or (4.15 <= wx <= 7.25 and 0.55 <= wy <= 0.65):
                g.cells[r, c] = OCCUPIED
    _mark_box_state(g, (1.0, 1.2, 1.6, 1.8), OCCUPIED)
    g.guarding_pose = Pose2D(5.1, -1.2, 0.0)
    return g


def build_room_3_pillars_and_alcoves() -> OccupancyGrid:
    """Room 3: 8.0 m x 6.4 m room with two structural pillars and symmetric left/right alcoves."""
    g = OccupancyGrid(resolution_m=0.10, width_m=12.0, height_m=12.0, origin=(-2.0, -5.0))
    walls = [
        (0.0, -3.2, 8.0, -3.2),
        (0.0, 3.2, 8.0, 3.2),
        (0.0, -3.2, 0.0, 3.2),
        (8.0, -3.2, 8.0, 3.2),
        # Two partial alcove partitions creating occluded left & right bays
        (3.8, 1.3, 3.8, 3.2),
        (3.8, -3.2, 3.8, -1.3),
    ]
    declared_grid((0.0, -3.2, 8.0, 3.2), walls=walls, door_xy=(8.0, 0.0), grid=g)
    # Two interior pillars/desks
    _mark_box_state(g, (2.2, 0.7, 2.9, 1.4), OCCUPIED)
    _mark_box_state(g, (2.2, -1.4, 2.9, -0.7), OCCUPIED)
    _mark_box_state(g, (5.4, 1.6, 6.0, 2.2), OCCUPIED)
    _mark_box_state(g, (5.4, -2.2, 6.0, -1.6), OCCUPIED)
    # ESP32 camera / guarding spot at (5.8, 0.0) facing the door at (8.0, 0.0) -> yaw = 0.0
    g.guarding_pose = Pose2D(5.8, 0.0, 0.0)
    return g


SYNTHETIC_ROOM_BUILDERS: Tuple[Tuple[str, Callable[[], OccupancyGrid]], ...] = (
    ("room_1_classroom_clutter", build_room_1_classroom_clutter),
    ("room_2_partitioned_l_shape", build_room_2_partitioned_l_shape),
    ("room_3_pillars_and_alcoves", build_room_3_pillars_and_alcoves),
)


def evaluate_synthetic_rooms(config: CoverageConfig | None = None) -> Dict[str, Any]:
    cfg = CoverageConfig.from_toml() if config is None else config
    planner = CoveragePlanner(cfg)
    room_reports: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for name, builder in SYNTHETIC_ROOM_BUILDERS:
            raw_grid = builder()
            npz_path = tmp_dir / f"{name}.npz"
            raw_grid.save(npz_path)
            loaded_grid = OccupancyGrid.load(npz_path)

            plan = planner.plan(npz_path)
            baseline = plan_lawnmower_baseline(npz_path, config=cfg)

            allowed, _ = navigable_mask(loaded_grid, cfg.robot_radius_m)
            legs_safe = all(
                all(allowed[cell] for cell in leg.cells)
                for leg in plan.legs
            )
            # Independent LOS verification directly via OccupancyGrid.line_of_sight
            free_rc = [(int(r), int(c)) for r, c in zip(* (loaded_grid.cells == FREE).nonzero())]
            vp_xys = [(vp.x_m, vp.y_m) for vp in plan.viewpoints]
            verified_cov = 0
            for r, c in free_rc:
                fxy = loaded_grid.cell_to_world((r, c))
                if any(
                    math.hypot(fxy[0] - vxy[0], fxy[1] - vxy[1]) <= cfg.detection_radius_m + 1e-9
                    and loaded_grid.line_of_sight(vxy, fxy)
                    for vxy in vp_xys
                ):
                    verified_cov += 1
            verified_frac = verified_cov / float(len(free_rc))

            cov_ok = plan.coverage_fraction + 1e-9 >= cfg.coverage_target
            time_ok = plan.plan_time_s < 2.0
            tour_ok = plan.tour_length_m <= baseline.tour_length_m + 1e-9
            parity_ok = verified_cov == plan.covered_free_cells

            room_reports.append({
                "room": name,
                "saved_format": "OccupancyGrid.npz",
                "grid_shape": list(loaded_grid.cells.shape),
                "resolution_m": loaded_grid.resolution_m,
                "total_free_cells": plan.total_free_cells,
                "reachable_free_cells": plan.reachable_free_cells,
                "num_viewpoints": len(plan.viewpoints),
                "coverage_fraction": round(plan.coverage_fraction, 4),
                "verified_los_coverage_fraction": round(verified_frac, 4),
                "plan_time_s": round(plan.plan_time_s, 4),
                "tour_length_m": round(plan.tour_length_m, 4),
                "lawnmower_viewpoints": len(baseline.viewpoints),
                "lawnmower_coverage_fraction": round(baseline.coverage_fraction, 4),
                "lawnmower_tour_length_m": round(baseline.tour_length_m, 4),
                "tour_reduction_pct": (
                    round(100.0 * (1.0 - plan.tour_length_m / baseline.tour_length_m), 2)
                    if baseline.tour_length_m > 0
                    else 0.0
                ),
                "inflated_path_safe": legs_safe,
                "los_parity_exact": parity_ok,
                "passed": bool(cov_ok and time_ok and tour_ok and legs_safe and parity_ok),
                "plan": plan.to_dict(),
            })

        # Sector prior check on Room 3 (left vs right alcove priority)
        r3_grid = build_room_3_pillars_and_alcoves()
        plan_left = planner.plan(r3_grid, sector="L")
        plan_right = planner.plan(r3_grid, sector="R")
        # Guarding camera at (5.8, 0.0, yaw=0.0): camera-left is +y (> 0), camera-right is -y (< 0)
        sector_prior_ok = bool(
            plan_left.sector_applied
            and plan_right.sector_applied
            and plan_left.viewpoints[0].y_m > 0.0
            and plan_right.viewpoints[0].y_m < 0.0
        )

    all_passed = all(r["passed"] for r in room_reports) and sector_prior_ok
    return {
        "evaluation_tier": "T0_SYNTHETIC_ROOMS",
        "config": {
            "detection_radius_m": cfg.detection_radius_m,
            "coverage_target": cfg.coverage_target,
            "robot_radius_m": cfg.robot_radius_m,
            "candidate_stride_m": cfg.candidate_stride_m,
        },
        "acceptance_thresholds": {
            "min_coverage_fraction": 0.90,
            "max_plan_time_s": 2.0,
            "tour_le_lawnmower": True,
        },
        "rooms": room_reports,
        "sector_prior_check": {
            "room": "room_3_pillars_and_alcoves",
            "camera_pose": {"x_m": 5.8, "y_m": 0.0, "yaw_rad": 0.0},
            "left_first_viewpoint_xy": [round(plan_left.viewpoints[0].x_m, 3), round(plan_left.viewpoints[0].y_m, 3)],
            "right_first_viewpoint_xy": [round(plan_right.viewpoints[0].x_m, 3), round(plan_right.viewpoints[0].y_m, 3)],
            "passed": sector_prior_ok,
        },
        "t0_passed": all_passed,
    }


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--r-det", type=float, default=None, help="Override detection_radius_m (default from config.toml)")
    ap.add_argument("--out", type=Path, default=None, help="Write JSON report to this path")
    args = ap.parse_args(argv)

    cfg = CoverageConfig.from_toml()
    if args.r_det is not None:
        cfg = CoverageConfig(
            detection_radius_m=args.r_det,
            coverage_target=cfg.coverage_target,
            robot_radius_m=cfg.robot_radius_m,
        )
    report = evaluate_synthetic_rooms(cfg)
    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if report["t0_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
