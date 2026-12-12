"""Free-space evidence for the room map (opt-in, off by default; see reports/DoanQuocKien/week-10/map_freespace_1212.md).

The 2026-12-02 live runs fed the grid only obstacle endpoints, so the only FREE cells were the driven discs and the vantage selector never found a spot. Two sources of
free floor, both through OccupancyGrid.update():
  1. every resolved obstacle ray (lens -> endpoint) is free up to the endpoint (update(carve_obstacle_rays=True)): the camera saw the floor there;
  2. a fan of floor rays at a fixed ground range, skipped where a detection box covers the pixel column (the floor behind a box is hidden).
RISK: the fan does not know about walls the detector cannot see; it carves through them up to `range_m`. Keep range_m short (config [freespace]) and treat FREE beyond a wall as a
leak (tools/replay_freespace.py reports `false_free`).
"""
import math

from sentry.perception.camera import GroundPoint


def fan_columns(geometry, range_m, step_px=4):
    """(u, GroundPoint) pairs along the image row whose centre-column ground distance is range_m; invalid / out-of-range pixels are dropped."""
    w, h = geometry.size
    cx = geometry.K[0, 2]
    rows = [(v, geometry.ground_point(cx, v)) for v in range(h)]
    below = [(v, p) for v, p in rows if p is not None]
    if not below:
        return []
    v_best = min(below, key=lambda vp: abs(vp[1].forward_m - range_m))[0]
    out = []
    for u in range(0, w, int(step_px)):
        if not geometry.valid[v_best, u]:
            continue
        p = geometry.ground_point(u, v_best)
        if p is not None:
            out.append((u, p))
    return out


def seen_floor_points(geometry, obs, range_m, step_px=4, margin_px=12, columns=None):
    """Fan points for OccupancyGrid.update(seen_floor=...): columns inside a detection box (+margin) are skipped, resolved or not. `columns` caches fan_columns()."""
    if not (math.isfinite(range_m) and range_m > 0):
        raise ValueError("range_m must be finite and > 0")
    cols = columns if columns is not None else fan_columns(geometry, range_m, step_px)
    spans = [(o.detection.xyxy[0] - margin_px, o.detection.xyxy[2] + margin_px) for o in obs.obstacles]
    return tuple(p for u, p in cols if not any(a <= u <= b for a, b in spans))
