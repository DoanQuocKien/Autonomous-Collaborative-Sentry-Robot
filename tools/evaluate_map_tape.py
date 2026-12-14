"""Evaluate a saved Phase 1 `OccupancyGrid` (.npz) against tape-measured obstacle positions (Plan §4.3, Carry-over C6).

Owner: kouun-rokku (KR).
Acceptance target (`Implementation Plan.md` §4.3, Room map):
    >= 80 % of >= 20 tape-measured obstacles have an OCCUPIED cell within 20 cm (0.20 m).

Supports both world-coordinate CSVs (`world_x_m, world_y_m` or `x_m, y_m`) and the
`assets/d1/obstacles_template.csv` schema (`obstacle_id, label, tape_distance_m, lateral_offset_m`,
transformed from `--pose x,y,yaw` or per-row `pose_x_m, pose_y_m, pose_yaw_rad`).
When `--baseline-map` is supplied (e.g. an operator-declared wall shell before exploration),
pre-existing wall `OCCUPIED` cells are excluded so furniture near a wall cannot match the wall shell.

Usage:
    python -m tools.evaluate_map_tape --map data/phase1/room_map.npz --tape data/phase1/obstacles_tape.csv \\
        --out reports/kouun-rokku/week-09/map_vs_tape.json
    python -m tools.evaluate_map_tape --synthetic --out reports/kouun-rokku/week-09/c6_map_vs_tape_t0.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from sentry.config import DEFAULT_PATH, load as load_config
from sentry.nav.declared_room import declared_grid
from sentry.nav.gridmap import OCCUPIED, OccupancyGrid, Pose2D


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _parse_pose_arg(spec: str) -> Pose2D:
    parts = [p.strip() for p in spec.split(",")]
    if len(parts) != 3:
        raise ValueError(f"--pose must be 'x_m,y_m,yaw_rad', got {spec!r}")
    return Pose2D(float(parts[0]), float(parts[1]), float(parts[2]))


def _nonempty(row: Dict[str, str], keys: Sequence[str]) -> Optional[str]:
    for k in keys:
        val = row.get(k)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    return None


def load_tape_obstacles(
    csv_path: Path,
    default_pose: Pose2D = Pose2D(0.0, 0.0, 0.0),
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse tape-measured obstacle ground-truth CSV -> `(eligible_rows, excluded_ids)`."""
    eligible_by_id: Dict[str, Dict[str, Any]] = {}
    excluded_ids: set[str] = set()

    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError("empty tape CSV header")
        for line_no, row in enumerate(reader, start=2):
            oid = (row.get("obstacle_id") or "").strip()
            if not oid:
                raise ValueError(f"line {line_no}: non-empty obstacle_id required")
            use = (row.get("use_in_metric") or "yes").strip().lower()
            if use not in ("yes", "no"):
                raise ValueError(f"line {line_no}: use_in_metric must be 'yes' or 'no', got {use!r}")
            if use == "no":
                if oid in eligible_by_id:
                    raise ValueError(f"line {line_no}: inconsistent use_in_metric for {oid!r}")
                excluded_ids.add(oid)
                continue
            if oid in excluded_ids:
                raise ValueError(f"line {line_no}: inconsistent use_in_metric for {oid!r}")

            wx_txt = _nonempty(row, ("world_x_m", "x_m"))
            wy_txt = _nonempty(row, ("world_y_m", "y_m"))
            if wx_txt is not None or wy_txt is not None:
                if wx_txt is None or wy_txt is None:
                    raise ValueError(f"line {line_no}: both world_x_m and world_y_m required when world coords used")
                wx, wy = float(wx_txt), float(wy_txt)
                coord_source = "world"
            else:
                fwd_txt = _nonempty(row, ("tape_distance_m", "tape_forward_m", "forward_m"))
                lat_txt = _nonempty(row, ("lateral_offset_m", "left_m"))
                if fwd_txt is None:
                    raise ValueError(
                        f"line {line_no}: supply either (world_x_m, world_y_m) or tape_distance_m"
                    )
                if lat_txt is None:
                    # forward-only tape row: the side was not measured, so it cannot score map accuracy (an explicit 0 can)
                    if oid in eligible_by_id:
                        raise ValueError(f"line {line_no}: inconsistent lateral measurement for {oid!r}")
                    excluded_ids.add(oid)
                    continue
                fwd = float(fwd_txt)
                lat = float(lat_txt)
                if not math.isfinite(fwd) or fwd <= 0.0 or not math.isfinite(lat):
                    raise ValueError(f"line {line_no}: positive finite forward tape distance and finite lateral offset required")

                px_txt = _nonempty(row, ("pose_x_m",))
                py_txt = _nonempty(row, ("pose_y_m",))
                pyaw_txt = _nonempty(row, ("pose_yaw_rad",))
                if any(v is not None for v in (px_txt, pyaw_txt, py_txt)):
                    if not all(v is not None for v in (px_txt, py_txt, pyaw_txt)):
                        raise ValueError(f"line {line_no}: pose_x_m, pose_y_m, pose_yaw_rad must all be set together")
                    pose = Pose2D(float(px_txt), float(py_txt), float(pyaw_txt))
                else:
                    pose = default_pose

                c, s = math.cos(pose.yaw_rad), math.sin(pose.yaw_rad)
                wx = pose.x_m + c * fwd - s * lat
                wy = pose.y_m + s * fwd + c * lat
                coord_source = "local_tape_pose"

            if not (math.isfinite(wx) and math.isfinite(wy)):
                raise ValueError(f"line {line_no}: non-finite obstacle world coordinates")

            if oid in eligible_by_id:
                prev = eligible_by_id[oid]
                if math.hypot(prev["world_x_m"] - wx, prev["world_y_m"] - wy) > 1e-6:
                    raise ValueError(f"line {line_no}: conflicting world coordinates for obstacle_id={oid!r}")
                continue

            eligible_by_id[oid] = {
                "obstacle_id": oid,
                "label": (row.get("label") or "").strip() or None,
                "world_x_m": wx,
                "world_y_m": wy,
                "coordinate_source": coord_source,
            }

    if not eligible_by_id:
        raise ValueError("no eligible obstacles found in tape CSV")
    return list(eligible_by_id.values()), sorted(excluded_ids)


def evaluate_map_against_tape(
    grid: OccupancyGrid,
    obstacles: Sequence[Dict[str, Any]],
    *,
    baseline_grid: Optional[OccupancyGrid] = None,
    error_limit_m: float = 0.20,
    min_fraction: float = 0.80,
    min_obstacles: int = 20,
    excluded_ids: Sequence[str] = (),
    synthetic: bool = False,
) -> Dict[str, Any]:
    """Compare `OCCUPIED` cells of `grid` against tape-measured obstacle world coordinates."""
    if not math.isfinite(error_limit_m) or error_limit_m <= 0.0:
        raise ValueError("error_limit_m must be finite and > 0")
    if not math.isfinite(min_fraction) or not 0.0 < min_fraction <= 1.0:
        raise ValueError("min_fraction must be in (0, 1]")
    if isinstance(min_obstacles, bool) or not isinstance(min_obstacles, int) or min_obstacles < 1:
        raise ValueError("min_obstacles must be int >= 1")
    if not obstacles:
        raise ValueError("at least one obstacle required")

    occ_mask = grid.cells == OCCUPIED
    if baseline_grid is not None:
        if baseline_grid.cells.shape != grid.cells.shape or baseline_grid.origin != grid.origin or not math.isclose(
            baseline_grid.resolution_m, grid.resolution_m, rel_tol=0.0, abs_tol=1e-9
        ):
            raise ValueError("baseline_grid geometry does not match evaluated grid")
        occ_mask = occ_mask & ~(baseline_grid.cells == OCCUPIED)

    occ_rc = np.argwhere(occ_mask)
    if len(occ_rc) > 0:
        occ_xy = np.asarray([grid.cell_to_world((int(r), int(c))) for r, c in occ_rc], dtype=np.float64)
    else:
        occ_xy = np.zeros((0, 2), dtype=np.float64)

    rows_out: List[Dict[str, Any]] = []
    errors: List[float] = []
    within_count = 0

    for item in obstacles:
        tx, ty = float(item["world_x_m"]), float(item["world_y_m"])
        in_map = grid.world_to_cell(tx, ty) is not None
        if len(occ_xy) > 0:
            dists = np.hypot(occ_xy[:, 0] - tx, occ_xy[:, 1] - ty)
            best_i = int(np.argmin(dists))
            err = float(dists[best_i])
            nearest = [round(float(occ_xy[best_i, 0]), 4), round(float(occ_xy[best_i, 1]), 4)]
            within = bool(err <= error_limit_m + 1e-9)
            errors.append(err)
        else:
            err = None
            nearest = None
            within = False

        if within:
            within_count += 1
        rows_out.append({
            "obstacle_id": item["obstacle_id"],
            "label": item.get("label"),
            "truth_world_xy": [round(tx, 4), round(ty, 4)],
            "truth_in_map_bounds": in_map,
            "nearest_occupied_xy": nearest,
            "error_m": None if err is None else round(err, 4),
            "within_limit": within,
        })

    n_obs = len(obstacles)
    frac = within_count / float(n_obs)
    count_ok = n_obs >= min_obstacles
    frac_ok = frac + 1e-9 >= min_fraction
    all_resolved = len(errors) == n_obs

    return {
        "evaluation_tier": "T0_SYNTHETIC_DEMO" if synthetic else "T1_SAVED_MAP_VS_TAPE",
        "thresholds": {
            "min_obstacles": min_obstacles,
            "error_limit_m": error_limit_m,
            "min_fraction": min_fraction,
        },
        "map_summary": {
            "shape": list(grid.cells.shape),
            "resolution_m": grid.resolution_m,
            "origin_xy": list(grid.origin),
            "occupied_cells_evaluated": int(len(occ_rc)),
            "baseline_walls_excluded": baseline_grid is not None,
        },
        "eligible_obstacles": n_obs,
        "excluded_obstacle_ids": list(excluded_ids),
        "within_limit_count": within_count,
        "within_limit_fraction": round(frac, 4),
        "median_error_m": round(float(np.median(errors)), 4) if all_resolved else None,
        "p90_error_m": round(float(np.percentile(errors, 90)), 4) if all_resolved else None,
        "max_error_m": round(float(np.max(errors)), 4) if all_resolved else None,
        "count_gate_met": count_ok,
        "fraction_gate_met": frac_ok,
        "criteria_met_on_input": bool(count_ok and frac_ok),
        "t1_passed": bool((not synthetic) and count_ok and frac_ok),
        "obstacles": rows_out,
    }


def run_synthetic_demo() -> Dict[str, Any]:
    """Deterministic 20-obstacle synthetic check verifying C6 script math without claiming T1 pass."""
    rng = np.random.RandomState(532)
    shell = OccupancyGrid(resolution_m=0.10, width_m=10.0, height_m=10.0, origin=(-2.0, -4.0))
    walls = [
        (0.0, -3.0, 6.0, -3.0),
        (0.0, 3.0, 6.0, 3.0),
        (0.0, -3.0, 0.0, 3.0),
        (6.0, -3.0, 6.0, 3.0),
    ]
    declared_grid((0.0, -3.0, 6.0, 3.0), walls=walls, door_xy=(6.0, 0.0), grid=shell)
    mapped = OccupancyGrid(resolution_m=0.10, width_m=10.0, height_m=10.0, origin=(-2.0, -4.0))
    mapped.cells[:, :] = shell.cells

    obstacles: List[Dict[str, Any]] = []
    for idx in range(20):
        tx = 0.8 + (idx % 5) * 1.05
        ty = -2.1 + (idx // 5) * 1.40
        obstacles.append({
            "obstacle_id": f"syn_{idx + 1:02d}",
            "label": "chair" if idx % 2 == 0 else "backpack",
            "world_x_m": tx,
            "world_y_m": ty,
        })
        # 18 obstacles mapped with realistic +-6 cm ranging jitter; 2 missed/shifted by 32 cm (90% <= 20 cm)
        if idx < 18:
            mx = tx + float(rng.uniform(-0.06, 0.06))
            my = ty + float(rng.uniform(-0.06, 0.06))
        else:
            mx = tx + 0.32
            my = ty
        cell = mapped.world_to_cell(mx, my)
        if cell is not None:
            mapped.cells[cell] = OCCUPIED

    res = evaluate_map_against_tape(
        mapped,
        obstacles,
        baseline_grid=shell,
        synthetic=True,
    )
    res["note"] = (
        "Synthetic T0 verification of tools.evaluate_map_tape only; real C6 T1 acceptance "
        "requires a saved OccupancyGrid from a live/D1 Phase 1 run and tape ground truth."
    )
    return res


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--map", type=Path, default=None, help="Saved OccupancyGrid .npz file")
    ap.add_argument("--tape", type=Path, default=None, help="Tape-measured obstacle CSV")
    ap.add_argument("--baseline-map", type=Path, default=None, help="Optional pre-exploration declared wall shell .npz")
    ap.add_argument("--pose", default="0.0,0.0,0.0", help="Default robot pose 'x,y,yaw' for local tape CSVs")
    ap.add_argument("--config", type=Path, default=DEFAULT_PATH, help="Path to config.toml")
    ap.add_argument("--synthetic", action="store_true", help="Run 20-obstacle T0 synthetic self-check")
    ap.add_argument("--out", type=Path, default=None, help="Write JSON evaluation report here")
    args = ap.parse_args(argv)

    if args.synthetic:
        if args.map is not None or args.tape is not None:
            ap.error("--synthetic cannot be combined with --map / --tape")
        report = run_synthetic_demo()
        ok = report["criteria_met_on_input"]
    else:
        if args.map is None or args.tape is None:
            ap.error("pass both --map <room_map.npz> and --tape <obstacles.csv> (or --synthetic)")
        cfg = load_config(args.config)
        w2 = cfg.get("w2_validation", {})
        grid = OccupancyGrid.load(args.map)
        base = OccupancyGrid.load(args.baseline_map) if args.baseline_map is not None else None
        pose = _parse_pose_arg(args.pose)
        try:
            obs, excluded = load_tape_obstacles(args.tape, default_pose=pose)
        except ValueError as e:                              # bad tape input is exit 2, not a traceback that looks like a failed gate (exit 1)
            print("ERROR: bad tape CSV: %s" % e, file=sys.stderr)
            return 2
        report = evaluate_map_against_tape(
            grid,
            obs,
            baseline_grid=base,
            error_limit_m=float(w2.get("map_error_limit_m", 0.20)),
            min_fraction=float(w2.get("map_fraction_min", 0.80)),
            min_obstacles=int(w2.get("min_obstacles", 20)),
            excluded_ids=excluded,
            synthetic=False,
        )
        report["provenance"] = {
            "map_path": str(args.map),
            "map_sha256": _sha256_file(args.map),
            "tape_path": str(args.tape),
            "tape_sha256": _sha256_file(args.tape),
            "baseline_map_path": None if args.baseline_map is None else str(args.baseline_map),
            "baseline_map_sha256": None if args.baseline_map is None else _sha256_file(args.baseline_map),
        }
        ok = report["t1_passed"]

    text = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
