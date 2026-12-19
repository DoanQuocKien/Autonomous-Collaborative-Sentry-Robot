import time

from tools import prompter


def test_names_replaced_and_total_length():
    p = prompter.protocol("door_both", ["VOLUNTEER=HNHL"])
    assert any("HNHL ENTRY 8/8" in x for _, x, _ in p) and not any("VOLUNTEER" in x for _, x, _ in p)
    q = prompter.protocol("lunge10", ["LUNGER=KR"])
    assert q[-1][0] + q[-1][2] == 150 and "TRIAL 10/10" in q[-1][1]      # 10 trials x 15 s


def test_start_file(tmp_path):
    f = tmp_path / "go"
    assert prompter.start_time(f, 5.0) is None
    f.write_text("")
    assert prompter.start_time(f, 5.0) == 5.0
    f.write_text("123.5\n")
    assert prompter.start_time(f, 5.0) == 123.5


def test_render_runs_in_every_state():
    p = prompter.protocol("lunge10")
    for t in (None, 0.0, 7.0, 149.0, 400.0):
        assert prompter.render(p, t, "x").shape == (540, 960, 3)
    assert max(len(s) for s in prompter.wrap("a " * 40)) <= 30 and time


def test_step_colors_differ_for_the_three_door_steps():
    from tools.prompter import step_color
    cols = {step_color(x) for x in ("HNHL ENTRY 1/8: WALK IN to 2 m", "STAND 3 s, look at the Tower", "LEAVE, out of view")}
    assert len(cols) == 3
