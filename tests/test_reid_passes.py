"""tools.reid_passes writes paired start/end lines per pass (dry run, no beeps)."""
import sys
from tools import reid_passes


def test_dry_run_writes_paired_segments(tmp_path, monkeypatch):
    (tmp_path / "data" / "rec").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["x", "rec", "--person", "KR", "--session", "s1", "--passes", "gallery", "cross:DQK", "--speed", "0.01", "--quiet"])
    reid_passes.main()
    rows = [l.split(",", 2) for l in (tmp_path / "data" / "rec" / "segments.csv").read_text().splitlines()]
    assert [r[1] for r in rows] == ["start", "end", "start", "end"] and rows[0][2] == "KR s1 gallery" and rows[2][2] == "KR s1 cross with DQK"
    assert float(rows[1][0]) > float(rows[0][0])
