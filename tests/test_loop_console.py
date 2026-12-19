import json
import shutil

from tools import loop_console as lc


def facts(**kw):
    f = dict(stage1="none", skip1=False, watch=False, chase="off", authorized=False, intruder=False, left=False)
    f.update(kw)
    return f


def test_decision_lines():
    assert lc.decision_line(dict(decision="authorized", authorized_id="P02", decision_entry_scores={"P02": .71, "P01": .2})) == ("ok", "AUTHORIZED: HNHL (best match 0.71)")
    assert lc.decision_line(dict(decision="queued", decision_entry_scores={"P01": .25}))[0] == "alert"
    assert lc.decision_line(dict(decision="unresolved"))[0] == "dim"
    assert lc.decision_line(dict(decision="interrupted")) is None


def test_instruction_follows_the_flow():
    order = [facts(), facts(stage1="running"), facts(stage1="ok"), facts(stage1="ok", watch=True, chase="loading"),
             facts(stage1="ok", watch=True, chase="ready"), facts(stage1="ok", watch=True, chase="ready", authorized=True),
             facts(stage1="ok", watch=True, chase="ready", authorized=True, intruder=True),
             facts(stage1="ok", watch=True, chase="running", intruder=True), facts(stage1="ok", watch=True, chase="running", intruder=True, left=True),
             facts(chase="ended"), facts(chase="failed")]
    colours = [lc.instruction(f)[0] for f in order]
    assert colours == ["info", "info", "go", "info", "go", "go", "alert", "alert", "alert", "done", "bad"]
    assert "HOLD R1" in lc.instruction(order[6])[1]
    assert lc.instruction(facts(stage1="failed"))[0] == "bad"
    assert "Press [2]" in lc.instruction(facts(skip1=True))[1]


def test_chase_log_states():
    assert lc.classify_chase_line("x\nARM the e-stop (hold Start 1.5 s)") == ("ready", "")
    assert lc.classify_chase_line("R1 held: pursuing for up to 90 s") == ("running", "")
    assert lc.classify_chase_line("R1 held: pursuing\nENDED: stop file (Tower saw the target leave, or operator STOP) | {}") == ("ended", "stop file (Tower saw the target leave, or operator STOP)")
    assert lc.classify_chase_line("warming up") == (None, "")


def test_fresh_rows_reads_only_complete_new_lines(tmp_path):
    p = tmp_path / "a.jsonl"
    assert lc.fresh_rows(p, 0) == ([], 0)
    p.write_text('{"a":1}\n{"a":2}\n{"a":3', encoding="utf-8")
    rows, off = lc.fresh_rows(p, 0)
    assert [r["a"] for r in rows] == [1, 2]
    p.write_text('{"a":1}\n{"a":2}\n{"a":3}\n', encoding="utf-8")
    rows, off = lc.fresh_rows(p, off)
    assert [r["a"] for r in rows] == [3]


def test_poll_sets_facts_from_files_and_records_notes():
    loop = lc.Loop(True, "auto", "dry", "KR", 60)
    try:
        door = loop.dir / "door"
        door.mkdir()
        (door / "entries.jsonl").write_text(json.dumps(dict(decision="authorized", authorized_id="P01", decision_entry_scores={"P01": .7})) + "\n", encoding="utf-8")
        out, beeps = loop.poll()
        assert loop.f["authorized"] and not loop.f["intruder"] and out[0][:2] == ("door", "ok") and beeps == []
        with (door / "entries.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(decision="queued")) + "\n")
        with (door / "exit_events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(event="intruder_left", empty_s=2.5)) + "\n")
        out, beeps = loop.poll()
        assert loop.f["intruder"] and loop.f["left"] and beeps == ["alert", "left"]
        loop.add_note("sentry slow", "problem")
        s = loop.finish()
        assert s["notes"] == 1 and any("never ran" in t for t in s["todo_at_home"])
        assert (loop.dir / "events.jsonl").exists() and (loop.dir / "loop_summary.json").exists()
    finally:
        shutil.rmtree(loop.dir, ignore_errors=True)


def test_todo_for_a_clean_run_is_only_the_verification_item():
    t = lc.todo_list(facts(stage1="ok", watch=True, chase="ended", authorized=True, intruder=True))
    assert len(t) == 1 and "chase end reason" in t[0]


def test_r1_state():
    assert lc.r1_state("GO\n1") == "ready"
    assert lc.r1_state("LATCH\n0") == "wait"
    assert lc.r1_state("GO\n55") == "noestop"           # stale heartbeat: estop.py is not running
    assert lc.r1_state("") == "noestop"


def test_door_limit_clamp():
    from tools.pursue_live import door_limit_clamp as c
    assert c(0.5, 0.3, 0.8) == 0.3 and c(0.8, 0.3, 0.8) == 0.0 and c(1.2, -0.2, 0.8) == -0.2 and c(5.0, 0.3, None) == 0.3


def test_tower_readout():
    assert lc.tower_readout("x\nTOWER r=0.32 b=-4.2 window 0.15-0.40 +-15 IN\n")[0] == "#1f9d3a"
    assert lc.tower_readout("TOWER r=0.60 b=1.0 window 0.15-0.40 +-15 OUT\n")[0] == "#d9822b"
    assert "NOT SEEN" in lc.tower_readout("PLACE THE TOWER 0.15-0.40 m in front (now: None)\n")[1]
    assert lc.tower_readout("battery 12 V\n") is None


def test_view_readout():
    assert "door seen: NO" in lc.view_readout("TOWERVIEW inliers=9 need=60 door_in_view=NO\n")
    assert lc.view_readout("x\n") == ""


def test_chase_waits_for_go_then_goes_ready():
    assert lc.classify_chase_line("loaded\nWAITING FOR GO (models loaded)") == ("ready", "")


def test_go_flag_written_on_intruder():
    loop = lc.Loop(True, "auto", "dry", "KR", 60)
    try:
        (loop.dir / "door").mkdir()
        (loop.dir / "door/entries.jsonl").write_text(json.dumps(dict(decision="queued")) + "\n", encoding="utf-8")
        assert not loop.go_file.exists()
        loop.poll()
        assert loop.go_file.exists() and loop.f["intruder"]
    finally:
        shutil.rmtree(loop.dir, ignore_errors=True)
