from sentry.nav.standoff import standoff_parked


def test_hysteresis():
    p = False
    p = standoff_parked(p, [1.4], 1.2)            # band edge: no longer parks here
    assert not p
    p = standoff_parked(p, [1.25], 1.2)           # inside the inner band: park
    assert p
    p = standoff_parked(p, [1.35], 1.2)           # drift 0.15 m: stay parked
    assert p
    p = standoff_parked(p, [1.45], 1.2)           # beyond 0.18 m: restart
    assert not p
    assert standoff_parked(True, [], 1.2) is True
