"""A tape row with a non-positive forward distance is exit 2 (bad input), not a traceback / exit 1."""
from tools import evaluate_map_tape as m
from sentry.nav.gridmap import OccupancyGrid


def test_bad_tape_row_exits_2(tmp_path, capsys):
    g = OccupancyGrid(0.1, 4.0, 4.0, (-2.0, -2.0))
    mp = tmp_path / "g.npz"
    g.save(mp)
    tp = tmp_path / "t.csv"
    tp.write_text("obstacle_id,label,tape_distance_m,lateral_offset_m\nA,chair,-1.0,0.0\n")
    assert m.main(["--map", str(mp), "--tape", str(tp)]) == 2
    assert "bad tape CSV" in capsys.readouterr().err
