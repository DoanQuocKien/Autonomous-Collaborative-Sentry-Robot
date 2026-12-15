"""tools.session_ui: task state machine, log append / resume, protocol timing, block clock (no window, no robot, no network)."""
import json

from tools import session_ui as su
from tools.trial_ui import phase_at


def test_state_machine_and_resume(tmp_path):
    clock = [1000.0]
    path = tmp_path / "d" / "log.jsonl"
    s = su.Session(path, now=lambda: clock[0])
    assert s.state["2"]["state"] == "todo"
    clock[0] += 60
    s.start("2", battery=12.1, step=0)
    s.note("2", "run 1 p95 90 ms")
    clock[0] += 120
    s.finish("2", "pass", "all runs", battery=11.9)
    s.start("3", battery=11.9)                                         # running, never finished: the crash case
    with path.open("a") as f:
        f.write('{"event": "start", "task"')                           # half-written last line must not break the resume
    r = su.Session(path, now=lambda: clock[0] + 600)
    assert r.state["2"]["state"] == "pass" and r.state["2"]["note"] == "all runs" and r.state["2"]["bat"] == 12.1
    assert r.state["3"]["state"] == "running" and r.state["1"]["state"] == "todo"
    assert r.t_start == 1000.0 and abs(r.elapsed_min() - 13.0) < 1e-9     # the clock continues from the first session_start
    rec = [json.loads(x) for x in path.read_text().splitlines()[:-1]]
    res = [x for x in rec if x["event"] == "result"][0]
    assert (res["task"], res["outcome"], res["battery_start_v"], res["battery_end_v"], res["start_t"]) == ("2", "pass", 12.1, 11.9, 1060.0)
    r.start("3")                                                       # already running: no second start line
    assert len(path.read_text().splitlines()) == 6
    r.finish("3", "fail", "after the crash")                          # the next record must not be glued to the half line
    assert su.Session(path).state["3"]["state"] == "fail"


def test_protocol_timing():
    p = su.PROTO["door_dqk"]
    assert su.entries(1, "X")[-1][0] + su.entries(1, "X")[-1][2] == 12
    assert p[-1][0] + p[-1][2] == 8 * 12 + 30                           # 8 entries and one jacket change
    jacket = [i for i, (_, x, _) in enumerate(p) if "CHANGE JACKET" in x]
    assert len(jacket) == 1 and "ENTRY 4/8" in p[jacket[0] - 1][1] and "ENTRY 5/8" in p[jacket[0] + 1][1]
    assert phase_at(p, 0.0)[0] == 0 and "WALK IN" in phase_at(p, 4.9)[1] and "STAND" in phase_at(p, 5.0)[1]
    lunge = su.PROTO["lunge6"]
    assert lunge[-1][0] + lunge[-1][2] == 90 and "LUNGE NOW" in phase_at(lunge, 6.5)[1] and "TRIAL 6/6" in phase_at(lunge, 89)[1]
    for name in ("lock45", "cross45"):
        assert su.PROTO[name][-1][0] + su.PROTO[name][-1][2] == 45
    assert phase_at(su.PROTO["door_both"], 8 * 12 + 1)[1].startswith("DQK ENTRY 1/8")


def test_block_clock_and_budget():
    assert su.block_status(0)[0] == "SETUP" and su.block_status(8)[4] == "ok" and su.block_status(12)[4] == "warn"
    assert su.block_status(46)[0] == "DOOR" and su.block_status(100)[0] == "ROBOT" and su.block_status(150)[0] == "SLACK" and su.block_status(212)[0] == "WRAP"
    assert su.block_status(239)[0] == "BUFFER" and su.block_status(241)[4] == "over"
    assert all(a[2] == b[1] for a, b in zip(su.BLOCKS, su.BLOCKS[1:])) and su.BLOCKS[-1][2] == su.BUDGET_MIN
    length = {n: e - b for n, b, e in su.BLOCKS}
    for blk in length:                                                  # the planned minutes of every must / should task fit their block (dorm tasks are the slack)
        assert sum(t.minutes for t in su.TASKS if t.block == blk and t.prio != "dorm") <= length[blk], blk
    assert all(t.prio == "must" for t in su.TASKS if t.block in ("DOOR", "ROBOT", "DEMO", "SETUP", "WRAP"))        # door + volunteer + demo footage are never dropped
    assert all(t.prio == "dorm" for t in su.TASKS if t.block == "SLACK") and {t.id for t in su.TASKS if t.prio == "should"} == {"2", "3"}


def test_drop_order_and_gating(tmp_path):
    s = su.Session(tmp_path / "l.jsonl")
    s.finish("1", "pass")
    assert su.drop_candidate(s.state, 30) is None                       # on time: nothing to drop
    assert su.drop_candidate(s.state, 50).id == "d"                     # task 2 and 3 are late: the first dorm task goes first
    for t in su.TASKS:
        if t.prio == "dorm":
            s.finish(t.id, "skipped")
    assert su.drop_candidate(s.state, 50).id == "2"                     # then the 'should' tasks, never a must
    for t in su.TASKS:
        if t.prio == "should":
            s.finish(t.id, "skipped")
    assert su.drop_candidate(s.state, 50) is None
    ui = su.UI(s, pose="p.json")
    ui.key("8")                                                         # lock runs need the body gallery (task 7)
    ui.key("g")
    assert s.state["8"]["state"] == "todo" and "FIRST" in ui.msg
    ui.key("7")
    ui.key("x")
    ui.key("8")
    ui.key("g")
    assert s.state["8"]["state"] == "running"


def test_battery_and_pose():
    assert su.battery_label(12.0)[0].endswith("OK") and "STOP" in su.battery_label(10.4)[0] and "below the live-tool" in su.battery_label(11.2)[0]
    assert su.battery_label(None)[0] == "battery ?"
    assert su.command_text(su.Step("x", "run --camera-pose {pose}"), "calib/p.json") == "run --camera-pose calib/p.json"


def test_ui_keys_and_render(tmp_path):
    ui = su.UI(su.Session(tmp_path / "l.jsonl"), pose="calib/p.json")
    for k in ("3", "g", "p", "enter"):                                  # select C12, start, pass without a note
        assert ui.key(k)
    assert ui.s.state["3"]["state"] == "pass"
    for k in ("5", "right", "n", "h", "i", "enter", "f", "esc"):          # note "hi", then F cancelled with Esc
        assert ui.key(k)
    assert ui.s.state["5"]["note"] == "hi" and ui.s.state["5"]["state"] == "todo"
    assert ui.key("j") and ui.task.id == "j"
    assert not ui.key("q")
    assert ui.render().shape == (su.H, su.W, 3)


def test_pause_survives_reload(tmp_path):
    t = [1000.0]
    s = su.Session(tmp_path / "l.jsonl", now=lambda: t[0])
    t[0] += 600
    s.toggle_pause()
    t[0] += 900
    s.toggle_pause()
    t[0] += 60
    for _ in range(5):                                   # the window re-reads the log every 2 s
        s.reload()
    assert abs(s.elapsed_min() - 11.0) < 1e-6


def test_g_launches_the_step(tmp_path):
    """G used to start only the on-screen prompts; the operator walked the entries and nothing recorded (2026-12-15)."""
    ui = su.UI(su.Session(tmp_path / "log.jsonl"), pose="calib/x.json")
    seen = []
    ui.run.launch = lambda *a: seen.append(a[:2]) or "started"
    for k in ("1", "2", "3"):        # any task whose selected step has a command
        ui.select(su.KEYS.index(k)); ui.step = 0
    ui.s.state["1"]["state"] = "pass"
    ui.select(su.KEYS.index("4")); ui.step = 2
    ui.s.state["2"]["state"] = "pass"; ui.s.state["3"]["state"] = "pass"
    ui.key("g")
    assert seen and seen[0] == ("4", 2) and ui.t0 is not None
