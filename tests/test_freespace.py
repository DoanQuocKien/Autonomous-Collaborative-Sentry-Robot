"""Free-space carving: default update() unchanged, obstacle rays carve up to (not into) the endpoint, and the synthetic-room replay yields spots that satisfy the truth."""
from types import SimpleNamespace

import numpy as np
import pytest

from sentry.nav.freespace import seen_floor_points
from sentry.nav.gridmap import FREE, OCCUPIED, UNKNOWN, OccupancyGrid, Pose2D
from sentry.perception.camera import GroundPoint


def test_default_update_has_no_ray_carving_and_flag_carves_to_the_endpoint():
    pose, hit = Pose2D(0, 0, 0), GroundPoint(1.0, 0.0)
    a, b = OccupancyGrid(0.1, 4, 4, (-2, -2)), OccupancyGrid(0.1, 4, 4, (-2, -2))
    a.update(pose, [hit])
    b.update(pose, [hit], carve_obstacle_rays=True)
    assert (a.cells == FREE).sum() < (b.cells == FREE).sum()
    row = b.world_to_cell(0.5, 0.0)
    assert b.cells[row] == FREE and a.cells[row] == UNKNOWN
    assert b.cells[b.world_to_cell(1.0, 0.0)] == OCCUPIED       # the endpoint is never cleared


def test_fan_skips_columns_under_a_detection_box():
    geo = SimpleNamespace(size=(64, 48), K=np.array([[30., 0, 32], [0, 30., 24], [0, 0, 1]]), valid=np.ones((48, 64), bool), ground_point=lambda u, v: GroundPoint(1.0, (32 - u) / 30.))
    cols = [(u, geo.ground_point(u, 30)) for u in range(0, 64, 4)]
    obs = SimpleNamespace(obstacles=[SimpleNamespace(detection=SimpleNamespace(xyxy=(20, 0, 30, 0)))])
    pts = seen_floor_points(geo, obs, 1.0, columns=cols, margin_px=2)
    assert len(pts) == len(cols) - len([u for u, _ in cols if 18 <= u <= 32])


@pytest.mark.skipif(not __import__("pathlib").Path("calib/camera_pose_tower_1202_1.json").exists(), reason="gitignored pose file not in this checkout")
def test_replay_in_synthetic_room_gives_valid_spots():
    from tools.replay_freespace import main
    import csv, math, tempfile, os
    with tempfile.TemporaryDirectory() as d:
        log = os.path.join(d, "log.csv")
        with open(log, "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(("x_m", "y_m", "yaw_rad"))
            for i in range(0, 40):
                w.writerow((0.025 * i, 0.0, 0.0))
            for i in range(40):
                w.writerow((1.0, 0.0, 0.08 * i))
        out = main(["--log", log, "--camera-pose", "calib/camera_pose_tower_1202_1.json", "--every", "4"])
    old = out["runs"]["walls_detected=True|carve=off"]
    new = out["runs"]["walls_detected=True|carve=obstacle"]
    assert old["doors_with_spot"] == 0 and new["doors_with_spot"] > 0 and new["all_3_conditions"] >= 0.9 * new["doors_with_spot"] and new["false_free"] == 0
