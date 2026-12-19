from sentry.app.door_empty import DoorEmptyExit


def run(d, seq, hz=10.0):
    fired = []
    for i, n in enumerate(seq):
        if d.update(i / hz, n):
            fired.append(i / hz)
    return fired


def test_not_armed_never_fires():
    assert run(DoorEmptyExit(2.5), [0] * 100) == []


def test_fires_once_after_empty_s_from_last_person():
    d = DoorEmptyExit(2.5)
    d.arm(0.0)
    f = run(d, [1] * 10 + [0] * 60)                  # last person at 0.9 s
    assert len(f) == 1 and abs(f[0] - 3.4) < 1e-9


def test_gap_shorter_than_empty_s_is_ignored():
    d = DoorEmptyExit(2.5)
    d.arm(0.0)
    assert run(d, ([1] * 5 + [0] * 20) * 4 + [1]) == []   # 2.0 s gaps (12-19: never >= 2.0 s while the person is there)


def test_armed_with_nobody_after_still_fires():
    d = DoorEmptyExit(2.5)
    d.arm(1.0)
    assert len(run(d, [0] * 60)) == 1
