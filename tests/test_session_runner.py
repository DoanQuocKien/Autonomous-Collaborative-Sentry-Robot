import os
import sys
import time
from types import SimpleNamespace as NS

import pytest

from tools import session_runner as sr


def test_env_and_refusals():
    e = sr.child_env({"PATH": "x"})
    assert e["PATH"].startswith(os.path.dirname(sys.executable)) and e["PYTHONPATH"] == "." and e["JETBOT_PASSWORD"]
    assert sr.child_env({"JETBOT_PASSWORD": "pw"})["JETBOT_PASSWORD"] == "pw"
    assert "no-estop" in sr.refuse("python -m tools.pursue_live --no-estop", 12.4, True)
    assert sr.refuse("python -m tools.pursue_live", None, False).startswith("refused")
    assert "11.4" in sr.refuse("python -m tools.explore_live", 11.2, True)
    assert sr.refuse("python -m tools.pursue_live", 12.4, True) is None
    assert sr.refuse("python -m tools.monitor_door", None, False) is None          # not a motion tool
    assert sr.resolve_pose("<calib/x: register>", "/nonexistent") is None


def fake(rcs):
    """A spawn that returns processes with scripted exit codes (None = still running)."""
    class P:
        def __init__(s, rc):
            s.rc, s.pid = rc, 1
        def poll(s):
            return s.rc
    it = iter(rcs)
    return lambda cmd, log, console: P(next(it))


def test_auto_run_chain_gate_and_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "find_tower", lambda: None)             # no network scan in tests
    t = [0.0]
    r = sr.Runner(tmp_path, spawn=fake([None, None, 0, 3]), now=lambda: t[0])
    step = lambda label, cmd, win="A", proto=None: NS(label=label, cmd=cmd, win=win, proto=proto)
    task = NS(id="9", steps=[step("Tower relay", "python -m tools.esp_mjpeg_relay"), step("lock run", "python -m tools.pursue_live --pose {pose}", "B", "lock45"),
                             step("manual", ""), step("late", "python -m tools.x")])
    r.start_auto("9", 0)
    r.tick([task], "p.json", 12.4, True)                                  # relay launched (no gate for the relay)
    t[0] = 4
    r.tick([task], "p.json", 12.4, True)                                  # relay alive >= 3 s: next step
    assert r.auto["idx"] == 1
    r.tick([task], "p.json", 12.4, True)
    assert "starts in" in r.tick([task], "p.json", 12.4, True) and (("9", 1) not in r.h)      # 10 s gate before a motion step
    t[0] = 20
    r.tick([task], "p.json", 12.4, True)
    assert ("9", 1) in r.h
    t[0] = 21
    r.tick([task], "p.json", 12.4, True)                                  # exit 0: next, the manual step waits for V
    assert r.auto["idx"] == 2 and "manual" in r.tick([task], "p.json", 12.4, True)
    r.confirm("9", 2)
    r.tick([task], "p.json", 12.4, True)
    r.tick([task], "p.json", 12.4, True)                                  # step 4 started, exit code 3: the chain stops with the log named
    assert r.auto is None or r.status("9", 3, task.steps[3])[0] in ("fail", "idle")


def test_refused_motion_without_link(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "find_tower", lambda: None)
    r = sr.Runner(tmp_path, spawn=fake([0]))
    s = NS(label="x", cmd="python -m tools.pursue_live", win="B", proto=None)
    assert r.launch("8", 0, s, s.cmd, None, False).startswith("refused")


@pytest.mark.skipif(os.name != "nt", reason="PowerShell launch is Windows only")
def test_real_hidden_process_and_stop(tmp_path):
    r = sr.Runner(tmp_path)
    s = NS(label="echo", cmd='python -c "print(41+1)"', win="A", proto=None)
    r.launch("t", 0, s, s.cmd, None, False)
    for _ in range(100):
        if r.status("t", 0, s)[0] != "running":
            break
        time.sleep(0.2)
    assert r.status("t", 0, s) == ("ok", "exit 0") and "42" in r.tail("t", 0)
    s2 = NS(label="sleep", cmd='python -c "import time; time.sleep(60)"', win="A", proto=None)
    r.launch("t", 1, s2, s2.cmd, None, False)
    time.sleep(1.5)
    assert r.status("t", 1, s2)[0] == "running" and r.stop("t", 1) == "stopped"
    time.sleep(1)
    assert r.status("t", 1, s2)[0] == "fail"


def test_direct_tower_needs_no_relay(tmp_path):
    r = sr.Runner(tmp_path, spawn=fake([]))
    r.tower_url = lambda: "http://172.31.189.9:81/stream"
    relay = NS(label="Tower stream relay", cmd="python -m tools.esp_mjpeg_relay", win="A", proto=None)
    assert "no relay needed" in r.launch("4", 0, relay, relay.cmd, None, False)
    assert r.status("4", 0, relay)[0] == "ok"
    door = NS(label="door", cmd="python -m tools.monitor_door --url {tower}", win="A", proto=None)
    seen = []
    r._spawn = lambda cmd, log, console: seen.append(cmd) or fake([None])(cmd, log, console)
    r.launch("4", 2, door, door.cmd, None, False)
    assert seen == ["python -m tools.monitor_door --url http://172.31.189.9:81/stream"]


def test_fresh_out_dir(tmp_path):
    cmd = "python -m tools.monitor_door --url x --out-dir data/d_1 --seconds 5"
    assert sr.fresh_out_dir(cmd, tmp_path) == cmd
    (tmp_path / "data" / "d_1").mkdir(parents=True)
    assert "--out-dir data/d_1_2 " in sr.fresh_out_dir(cmd, tmp_path)
    (tmp_path / "data" / "d_1_2").mkdir()
    assert "--out-dir data/d_1_3 " in sr.fresh_out_dir(cmd, tmp_path)
    assert sr.fresh_out_dir("python -m tools.pursue_live --out-dir data/d_1", tmp_path) == "python -m tools.pursue_live --out-dir data/d_1"


def test_retry_is_reported_and_view_is_not_a_relay(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "find_tower", lambda: None)
    r = sr.Runner(tmp_path, spawn=fake([1, 0]))
    st = NS(label="door", cmd="python -m tools.monitor_door --url {tower}", win="A", proto=None)
    r.launch("4", 2, st, st.cmd, None, False)
    assert [x[:3] for x in r.pop_finished()] == [("4", 2, 1)]
    r.launch("4", 2, st, st.cmd, None, False)                       # retry: its end must be reported again
    assert [x[:3] for x in r.pop_finished()] == [("4", 2, 0)]
    r2 = sr.Runner(tmp_path, spawn=fake([None, None]))
    r2.h[sr.VIEW] = sr.Handle(fake([None])("x", "l", False), "l", True, 0)    # the second window is persistent too
    relay = NS(label="Tower stream relay", cmd="python -m tools.esp_mjpeg_relay", win="A", proto=None)
    assert r2.launch("c", 0, relay, relay.cmd, None, False).startswith("started")


def test_door_monitor_ready_only_when_recording(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "find_tower", lambda: None)
    r = sr.Runner(tmp_path, spawn=fake([None]))
    st = NS(label="door", cmd="python -m tools.monitor_door --out-dir data/d_1", win="A", proto="p")
    r.launch("4", 2, st, st.cmd, None, False)
    assert not r.ready("4", 2)                                     # models still loading: prompts must wait
    (tmp_path / "data" / "d_1").mkdir(parents=True)
    (tmp_path / "data" / "d_1" / "session.json").write_text("{}")
    assert r.ready("4", 2)
