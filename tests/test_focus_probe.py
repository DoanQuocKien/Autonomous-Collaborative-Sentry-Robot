from tools import focus_probe


def test_summarise_and_empty():
    r = focus_probe.summarise([100, 120, 110, 90], [10.0, 30.0, 26.0, 20.0], 8, 4.0, 25.0)
    assert r["faces"] == 4 and r["width_median"] == 105 and r["share_ge_gate"] == 0.5 and r["fps"] == 2.0
    assert focus_probe.summarise([], [], 3, 4.0, 25.0) == dict(frames=3, fps=0.8, faces=0)
    assert focus_probe.RESTORE["framesize"] == 8 and focus_probe.RESTORE["quality"] == 25
