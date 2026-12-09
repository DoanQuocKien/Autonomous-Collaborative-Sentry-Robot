"""T0 unit tests for `tools/evaluate_map_tape.py` (Carry-over C6, Week 9, kouun-rokku)."""
import json
import math
import pytest

from sentry.nav.declared_room import declared_grid
from sentry.nav.gridmap import OCCUPIED, OccupancyGrid, Pose2D
from tools.evaluate_map_tape import (
    evaluate_map_against_tape,
    load_tape_obstacles,
    main,
    run_synthetic_demo,
)


def test_d1_template_csv_and_world_csv_loading_with_pose_transform(tmp_path):
    csv_path = tmp_path / "tape.csv"
    csv_path.write_text(
        "obstacle_id,label,tape_distance_m,lateral_offset_m,use_in_metric\n"
        "obs_1,box,1.0,0.5,yes\n"
        "obs_2,chair,2.0,-0.3,yes\n"
        "obs_skip,bag,1.2,0.0,no\n",
        encoding="utf-8",
    )
    # Robot facing +y (yaw = pi/2) at (1.0, 2.0): forward=+y, left=-x
    obs, excluded = load_tape_obstacles(csv_path, default_pose=Pose2D(1.0, 2.0, math.pi / 2.0))
    assert excluded == ["obs_skip"]
    assert len(obs) == 2
    assert obs[0]["world_x_m"] == pytest.approx(0.5, abs=1e-6)
    assert obs[0]["world_y_m"] == pytest.approx(3.0, abs=1e-6)
    assert obs[1]["world_x_m"] == pytest.approx(1.3, abs=1e-6)
    assert obs[1]["world_y_m"] == pytest.approx(4.0, abs=1e-6)


def test_wall_shell_exclusion_prevents_false_pass_near_declared_wall(tmp_path):
    shell = OccupancyGrid(resolution_m=0.10, width_m=6.0, height_m=6.0, origin=(-1.0, -3.0))
    declared_grid((0.0, -2.0, 4.0, 2.0), walls=[(0.0, -2.0, 4.0, -2.0)], grid=shell)
    # Run produced NO detected obstacles at all — only the declared wall at y = -2.0 exists!
    run_grid = OccupancyGrid(resolution_m=0.10, width_m=6.0, height_m=6.0, origin=(-1.0, -3.0))
    run_grid.cells[:, :] = shell.cells

    # Obstacle sits 12 cm from the declared wall at (2.0, -1.88)
    obs = [{"obstacle_id": "near_wall", "label": "shoe", "world_x_m": 2.0, "world_y_m": -1.88}]

    without_excl = evaluate_map_against_tape(run_grid, obs, min_obstacles=1)
    assert without_excl["within_limit_count"] == 1  # matches the wall cell if shell not excluded

    with_excl = evaluate_map_against_tape(run_grid, obs, baseline_grid=shell, min_obstacles=1)
    assert with_excl["occupied_cells_evaluated"] if "occupied_cells_evaluated" in with_excl else with_excl["map_summary"]["occupied_cells_evaluated"] == 0
    assert with_excl["within_limit_count"] == 0
    assert with_excl["t1_passed"] is False


def test_end_to_end_cli_saved_npz_pass_and_fail_and_synthetic_flag(tmp_path):
    g = OccupancyGrid(resolution_m=0.10, width_m=8.0, height_m=8.0, origin=(-1.0, -4.0))
    rows = ["obstacle_id,label,world_x_m,world_y_m"]
    for i in range(20):
        wx = 0.5 + (i % 5) * 1.0
        wy = -2.0 + (i // 5) * 1.0
        rows.append(f"o{i + 1},item,{wx:.3f},{wy:.3f}")
        if i < 17:  # 17 / 20 = 85% >= 80% within 20 cm
            g.cells[g.world_to_cell(wx + 0.05, wy - 0.05)] = OCCUPIED

    map_npz = tmp_path / "map.npz"
    tape_csv = tmp_path / "tape.csv"
    out_json = tmp_path / "report.json"
    g.save(map_npz)
    tape_csv.write_text("\n".join(rows) + "\n", encoding="utf-8")

    rc = main(["--map", str(map_npz), "--tape", str(tape_csv), "--out", str(out_json)])
    assert rc == 0
    rep = json.loads(out_json.read_text(encoding="utf-8"))
    assert rep["t1_passed"] is True
    assert rep["within_limit_count"] == 17
    assert rep["within_limit_fraction"] == pytest.approx(0.85)
    assert "map_sha256" in rep["provenance"] and "tape_sha256" in rep["provenance"]

    # Fewer than 20 obstacles must NOT pass T1 even at 100% within 20 cm
    short_csv = tmp_path / "short.csv"
    short_csv.write_text("\n".join(rows[:6]) + "\n", encoding="utf-8")
    assert main(["--map", str(map_npz), "--tape", str(short_csv)]) == 1

    # Synthetic mode never claims t1_passed=True
    syn = run_synthetic_demo()
    assert syn["criteria_met_on_input"] is True
    assert syn["t1_passed"] is False


def test_forward_only_tape_row_is_excluded_but_an_explicit_zero_lateral_counts(tmp_path):
    """HNHL review on #154: an empty lateral_offset_m must not become a fabricated 0.0 that scores map accuracy."""
    csv_path = tmp_path / "tape.csv"
    csv_path.write_text(
        "obstacle_id,label,tape_distance_m,lateral_offset_m\n"
        "fwd_only,box,1.0,\n"
        "centred,chair,2.0,0\n",
        encoding="utf-8",
    )
    obs, excluded = load_tape_obstacles(csv_path, default_pose=Pose2D(0.0, 0.0, 0.0))
    assert [o["obstacle_id"] for o in obs] == ["centred"]
    assert excluded == ["fwd_only"]
    csv_path.write_text("obstacle_id,label,tape_distance_m,lateral_offset_m\nonly,box,1.0,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no eligible"):
        load_tape_obstacles(csv_path, default_pose=Pose2D(0.0, 0.0, 0.0))
