"""Offline check of the free-space carving (sentry/nav/freespace.py) against a KNOWN synthetic room, driven along the pose path of a saved explore log.

The saved logs hold no detections, so the world is simulated: a room with walls and 0.6 m furniture blocks at tile multiples (truth grid). At each log pose the camera fan
(CameraGeometry rays, real calibration) is cast into the truth; furniture (and walls when --walls-detected) become obstacle endpoints, the rest of the fan carves floor.
Result per mode: FREE / OCCUPIED counts, false_free (grid FREE where truth is occupied), doors that get a sweet spot, and the 3 spec conditions checked on the TRUTH.

  python -m tools.replay_freespace --log data/explore/c6_live_1202b_2/log.csv --camera-pose calib/camera_pose_tower_1202_1.json --out reports/DoanQuocKien/week-10/map_freespace_1212.json
"""
import argparse
import csv
import json
import math
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from sentry.config import load
from sentry.nav.freespace import fan_columns, seen_floor_points
from sentry.nav.gridmap import FREE, OCCUPIED, UNKNOWN, OccupancyGrid, Pose2D
from sentry.nav.vantage import VantageSelector
from sentry.perception.camera import CameraGeometry, GroundPoint

ROOM = (-1.8, -2.4, 3.6, 2.4)                                   # x0, y0, x1, y1 interior, tile (0.6 m) multiples; start (0, 0) facing +x
FURNITURE = ((1.8, -1.2, 2.4, -0.6), (1.8, 0.6, 2.4, 1.2), (-1.2, 1.2, -0.6, 1.8), (0.6, -2.4, 1.2, -1.8))   # 0.6 m blocks (two against a wall)


def truth_room(grid):
    t = OccupancyGrid(grid.resolution_m, grid.cells.shape[1] * grid.resolution_m, grid.cells.shape[0] * grid.resolution_m, grid.origin)
    rows, cols = np.indices(t.cells.shape)
    xs, ys = t.origin[0] + (cols + .5) * t.resolution_m, t.origin[1] + (rows + .5) * t.resolution_m
    x0, y0, x1, y1 = ROOM
    h = t.resolution_m
    inner = (xs > x0) & (xs < x1) & (ys > y0) & (ys < y1)
    ring = (xs > x0 - h) & (xs < x1 + h) & (ys > y0 - h) & (ys < y1 + h) & ~inner
    t.cells[:] = UNKNOWN
    t.cells[inner] = FREE
    t.cells[ring] = OCCUPIED
    for a, b, c, d in FURNITURE:
        t.cells[(xs > a) & (xs < c) & (ys > b) & (ys < d)] = OCCUPIED
    return t


def read_path(log_csv, every):
    with open(log_csv, newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [Pose2D(float(r["x_m"]), float(r["y_m"]), float(r["yaw_rad"])) for r in rows[::every]]


def cast(truth, x, y, ang, max_m):
    step = truth.resolution_m / 4
    for i in range(1, int(max_m / step) + 1):
        d = i * step
        cell = truth.world_to_cell(x + d * math.cos(ang), y + d * math.sin(ang))
        if cell is None:
            return None
        if truth.cells[cell] == OCCUPIED:
            return d,
    return None


def is_wall(xy):
    """A hit point on the room's wall ring (not on a furniture block)."""
    hx, hy = xy
    on_ring = min(abs(hx - ROOM[0]), abs(hx - ROOM[2]), abs(hy - ROOM[1]), abs(hy - ROOM[3])) < 0.16
    return on_ring and not any(a - .16 < hx < c + .16 and b - .16 < hy < d + .16 for a, b, c, d in FURNITURE)


def simulate(path, geometry, truth, mode, cfg, walls_detected, det_range_m=4.0):
    """mode: off (old behaviour) | obstacle (endpoint rays) | fan (endpoint rays + floor fan). Returns the grid."""
    g = OccupancyGrid.from_config()
    cols = fan_columns(geometry, cfg["range_m"], cfg["step_px"])
    wide = fan_columns(geometry, 1.5, 2)                     # bearings across the whole field of view (the detector sees farther than the fan carves)
    for pose in path:
        pts, boxes = [], []
        seen = set()
        for u, p in wide:
            b = math.atan2(p.left_m, p.forward_m)
            hit = cast(truth, pose.x_m, pose.y_m, pose.yaw_rad + b, det_range_m)
            if hit is None:
                continue
            d = hit[0]
            hx, hy = pose.x_m + d * math.cos(pose.yaw_rad + b), pose.y_m + d * math.sin(pose.yaw_rad + b)
            wall = is_wall((hx, hy))
            if wall and not walls_detected:
                continue
            boxes.append(SimpleNamespace(detection=SimpleNamespace(xyxy=(u - 2, 0, u + 2, 0))))
            key = (round(hx, 1), round(hy, 1))
            if key not in seen:
                seen.add(key)
                pts.append(GroundPoint(d * math.cos(b), d * math.sin(b)))
        obs = SimpleNamespace(obstacles=boxes)
        fan = seen_floor_points(geometry, obs, cfg["range_m"], cfg["step_px"], cfg["margin_px"], cols) if mode == "fan" else ()
        g.update(pose, pts, fan, carve_obstacle_rays=mode in ("obstacle", "fan"))
    return g


def three_conditions(spot, door, truth, clear_truth):
    d = math.hypot(door[0] - spot.x_m, door[1] - spot.y_m)
    los = truth.line_of_sight((spot.x_m, spot.y_m), door, allow_occupied_end=True)
    cell = truth.world_to_cell(spot.x_m, spot.y_m)
    near = float(clear_truth[cell])                          # distance from the spot to the nearest truth wall / furniture
    on_free = bool(truth.cells[cell] == FREE)
    return {"door_in_1p5_3p0": 1.5 <= d <= 3.0, "los_truth": bool(los), "within_1m_of_boundary_truth": near <= 1.0, "spot_on_free_truth": on_free,
            "spot_clear_015_truth": near >= 0.15, "d": round(d, 2), "near": round(near, 2)}


def doors_on_walls(truth, step_m=0.3):
    """Door positions at the centres of the wall-ring cells, every 0.3 m (a door on a cell corner makes the line of sight ambiguous, see declared_room.door_cell_centre)."""
    x0, y0, x1, y1 = ROOM
    h = truth.resolution_m / 2
    out = []
    for x in np.arange(x0 + step_m, x1, step_m):
        out += [(float(x) + h, y0 - h), (float(x) + h, y1 + h)]
    for y in np.arange(y0 + step_m, y1, step_m):
        out += [(x0 - h, float(y) + h), (x1 + h, float(y) + h)]
    return out


def evaluate(grid, truth, doors, start):
    sel = VantageSelector.from_config()
    obs = np.where(truth.cells == OCCUPIED, 0, 1).astype(np.uint8)
    clear_truth = np.maximum(0, cv2.distanceTransform(obs, cv2.DIST_L2, cv2.DIST_MASK_PRECISE) * truth.resolution_m - truth.resolution_m / 2)
    tr = np.logical_and(truth.cells == OCCUPIED, grid.cells == FREE)
    res = {"free": int((grid.cells == FREE).sum()), "occupied": int((grid.cells == OCCUPIED).sum()), "false_free": int(tr.sum()),
           "reachable_cells_r015": int(grid.reachable(start, sel.robot_radius_m).sum()), "doors": len(doors), "doors_with_spot": 0, "all_3_conditions": 0, "failures": []}
    for door in doors:
        s = sel.select(grid, door, start)
        if s is None:
            continue
        res["doors_with_spot"] += 1
        c = three_conditions(s, door, truth, clear_truth)
        if c["door_in_1p5_3p0"] and c["los_truth"] and c["within_1m_of_boundary_truth"] and c["spot_on_free_truth"] and c["spot_clear_015_truth"]:
            res["all_3_conditions"] += 1
        elif len(res["failures"]) < 5:
            res["failures"].append({"door": [round(door[0], 2), round(door[1], 2)], **c})
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--camera", default="calib/camera.json")
    ap.add_argument("--camera-pose", required=True)
    ap.add_argument("--every", type=int, default=3, help="use every Nth log row (detector rate is about 30 Hz)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    geometry = CameraGeometry.from_files(a.camera, a.camera_pose)
    cfg = load()["freespace"]
    path = read_path(a.log, a.every)
    g0 = OccupancyGrid.from_config()
    truth = truth_room(g0)
    doors = doors_on_walls(truth)
    out = {"log": a.log, "poses": len(path), "freespace_cfg": cfg, "room": ROOM, "furniture": FURNITURE, "runs": {}}
    for walls in (False, True):
        for mode in ("off", "obstacle", "fan"):
            t0 = time.time()
            g = simulate(path, geometry, truth, mode, cfg, walls)
            r = evaluate(g, truth, doors, path[0])
            r["seconds"] = round(time.time() - t0, 1)
            out["runs"]["walls_detected=%s|carve=%s" % (walls, mode)] = r
            print("walls_detected=%-5s carve=%-8s" % (walls, mode), {k: v for k, v in r.items() if k != "failures"}, flush=True)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    main()
