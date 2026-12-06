"""Map-based coverage planner for Phase 3 next-target search (Spec §4.6, Implementation Plan §4.3, Week 9).

Owner: kouun-rokku (KR).
Pure CPU planning over a saved Phase 1 `OccupancyGrid`:
  1. Chooses viewpoints greedily on reachable obstacle-inflated known-free cells until
     at least `coverage_target` (default 90 %) of known-free cells lie within `r_det`
     (`detection_radius_m`) and line of sight of at least one viewpoint.
  2. Applies an optional departure-sector prior (`'left'`, `'center'`, `'right'`) mapped
     from the ESP32-CAM placement pose (`camera_pose` / `grid.guarding_pose`) into world
     coordinates so viewpoints on that side are visited first (Spec §4.6, Risk 4).
  3. Orders viewpoints via Nearest-Neighbour + 2-opt over exact obstacle-inflated A*
     distances and connects consecutive stops with 8-connected no-corner-cutting A* legs.
  4. Provides a boustrophedon (lawnmower) baseline on the same inflated grid for T0
     acceptance verification (`Implementation Plan.md` §4.3).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
import heapq
import math
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from sentry.config import load as load_config
from sentry.nav.gridmap import FREE, OccupancyGrid, Pose2D
from sentry.perception.sector import DepartureSector, normalize_sector

_SQRT2 = math.sqrt(2.0)
_NEIGHBOURS_8 = (
    (-1, 0, 1.0),
    (1, 0, 1.0),
    (0, -1, 1.0),
    (0, 1, 1.0),
    (-1, -1, _SQRT2),
    (-1, 1, _SQRT2),
    (1, -1, _SQRT2),
    (1, 1, _SQRT2),
)


def _wrap_angle(rad: float) -> float:
    return math.atan2(math.sin(rad), math.cos(rad))


def _coerce_pose(pose: Union[Pose2D, Sequence[float]]) -> Pose2D:
    if isinstance(pose, Pose2D):
        if any(isinstance(v, bool) for v in (pose.x_m, pose.y_m, pose.yaw_rad)):
            raise TypeError(f"Pose2D fields cannot be bool, got {pose!r}")
        return pose
    if isinstance(pose, (tuple, list)) and len(pose) == 3:
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pose):
            raise TypeError(f"Pose tuple entries must be numeric, got {pose!r}")
        return Pose2D(float(pose[0]), float(pose[1]), float(pose[2]))
    raise TypeError(f"Expected Pose2D or (x, y, yaw) tuple, got {pose!r}")


@dataclass(frozen=True)
class CoverageConfig:
    """Tunables for map-based coverage search (`config.toml` `[search]` & `[vantage]`)."""
    detection_radius_m: float = 3.0
    coverage_target: float = 0.90
    robot_radius_m: float = 0.15
    candidate_stride_m: float = 0.30
    center_sector_band_m: float = 0.60
    two_opt_max_iters: int = 100

    def __post_init__(self) -> None:
        finite = (
            self.detection_radius_m,
            self.coverage_target,
            self.robot_radius_m,
            self.candidate_stride_m,
            self.center_sector_band_m,
        )
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in finite):
            raise ValueError("CoverageConfig numeric parameters must be finite")
        if self.detection_radius_m <= 0.0:
            raise ValueError(f"detection_radius_m must be > 0, got {self.detection_radius_m}")
        if not 0.0 < self.coverage_target <= 1.0:
            raise ValueError(f"coverage_target must be in (0, 1], got {self.coverage_target}")
        if self.robot_radius_m < 0.0:
            raise ValueError(f"robot_radius_m must be >= 0, got {self.robot_radius_m}")
        if self.candidate_stride_m <= 0.0:
            raise ValueError(f"candidate_stride_m must be > 0, got {self.candidate_stride_m}")
        if self.center_sector_band_m <= 0.0:
            raise ValueError(f"center_sector_band_m must be > 0, got {self.center_sector_band_m}")
        if isinstance(self.two_opt_max_iters, bool) or not isinstance(self.two_opt_max_iters, int) or self.two_opt_max_iters < 0:
            raise ValueError(f"two_opt_max_iters must be an int >= 0, got {self.two_opt_max_iters!r}")

    @classmethod
    def from_toml(cls, config_path: Optional[Union[str, Path, Dict[str, Any]]] = None) -> "CoverageConfig":
        if isinstance(config_path, dict):
            raw = config_path
        else:
            raw = load_config() if config_path is None else load_config(config_path)
        s = raw.get("search", {})
        v = raw.get("vantage", {})
        return cls(
            detection_radius_m=float(s.get("detection_radius_m", 3.0)),
            coverage_target=float(s.get("coverage_target", 0.90)),
            robot_radius_m=float(v.get("robot_radius_m", 0.15)),
        )


@dataclass(frozen=True)
class Viewpoint:
    """Single 360-degree scan stop selected on the occupancy grid."""
    index: int
    cell: Tuple[int, int]
    x_m: float
    y_m: float
    newly_covered_cells: int
    visible_free_cells: int
    sector_match: bool = False


@dataclass(frozen=True)
class TourLeg:
    """Obstacle-avoiding A* grid leg connecting two consecutive stops."""
    start_xy: Tuple[float, float]
    end_xy: Tuple[float, float]
    cells: Tuple[Tuple[int, int], ...]
    path_xy: Tuple[Tuple[float, float], ...]
    waypoints_xy: Tuple[Tuple[float, float], ...]
    length_m: float


@dataclass(frozen=True)
class CoveragePlan:
    """Complete planned coverage search tour and metrics."""
    start_pose: Pose2D
    viewpoints: Tuple[Viewpoint, ...]
    legs: Tuple[TourLeg, ...]
    waypoints_xy: Tuple[Tuple[float, float], ...]
    total_free_cells: int
    reachable_free_cells: int
    covered_free_cells: int
    coverage_fraction: float
    target_met: bool
    tour_length_m: float
    plan_time_s: float
    sector_requested: str
    sector_applied: bool
    sector_world_bearing_rad: Optional[float]
    detection_radius_m: float
    coverage_target: float
    robot_radius_m: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start_pose": asdict(self.start_pose),
            "viewpoints": [asdict(vp) for vp in self.viewpoints],
            "legs": [
                {
                    "start_xy": list(leg.start_xy),
                    "end_xy": list(leg.end_xy),
                    "num_cells": len(leg.cells),
                    "waypoints_xy": [list(p) for p in leg.waypoints_xy],
                    "length_m": round(leg.length_m, 4),
                }
                for leg in self.legs
            ],
            "waypoints_xy": [list(p) for p in self.waypoints_xy],
            "total_free_cells": self.total_free_cells,
            "reachable_free_cells": self.reachable_free_cells,
            "covered_free_cells": self.covered_free_cells,
            "coverage_fraction": round(self.coverage_fraction, 6),
            "target_met": self.target_met,
            "tour_length_m": round(self.tour_length_m, 4),
            "plan_time_s": round(self.plan_time_s, 6),
            "sector_requested": self.sector_requested,
            "sector_applied": self.sector_applied,
            "sector_world_bearing_rad": (
                None if self.sector_world_bearing_rad is None else round(self.sector_world_bearing_rad, 6)
            ),
            "detection_radius_m": self.detection_radius_m,
            "coverage_target": self.coverage_target,
            "robot_radius_m": self.robot_radius_m,
        }


def _supercover_cell_offsets(dr: int, dc: int) -> Tuple[Tuple[int, int], ...]:
    """Exact supercover ray offsets from cell centre (0.5, 0.5) to (dc + 0.5, dr + 0.5).

    Matches `OccupancyGrid.segment_cells` between two cell centres identically.
    """
    if dr == 0 and dc == 0:
        return ((0, 0),)
    col, row = 0, 0
    sx = 1 if dc > 0 else -1
    sy = 1 if dr > 0 else -1
    tx = (0.5 / abs(dc)) if dc != 0 else math.inf
    ty = (0.5 / abs(dr)) if dr != 0 else math.inf
    dtx = (1.0 / abs(dc)) if dc != 0 else math.inf
    dty = (1.0 / abs(dr)) if dr != 0 else math.inf

    out: List[Tuple[int, int]] = [(0, 0)]
    while min(tx, ty) < 1.0 - 1e-12:
        if math.isclose(tx, ty, rel_tol=0.0, abs_tol=1e-12):
            out.append((row, col + sx))
            out.append((row + sy, col))
            col += sx
            row += sy
            tx += dtx
            ty += dty
        elif tx < ty:
            col += sx
            tx += dtx
        else:
            row += sy
            ty += dty
        out.append((row, col))
    if out[-1] != (dr, dc):
        out.append((dr, dc))
    return tuple(out)


@lru_cache(maxsize=16)
def _compiled_los_trie(max_radius_cells: int, radius_ratio: float):
    """Compile supercover rays inside `hypot(dr, dc) <= radius_ratio` into a BFS prefix trie.

    Evaluating visibility for K candidates across all disk cells then reduces to
    vectorized boolean array indexing level-by-level in NumPy (~3 ms per room) while
    remaining 100% bit-for-bit identical to `OccupancyGrid.line_of_sight`.
    """
    r_lim = radius_ratio + 1e-9
    disk_offsets: List[Tuple[int, int]] = []
    for dr in range(-max_radius_cells, max_radius_cells + 1):
        for dc in range(-max_radius_cells, max_radius_cells + 1):
            if math.hypot(dr, dc) <= r_lim:
                disk_offsets.append((dr, dc))

    # Node 0 is root (0, 0)
    trie_children: List[Dict[Tuple[int, int], int]] = [{}]
    node_parent: List[int] = [0]
    node_step: List[Tuple[int, int]] = [(0, 0)]
    node_depth: List[int] = [0]
    terminal_nodes: List[int] = []

    for dr, dc in disk_offsets:
        steps = _supercover_cell_offsets(dr, dc)
        cur = 0
        for step in steps[1:]:
            nxt = trie_children[cur].get(step)
            if nxt is None:
                nxt = len(node_parent)
                trie_children[cur][step] = nxt
                trie_children.append({})
                node_parent.append(cur)
                node_step.append(step)
                node_depth.append(node_depth[cur] + 1)
            cur = nxt
        terminal_nodes.append(cur)

    max_depth = max(node_depth) if node_depth else 0
    levels = []
    for d in range(1, max_depth + 1):
        ids = [i for i, dep in enumerate(node_depth) if dep == d]
        parents = np.asarray([node_parent[i] for i in ids], dtype=np.int32)
        drs = np.asarray([node_step[i][0] for i in ids], dtype=np.int32)
        dcs = np.asarray([node_step[i][1] for i in ids], dtype=np.int32)
        node_ids = np.asarray(ids, dtype=np.int32)
        levels.append((node_ids, parents, drs, dcs))

    disk_dr = np.asarray([o[0] for o in disk_offsets], dtype=np.int32)
    disk_dc = np.asarray([o[1] for o in disk_offsets], dtype=np.int32)
    term_arr = np.asarray(terminal_nodes, dtype=np.int32)
    return len(node_parent), levels, disk_dr, disk_dc, term_arr


def compute_visibility_matrix(
    grid: OccupancyGrid,
    candidate_cells: np.ndarray,
    free_index_map: np.ndarray,
    num_free: int,
    detection_radius_m: float,
) -> np.ndarray:
    """Return boolean visibility matrix `(K, num_free)` matching `grid.line_of_sight` within `r_det`."""
    k_count = len(candidate_cells)
    if k_count == 0 or num_free == 0:
        return np.zeros((k_count, num_free), dtype=bool)

    ratio = round(detection_radius_m / grid.resolution_m, 9)
    r_cells = int(math.floor(ratio + 1e-9))
    num_nodes, levels, disk_dr, disk_dc, term_arr = _compiled_los_trie(r_cells, ratio)

    free_pad = np.pad(grid.cells == FREE, r_cells, mode="constant", constant_values=False)
    idx_pad = np.pad(free_index_map, r_cells, mode="constant", constant_values=-1)

    pr = candidate_cells[:, 0].astype(np.int32) + r_cells
    pc = candidate_cells[:, 1].astype(np.int32) + r_cells

    node_ok = np.zeros((k_count, num_nodes), dtype=bool)
    node_ok[:, 0] = free_pad[pr, pc]

    for node_ids, parents, drs, dcs in levels:
        step_free = free_pad[pr[:, None] + drs[None, :], pc[:, None] + dcs[None, :]]
        node_ok[:, node_ids] = node_ok[:, parents] & step_free

    disk_vis = node_ok[:, term_arr]
    target_indices = idx_pad[pr[:, None] + disk_dr[None, :], pc[:, None] + disk_dc[None, :]]

    vis = np.zeros((k_count, num_free), dtype=bool)
    k_rows, d_cols = np.nonzero(disk_vis & (target_indices >= 0))
    vis[k_rows, target_indices[k_rows, d_cols]] = True
    return vis


def navigable_mask(grid: OccupancyGrid, robot_radius_m: float) -> Tuple[np.ndarray, np.ndarray]:
    """Return `(allowed_mask, clearance_m)` where `allowed_mask` is obstacle-inflated known-free floor."""
    clearance = grid.clearance_m()
    allowed = (grid.cells == FREE) & (clearance >= robot_radius_m)
    return allowed, clearance


def reachable_component(allowed: np.ndarray, start_cell: Tuple[int, int]) -> np.ndarray:
    """8-connected no-corner-cutting reachable component (identical to 4-connected component on `allowed`)."""
    h, w = allowed.shape
    reached = np.zeros((h, w), dtype=bool)
    sr, sc = start_cell
    if not (0 <= sr < h and 0 <= sc < w) or not allowed[sr, sc]:
        return reached
    reached[sr, sc] = True
    stack = [(sr, sc)]
    while stack:
        r, c = stack.pop()
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < h and 0 <= nc < w and allowed[nr, nc] and not reached[nr, nc]:
                reached[nr, nc] = True
                stack.append((nr, nc))
    return reached


def plan_astar_cells(
    allowed: np.ndarray,
    start_cell: Tuple[int, int],
    goal_cell: Tuple[int, int],
    resolution_m: float,
) -> Tuple[Tuple[Tuple[int, int], ...], float]:
    """8-connected obstacle-inflated A* with octile heuristic and strict no-corner-cutting."""
    if start_cell == goal_cell:
        if not allowed[start_cell]:
            raise ValueError(f"start cell {start_cell} is not navigable")
        return (start_cell,), 0.0

    h, w = allowed.shape
    if not (0 <= start_cell[0] < h and 0 <= start_cell[1] < w and allowed[start_cell]):
        raise ValueError(f"start cell {start_cell} is outside navigable mask")
    if not (0 <= goal_cell[0] < h and 0 <= goal_cell[1] < w and allowed[goal_cell]):
        raise ValueError(f"goal cell {goal_cell} is outside navigable mask")

    gr, gc = goal_cell

    def heuristic(r: int, c: int) -> float:
        dr = abs(gr - r)
        dc = abs(gc - c)
        return resolution_m * (max(dr, dc) + (_SQRT2 - 1.0) * min(dr, dc))

    g_score: Dict[Tuple[int, int], float] = {start_cell: 0.0}
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    open_heap: List[Tuple[float, float, Tuple[int, int]]] = [(heuristic(*start_cell), 0.0, start_cell)]
    closed = set()

    while open_heap:
        _, g_cur, cur = heapq.heappop(open_heap)
        if cur in closed:
            continue
        if cur == goal_cell:
            path: List[Tuple[int, int]] = [cur]
            while cur in came_from:
                cur = came_from[cur]
                path.append(cur)
            path.reverse()
            return tuple(path), float(g_cur)
        closed.add(cur)
        r, c = cur
        for dr, dc, step_mult in _NEIGHBOURS_8:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < h and 0 <= nc < w) or not allowed[nr, nc]:
                continue
            if dr != 0 and dc != 0:
                # Forbid diagonal corner-cutting across inflated obstacles / unknown cells
                if not (allowed[r + dr, c] and allowed[r, c + dc]):
                    continue
            nxt = (nr, nc)
            if nxt in closed:
                continue
            ng = g_cur + step_mult * resolution_m
            if ng + 1e-12 < g_score.get(nxt, math.inf):
                g_score[nxt] = ng
                came_from[nxt] = cur
                heapq.heappush(open_heap, (ng + heuristic(nr, nc), ng, nxt))

    raise ValueError(f"No obstacle-free path between {start_cell} and {goal_cell}")


def _segment_allowed(grid: OccupancyGrid, allowed: np.ndarray, a_xy: Tuple[float, float], b_xy: Tuple[float, float]) -> bool:
    for cell in grid.segment_cells(a_xy, b_xy):
        if not grid.in_bounds(cell) or not allowed[cell]:
            return False
    return True


def simplify_path_waypoints(
    grid: OccupancyGrid,
    allowed: np.ndarray,
    cells: Sequence[Tuple[int, int]],
    start_xy: Optional[Tuple[float, float]] = None,
    end_xy: Optional[Tuple[float, float]] = None,
) -> Tuple[Tuple[float, float], ...]:
    """String-pull an A* cell chain into smooth LOS waypoints that remain strictly inside `allowed`."""
    if not cells:
        return ()
    if len(cells) == 1:
        c0 = grid.cell_to_world(cells[0])
        s0 = (float(start_xy[0]), float(start_xy[1])) if start_xy is not None else c0
        e0 = (float(end_xy[0]), float(end_xy[1])) if end_xy is not None else c0
        return (s0,) if math.hypot(e0[0] - s0[0], e0[1] - s0[1]) < 1e-9 else (s0, e0)
    pts = [grid.cell_to_world(c) for c in cells]
    if start_xy is not None:
        pts[0] = (float(start_xy[0]), float(start_xy[1]))
    if end_xy is not None:
        pts[-1] = (float(end_xy[0]), float(end_xy[1]))
    if len(pts) == 2:
        return (pts[0],) if math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]) < 1e-9 else (pts[0], pts[1])

    out = [pts[0]]
    idx = 0
    n = len(pts)
    while idx < n - 1:
        furthest = idx + 1
        for probe in range(n - 1, idx + 1, -1):
            if _segment_allowed(grid, allowed, pts[idx], pts[probe]):
                furthest = probe
                break
        if math.hypot(pts[furthest][0] - out[-1][0], pts[furthest][1] - out[-1][1]) > 1e-9:
            out.append(pts[furthest])
        idx = furthest
    return tuple(out)


def sector_to_world_bearing(sector: str, camera_pose: Pose2D) -> Optional[float]:
    """Map an ESP32 camera-frame departure sector ('left'/'center'/'right') to a world bearing (Risk 4).

    `camera_pose.yaw_rad` points along the ESP32-CAM optical axis toward the entrance door:
      - `'left'`   (negative image x drift): camera-left  = `yaw_rad + pi/2`
      - `'right'`  (positive image x drift): camera-right = `yaw_rad - pi/2`
      - `'center'` (near-zero drift): inward from door along camera axis = `yaw_rad + pi`
    """
    norm = normalize_sector(sector)
    if norm == DepartureSector.LEFT.value:
        return _wrap_angle(camera_pose.yaw_rad + math.pi / 2.0)
    if norm == DepartureSector.RIGHT.value:
        return _wrap_angle(camera_pose.yaw_rad - math.pi / 2.0)
    if norm == DepartureSector.CENTER.value:
        return _wrap_angle(camera_pose.yaw_rad + math.pi)
    return None


def _classify_viewpoint_sector_matches(
    vp_xys: Sequence[Tuple[float, float]],
    sector: str,
    camera_pose: Optional[Pose2D],
    center_band_m: float,
) -> Tuple[List[bool], bool, Optional[float]]:
    """Identify which viewpoints belong to the requested departure sector."""
    norm = normalize_sector(sector)
    n = len(vp_xys)
    if norm == DepartureSector.UNKNOWN.value or camera_pose is None or n == 0:
        return [False] * n, False, None

    world_bearing = sector_to_world_bearing(norm, camera_pose)
    # Camera-right unit vector: +lat = image right ('right'), -lat = image left ('left')
    rx = math.sin(camera_pose.yaw_rad)
    ry = -math.cos(camera_pose.yaw_rad)
    lats = [(x - camera_pose.x_m) * rx + (y - camera_pose.y_m) * ry for x, y in vp_xys]

    if norm == DepartureSector.LEFT.value:
        matches = [lat < -center_band_m for lat in lats]
        if not any(matches):
            matches = [lat < -1e-6 for lat in lats]
        if not any(matches):
            matches[int(np.argmin(lats))] = True
    elif norm == DepartureSector.RIGHT.value:
        matches = [lat > center_band_m for lat in lats]
        if not any(matches):
            matches = [lat > 1e-6 for lat in lats]
        if not any(matches):
            matches[int(np.argmax(lats))] = True
    else:  # CENTER
        matches = [abs(lat) <= center_band_m for lat in lats]
        if not any(matches):
            matches[int(np.argmin([abs(lat) for lat in lats]))] = True

    return matches, True, world_bearing


def _nn_two_opt_open_tour(
    dist_matrix: np.ndarray,
    anchor_node: int,
    target_nodes: Sequence[int],
    max_iters: int = 100,
) -> List[int]:
    """Order `target_nodes` starting from `anchor_node` via Nearest-Neighbour + open-path 2-opt."""
    remaining = list(target_nodes)
    if len(remaining) <= 1:
        return remaining

    order: List[int] = []
    cur = anchor_node
    while remaining:
        best_idx = min(range(len(remaining)), key=lambda i: (dist_matrix[cur, remaining[i]], remaining[i]))
        nxt = remaining.pop(best_idx)
        order.append(nxt)
        cur = nxt

    k = len(order)
    for _ in range(max_iters):
        improved = False
        for i in range(k - 1):
            prev_node = anchor_node if i == 0 else order[i - 1]
            for j in range(i + 1, k):
                old_cost = dist_matrix[prev_node, order[i]]
                new_cost = dist_matrix[prev_node, order[j]]
                if j + 1 < k:
                    nxt_node = order[j + 1]
                    old_cost += dist_matrix[order[j], nxt_node]
                    new_cost += dist_matrix[order[i], nxt_node]
                if new_cost + 1e-9 < old_cost:
                    order[i : j + 1] = reversed(order[i : j + 1])
                    improved = True
        if not improved:
            break

    return order


def _dijkstra_from_source(
    allowed: np.ndarray,
    source_cell: Tuple[int, int],
    target_cells: Sequence[Tuple[int, int]],
    resolution_m: float,
) -> Dict[Tuple[int, int], Tuple[Tuple[Tuple[int, int], ...], float]]:
    """Single-source shortest paths on the 8-connected no-corner-cutting grid to all `target_cells`."""
    targets_needed = set(target_cells)
    results: Dict[Tuple[int, int], Tuple[Tuple[Tuple[int, int], ...], float]] = {}
    if source_cell in targets_needed:
        results[source_cell] = ((source_cell,), 0.0)
        targets_needed.remove(source_cell)
    if not targets_needed:
        return results

    h, w = allowed.shape
    g_score: Dict[Tuple[int, int], float] = {source_cell: 0.0}
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    heap: List[Tuple[float, Tuple[int, int]]] = [(0.0, source_cell)]
    closed = set()

    while heap and targets_needed:
        g_cur, cur = heapq.heappop(heap)
        if cur in closed:
            continue
        closed.add(cur)
        if cur in targets_needed:
            path: List[Tuple[int, int]] = [cur]
            p = cur
            while p in came_from:
                p = came_from[p]
                path.append(p)
            path.reverse()
            results[cur] = (tuple(path), float(g_cur))
            targets_needed.remove(cur)
            if not targets_needed:
                break

        r, c = cur
        for dr, dc, step_mult in _NEIGHBOURS_8:
            nr, nc = r + dr, c + dc
            if not (0 <= nr < h and 0 <= nc < w) or not allowed[nr, nc]:
                continue
            if dr != 0 and dc != 0:
                if not (allowed[r + dr, c] and allowed[r, c + dc]):
                    continue
            nxt = (nr, nc)
            if nxt in closed:
                continue
            ng = g_cur + step_mult * resolution_m
            if ng + 1e-12 < g_score.get(nxt, math.inf):
                g_score[nxt] = ng
                came_from[nxt] = cur
                heapq.heappush(heap, (ng, nxt))

    if targets_needed:
        raise ValueError(f"Unreachable tour targets from {source_cell}: {sorted(targets_needed)}")
    return results


def _load_or_copy_grid(grid_or_path: Union[OccupancyGrid, str, Path]) -> OccupancyGrid:
    if isinstance(grid_or_path, OccupancyGrid):
        return grid_or_path
    if isinstance(grid_or_path, (str, Path)):
        return OccupancyGrid.load(grid_or_path)
    raise TypeError(f"Expected OccupancyGrid or path, got {type(grid_or_path).__name__}")


class CoveragePlanner:
    """Greedy LOS set-cover + NN/2-opt + obstacle-inflated A* planner (Spec §4.6, Plan §4.3)."""

    def __init__(self, config: Optional[CoverageConfig] = None) -> None:
        self.cfg = CoverageConfig.from_toml() if config is None else config

    @classmethod
    def from_config(cls, config_path: Optional[Union[str, Path, Dict[str, Any]]] = None) -> "CoveragePlanner":
        return cls(CoverageConfig.from_toml(config_path))

    def plan(
        self,
        grid_or_path: Union[OccupancyGrid, str, Path],
        start_pose: Optional[Union[Pose2D, Sequence[float]]] = None,
        *,
        sector: Union[str, DepartureSector, None] = None,
        camera_pose: Optional[Union[Pose2D, Sequence[float]]] = None,
    ) -> CoveragePlan:
        t0 = time.perf_counter()
        grid = _load_or_copy_grid(grid_or_path)

        if start_pose is None:
            if grid.guarding_pose is None:
                raise ValueError("start_pose is required when grid.guarding_pose is None")
            pose = grid.guarding_pose
        else:
            pose = _coerce_pose(start_pose)

        cam_pose = _coerce_pose(camera_pose) if camera_pose is not None else grid.guarding_pose
        norm_sector = normalize_sector(sector)

        start_cell = grid.world_to_cell(pose.x_m, pose.y_m)
        if start_cell is None:
            raise ValueError(f"start_pose ({pose.x_m}, {pose.y_m}) lies outside map bounds")

        free_cells = np.argwhere(grid.cells == FREE)
        total_free = int(len(free_cells))
        if total_free == 0:
            raise ValueError("OccupancyGrid contains zero known-free cells")

        allowed, clearance = navigable_mask(grid, self.cfg.robot_radius_m)
        if not allowed[start_cell]:
            raise ValueError(
                f"start_pose cell {start_cell} is not navigable at robot_radius_m={self.cfg.robot_radius_m}"
            )

        reached = reachable_component(allowed, start_cell)
        reachable_rc = np.argwhere(reached)
        reachable_count = int(len(reachable_rc))

        free_index_map = np.full(grid.cells.shape, -1, dtype=np.int32)
        free_index_map[free_cells[:, 0], free_cells[:, 1]] = np.arange(total_free, dtype=np.int32)

        # Coarse candidate lattice (always including start_cell), refined if coverage_target is not yet reached
        stride = max(1, int(round(self.cfg.candidate_stride_m / grid.resolution_m)))
        lattice_mask = reached.copy()
        if stride > 1:
            sub = np.zeros_like(reached)
            sub[start_cell[0] % stride :: stride, start_cell[1] % stride :: stride] = True
            sub[start_cell] = True
            lattice_mask = reached & sub

        cand_rc = np.argwhere(lattice_mask)
        vis = compute_visibility_matrix(grid, cand_rc, free_index_map, total_free, self.cfg.detection_radius_m)

        selected_rc, selected_vis = self._greedy_select(
            grid, cand_rc, vis, clearance, pose, total_free
        )

        covered = np.any(selected_vis, axis=0) if len(selected_vis) else np.zeros(total_free, dtype=bool)
        if covered.sum() / total_free + 1e-9 < self.cfg.coverage_target and stride > 1:
            extra_mask = reached & ~lattice_mask
            extra_rc = np.argwhere(extra_mask)
            if len(extra_rc):
                extra_vis = compute_visibility_matrix(
                    grid, extra_rc, free_index_map, total_free, self.cfg.detection_radius_m
                )
                all_rc = np.vstack([cand_rc, extra_rc])
                all_vis = np.vstack([vis, extra_vis])
                selected_rc, selected_vis = self._greedy_select(
                    grid, all_rc, all_vis, clearance, pose, total_free
                )
                covered = np.any(selected_vis, axis=0)

        # Prune any chosen viewpoint made redundant by later viewpoints while preserving coverage_target
        selected_rc, selected_vis = self._prune_redundant(selected_rc, selected_vis, total_free)
        covered = np.any(selected_vis, axis=0)

        # Build pairwise A* shortest paths between start_cell and selected viewpoints
        vp_cells = [tuple(int(v) for v in rc) for rc in selected_rc]
        vp_xys = [grid.cell_to_world(c) for c in vp_cells]

        all_nodes = [start_cell] + vp_cells
        num_nodes = len(all_nodes)
        dist_mat = np.zeros((num_nodes, num_nodes), dtype=np.float64)
        path_cache: Dict[Tuple[int, int], Tuple[Tuple[int, int], ...]] = {}

        for u_idx, src in enumerate(all_nodes):
            targets = [all_nodes[v_idx] for v_idx in range(num_nodes) if v_idx != u_idx]
            found = _dijkstra_from_source(allowed, src, targets, grid.resolution_m)
            path_cache[(u_idx, u_idx)] = (src,)
            for v_idx, dst in enumerate(all_nodes):
                if v_idx == u_idx:
                    continue
                p_cells, length_m = found[dst]
                dist_mat[u_idx, v_idx] = length_m
                path_cache[(u_idx, v_idx)] = p_cells

        sector_matches, sector_applied, sector_bearing = _classify_viewpoint_sector_matches(
            vp_xys, norm_sector, cam_pose, self.cfg.center_sector_band_m
        )

        vp_node_indices = list(range(1, num_nodes))
        if sector_applied:
            pref_nodes = [idx for idx, m in zip(vp_node_indices, sector_matches) if m]
            rest_nodes = [idx for idx, m in zip(vp_node_indices, sector_matches) if not m]
            ordered_pref = _nn_two_opt_open_tour(dist_mat, 0, pref_nodes, max_iters=self.cfg.two_opt_max_iters)
            anchor = ordered_pref[-1] if ordered_pref else 0
            ordered_rest = _nn_two_opt_open_tour(dist_mat, anchor, rest_nodes, max_iters=self.cfg.two_opt_max_iters)
            ordered_nodes = ordered_pref + ordered_rest
        else:
            ordered_nodes = _nn_two_opt_open_tour(dist_mat, 0, vp_node_indices, max_iters=self.cfg.two_opt_max_iters)

        # Assemble ordered Viewpoints, TourLegs, and concatenated simplified waypoints
        ordered_viewpoints: List[Viewpoint] = []
        seen_cov = np.zeros(total_free, dtype=bool)
        for tour_idx, node_id in enumerate(ordered_nodes):
            orig_i = node_id - 1
            v_mask = selected_vis[orig_i]
            newly = int(np.sum(v_mask & ~seen_cov))
            seen_cov |= v_mask
            cx, cy = vp_xys[orig_i]
            ordered_viewpoints.append(
                Viewpoint(
                    index=tour_idx,
                    cell=vp_cells[orig_i],
                    x_m=cx,
                    y_m=cy,
                    newly_covered_cells=newly,
                    visible_free_cells=int(np.sum(v_mask)),
                    sector_match=bool(sector_matches[orig_i]),
                )
            )

        legs: List[TourLeg] = []
        merged_waypoints: List[Tuple[float, float]] = [(pose.x_m, pose.y_m)]
        prev_node = 0
        for leg_i, node_id in enumerate(ordered_nodes):
            p_cells = path_cache[(prev_node, node_id)]
            s_xy = (pose.x_m, pose.y_m) if leg_i == 0 else grid.cell_to_world(all_nodes[prev_node])
            e_xy = grid.cell_to_world(all_nodes[node_id])
            length_m = math.hypot(e_xy[0] - s_xy[0], e_xy[1] - s_xy[1]) if len(p_cells) == 1 else float(dist_mat[prev_node, node_id])
            dense_xy = tuple(grid.cell_to_world(c) for c in p_cells)
            simp_xy = simplify_path_waypoints(grid, allowed, p_cells, start_xy=s_xy, end_xy=e_xy)
            legs.append(
                TourLeg(
                    start_xy=s_xy,
                    end_xy=e_xy,
                    cells=p_cells,
                    path_xy=dense_xy,
                    waypoints_xy=simp_xy,
                    length_m=length_m,
                )
            )
            for wp in simp_xy[1:]:
                if math.hypot(wp[0] - merged_waypoints[-1][0], wp[1] - merged_waypoints[-1][1]) > 1e-9:
                    merged_waypoints.append(wp)
            prev_node = node_id

        covered_count = int(np.sum(covered))
        cov_frac = covered_count / float(total_free)
        plan_time_s = time.perf_counter() - t0

        return CoveragePlan(
            start_pose=pose,
            viewpoints=tuple(ordered_viewpoints),
            legs=tuple(legs),
            waypoints_xy=tuple(merged_waypoints),
            total_free_cells=total_free,
            reachable_free_cells=reachable_count,
            covered_free_cells=covered_count,
            coverage_fraction=cov_frac,
            target_met=bool(cov_frac + 1e-9 >= self.cfg.coverage_target),
            tour_length_m=sum(leg.length_m for leg in legs),
            plan_time_s=plan_time_s,
            sector_requested=norm_sector,
            sector_applied=sector_applied,
            sector_world_bearing_rad=sector_bearing,
            detection_radius_m=self.cfg.detection_radius_m,
            coverage_target=self.cfg.coverage_target,
            robot_radius_m=self.cfg.robot_radius_m,
        )

    def _greedy_select(
        self,
        grid: OccupancyGrid,
        cand_rc: np.ndarray,
        vis: np.ndarray,
        clearance: np.ndarray,
        pose: Pose2D,
        total_free: int,
    ) -> Tuple[np.ndarray, np.ndarray]:
        k_count = len(cand_rc)
        covered = np.zeros(total_free, dtype=bool)
        used = np.zeros(k_count, dtype=bool)
        chosen_indices: List[int] = []

        cand_x = grid.origin[0] + (cand_rc[:, 1] + 0.5) * grid.resolution_m
        cand_y = grid.origin[1] + (cand_rc[:, 0] + 0.5) * grid.resolution_m
        cand_clear = np.minimum(clearance[cand_rc[:, 0], cand_rc[:, 1]], 0.35)
        anchor_x, anchor_y = pose.x_m, pose.y_m

        target_cells = math.ceil(self.cfg.coverage_target * total_free - 1e-9)
        while int(covered.sum()) < target_cells:
            gains = (vis & ~covered[None, :]).sum(axis=1)
            gains[used] = -1
            max_gain = int(gains.max())
            if max_gain <= 0:
                break
            # Tie-break among candidates within 1 cell of max_gain by clearance and proximity to current anchor
            near_top = np.flatnonzero((gains == max_gain) & ~used)
            if len(near_top) == 1:
                best = int(near_top[0])
            else:
                dists = np.hypot(cand_x[near_top] - anchor_x, cand_y[near_top] - anchor_y)
                scores = cand_clear[near_top] - 0.10 * dists
                best = int(near_top[int(np.argmax(scores))])

            used[best] = True
            chosen_indices.append(best)
            covered |= vis[best]
            anchor_x, anchor_y = float(cand_x[best]), float(cand_y[best])

        if not chosen_indices:
            # Fallback if start/reachable sees 0 free cells (theoretically impossible since start is FREE)
            chosen_indices.append(0)

        idx_arr = np.asarray(chosen_indices, dtype=np.int32)
        return cand_rc[idx_arr], vis[idx_arr]

    def _prune_redundant(
        self,
        selected_rc: np.ndarray,
        selected_vis: np.ndarray,
        total_free: int,
    ) -> Tuple[np.ndarray, np.ndarray]:
        if len(selected_rc) <= 1:
            return selected_rc, selected_vis
        keep = list(range(len(selected_rc)))
        target_cells = math.ceil(self.cfg.coverage_target * total_free - 1e-9)
        changed = True
        while changed and len(keep) > 1:
            changed = False
            for pos in range(len(keep)):
                trial = keep[:pos] + keep[pos + 1 :]
                cov = int(np.any(selected_vis[trial], axis=0).sum())
                if cov >= target_cells:
                    keep = trial
                    changed = True
                    break
        keep_arr = np.asarray(keep, dtype=np.int32)
        return selected_rc[keep_arr], selected_vis[keep_arr]


def plan_lawnmower_baseline(
    grid_or_path: Union[OccupancyGrid, str, Path],
    start_pose: Optional[Union[Pose2D, Sequence[float]]] = None,
    config: Optional[CoverageConfig] = None,
) -> CoveragePlan:
    """Boustrophedon (lawnmower) sweep baseline over reachable known-free cells (Plan §4.3).

    Sweeps parallel horizontal rows in alternating left-to-right / right-to-left order
    and connects consecutive strip waypoints via the same obstacle-inflated A* grid.
    """
    t0 = time.perf_counter()
    cfg = CoverageConfig.from_toml() if config is None else config
    grid = _load_or_copy_grid(grid_or_path)
    if start_pose is None:
        if grid.guarding_pose is None:
            raise ValueError("start_pose is required when grid.guarding_pose is None")
        pose = grid.guarding_pose
    else:
        pose = _coerce_pose(start_pose)

    start_cell = grid.world_to_cell(pose.x_m, pose.y_m)
    if start_cell is None:
        raise ValueError("start_pose outside map")
    free_cells = np.argwhere(grid.cells == FREE)
    total_free = int(len(free_cells))
    if total_free == 0:
        raise ValueError("OccupancyGrid contains zero known-free cells")

    allowed, _ = navigable_mask(grid, cfg.robot_radius_m)
    if not allowed[start_cell]:
        raise ValueError("start_pose cell is not navigable")
    reached = reachable_component(allowed, start_cell)
    reachable_rc = np.argwhere(reached)
    reachable_count = int(len(reachable_rc))

    free_index_map = np.full(grid.cells.shape, -1, dtype=np.int32)
    free_index_map[free_cells[:, 0], free_cells[:, 1]] = np.arange(total_free, dtype=np.int32)

    r_min, c_min = int(reachable_rc[:, 0].min()), int(reachable_rc[:, 1].min())
    r_max, c_max = int(reachable_rc[:, 0].max()), int(reachable_rc[:, 1].max())

    # Coarsest boustrophedon spacing <= r_det / sqrt(2) that meets coverage_target (or refines down to 0.5 m)
    base_spacing_m = max(grid.resolution_m, cfg.detection_radius_m / _SQRT2)
    sweep_cells: List[Tuple[int, int]] = []
    vis = np.zeros((0, total_free), dtype=bool)
    for scale in (1.0, 0.65, 0.40, 0.25):
        step_cells = max(1, int(round((base_spacing_m * scale) / grid.resolution_m)))
        row_indices = list(range(r_min, r_max + 1, step_cells))
        if row_indices[-1] != r_max:
            row_indices.append(r_max)

        pts: List[Tuple[int, int]] = []
        seen_set = set()
        for strip_i, r in enumerate(row_indices):
            cols = np.flatnonzero(reached[r, :])
            if len(cols) == 0:
                continue
            sampled_cols = list(cols[::step_cells])
            if int(cols[-1]) != sampled_cols[-1]:
                sampled_cols.append(int(cols[-1]))
            if strip_i % 2 == 1:
                sampled_cols.reverse()
            for c in sampled_cols:
                rc = (int(r), int(c))
                if rc not in seen_set:
                    seen_set.add(rc)
                    pts.append(rc)

        if not pts:
            pts = [start_cell]
        cand_arr = np.asarray(pts, dtype=np.int32)
        vis = compute_visibility_matrix(grid, cand_arr, free_index_map, total_free, cfg.detection_radius_m)
        sweep_cells = pts
        cov_now = int(np.any(vis, axis=0).sum()) / float(total_free)
        if cov_now + 1e-9 >= cfg.coverage_target:
            break

    # Connect boustrophedon stops sequentially with obstacle-inflated A*
    legs: List[TourLeg] = []
    viewpoints: List[Viewpoint] = []
    merged_waypoints: List[Tuple[float, float]] = [(pose.x_m, pose.y_m)]
    seen_cov = np.zeros(total_free, dtype=bool)
    cur_cell = start_cell

    for idx, nxt_cell in enumerate(sweep_cells):
        p_cells, length_m = plan_astar_cells(allowed, cur_cell, nxt_cell, grid.resolution_m)
        s_xy = (pose.x_m, pose.y_m) if idx == 0 else grid.cell_to_world(cur_cell)
        e_xy = grid.cell_to_world(nxt_cell)
        if len(p_cells) == 1:
            length_m = math.hypot(e_xy[0] - s_xy[0], e_xy[1] - s_xy[1])
        dense_xy = tuple(grid.cell_to_world(c) for c in p_cells)
        simp_xy = simplify_path_waypoints(grid, allowed, p_cells, start_xy=s_xy, end_xy=e_xy)
        legs.append(
            TourLeg(
                start_xy=s_xy,
                end_xy=e_xy,
                cells=p_cells,
                path_xy=dense_xy,
                waypoints_xy=simp_xy,
                length_m=length_m,
            )
        )
        for wp in simp_xy[1:]:
            if math.hypot(wp[0] - merged_waypoints[-1][0], wp[1] - merged_waypoints[-1][1]) > 1e-9:
                merged_waypoints.append(wp)

        v_mask = vis[idx]
        newly = int(np.sum(v_mask & ~seen_cov))
        seen_cov |= v_mask
        viewpoints.append(
            Viewpoint(
                index=idx,
                cell=nxt_cell,
                x_m=e_xy[0],
                y_m=e_xy[1],
                newly_covered_cells=newly,
                visible_free_cells=int(np.sum(v_mask)),
                sector_match=False,
            )
        )
        cur_cell = nxt_cell

    covered_count = int(seen_cov.sum())
    cov_frac = covered_count / float(total_free)
    plan_time_s = time.perf_counter() - t0

    return CoveragePlan(
        start_pose=pose,
        viewpoints=tuple(viewpoints),
        legs=tuple(legs),
        waypoints_xy=tuple(merged_waypoints),
        total_free_cells=total_free,
        reachable_free_cells=reachable_count,
        covered_free_cells=covered_count,
        coverage_fraction=cov_frac,
        target_met=bool(cov_frac + 1e-9 >= cfg.coverage_target),
        tour_length_m=sum(leg.length_m for leg in legs),
        plan_time_s=plan_time_s,
        sector_requested=DepartureSector.UNKNOWN.value,
        sector_applied=False,
        sector_world_bearing_rad=None,
        detection_radius_m=cfg.detection_radius_m,
        coverage_target=cfg.coverage_target,
        robot_radius_m=cfg.robot_radius_m,
    )
