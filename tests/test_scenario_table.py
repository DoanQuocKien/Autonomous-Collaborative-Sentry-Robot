import json
from tools.scenario_table import table, wilson


def test_wilson_and_table_group_by_label_and_flag_few_runs(tmp_path):
    lo, hi = wilson(8, 10)
    assert 0.49 < lo < 0.50 and 0.94 < hi < 0.95
    for i, (a, b) in enumerate([(0.9, 0.9), (0.5, 0.9), (0.85, 0.85)], 1):
        d = tmp_path / ("stranger_%d" % i)
        d.mkdir()
        (d / "summary.json").write_text(json.dumps({"time_fraction_distance_in_band_of_run": a, "time_fraction_centred_of_run": b, "coverage_tracked_fraction": 0.9, "reacquires": 1}))
    d = tmp_path / "dry_1"
    d.mkdir()
    (d / "summary.json").write_text(json.dumps({"dry_run": True}))
    t = table(tmp_path)
    assert "| stranger | 3 | 2/3 |" in t and "TOO FEW" in t and "dry" not in t
