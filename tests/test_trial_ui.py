"""tools.trial_ui: the phase clock, the e-stop wording and the status writer (no window, no robot)."""
import json
import time

from tools.pursue_live import write_status
from tools.trial_ui import PROTOCOLS, estop_state, phase_at, read_status


def test_phase_clock():
    p = PROTOCOLS["c7"]
    assert phase_at(p, 0.0)[0] == 0 and abs(phase_at(p, 0.0)[2] - 10) < 1e-9
    assert phase_at(p, 9.99)[0] == 0 and phase_at(p, 10.0)[0] == 1
    assert phase_at(p, 36.0)[0] == 2 and "stand still" in phase_at(p, 36.0)[1]
    assert phase_at(p, 60.0) == (None, "DONE: stop walking", 0.0)


def test_estop_wording():
    assert estop_state(None)[0].startswith("E-STOP: no link")
    assert estop_state("")[0].startswith("GO")
    assert estop_state("R1 released")[0].startswith("ARMED")
    assert "button 0 pressed" in estop_state("button 0 pressed")[0] and "Start" in estop_state("startup")[0]


class _Pursuit:                                                  # the three things write_status reads
    rows = [dict(t=1.5, mode="PURSUE", dist_m=1.1, v=0.0, w=0.0)]

    def summary(self):
        return dict(coverage_tracked_fraction=1.0, time_fraction_distance_in_band_of_run=0.5, time_fraction_centred_of_run=0.9, hold_events=[[3.0, "TARGET_STATIONARY"]])


def test_status_round_trip_and_stale(tmp_path):
    path = tmp_path / "s.json"
    write_status(str(path), _Pursuit(), "RUN")
    d = read_status(str(path))
    assert d["mode"] == "PURSUE" and d["in_band"] == 0.5 and d["holds"] == [[3.0, "TARGET_STATIONARY"]]
    d = json.loads(path.read_text())
    d["wall"] = time.time() - 10                                  # an old file from a previous run is not a live run
    path.write_text(json.dumps(d))
    assert read_status(str(path)) is None
    write_status("", _Pursuit(), "RUN")                           # off: no file, no error
