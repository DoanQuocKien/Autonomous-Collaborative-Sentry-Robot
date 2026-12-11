import pytest

from sentry.config import DATA_DIR, frames_allowed, load


def test_spec_constants_have_not_drifted():
    t = load()["thresholds"]
    assert (t["obstacle_explore_m"], t["obstacle_pursuit_m"]) == (0.6, 0.5)
    assert t["whitelist_cosine"] == 0.38   # lowered from 0.45 on 2026-12-09 (DQK), docs/Task Status.md
    assert (t["entrance_min_m"], t["entrance_max_m"]) == (1.5, 3.0)
    assert t["standoff_m"] == 1.2
    assert "orbit_radius_m" not in t   # orbiting was replaced by hold-and-re-center
    assert (t["stationary_speed_mps"], t["stationary_time_s"]) == (0.1, 2.0)
    assert t["stationary_exit_speed_mps"] > t["stationary_speed_mps"]   # hysteresis
    assert (t["strike_area_growth"], t["strike_window_s"]) == (0.40, 0.1)
    assert (t["evade_v"], t["evade_w"], t["evade_duration_s"]) == (-1.0, 0.8, 0.4)


def test_ports_match_protocol():
    from common import protocol
    n = load()["net"]
    assert (n["video_port"], n["control_port"], n["clock_port"]) == (
        protocol.PORT_VIDEO, protocol.PORT_CONTROL, protocol.PORT_CLOCK)


def test_search_settings():
    s = load()["search"]
    assert s["detection_radius_m"] > 0 and 0 < s["coverage_target"] <= 1


def test_raw_frames_only_under_ignored_data(tmp_path):
    inside, outside = DATA_DIR / "pursuit", tmp_path / "reports"
    assert frames_allowed(inside, None) is True             # default: saved under data/
    assert frames_allowed(outside, None) is False           # default elsewhere: no faces in a report folder
    assert frames_allowed(inside, False) is False and frames_allowed(outside, False) is False
    with pytest.raises(ValueError):
        frames_allowed(outside, True)                       # explicit --save-frames outside data/ is refused


def test_tracked_d5_folder_is_not_private_but_rdet_and_pursuit_are():
    """HNHL review of #152: .gitignore re-includes data/D5/, so raw frames must not default there."""
    from sentry.config import frames_allowed
    assert frames_allowed("data/D5", None) is False and frames_allowed("data/D5/run1", None) is False
    assert frames_allowed("data/rdet", None) is True and frames_allowed("data/pursuit", None) is True
