"""Standoff stop with hysteresis (gap analysis 2026-12-06): the old rule stopped the robot the moment the median range entered
1.2 +/- 0.2 m, so it parked at the band edge (1.0 or 1.4 m) and any drift left the band. Now it stops inside +/-STOP_M of the target
and only restarts once the error exceeds RESTART_M. Knobs, not constants of nature: tune with the real walking trials."""
import numpy as np

STOP_M = 0.08       # stop when |median range - target| <= this
RESTART_M = 0.18    # keep still until |error| exceeds this (below the +/-0.2 m scoring band)


def standoff_parked(parked, range_hist, target_m, stop_m=STOP_M, restart_m=RESTART_M):
    """Return the new parked state from the recent ranges (m). Empty history leaves the state unchanged."""
    if not len(range_hist):
        return parked
    err = abs(float(np.median(range_hist)) - target_m)
    if parked:
        return err <= restart_m
    return err <= stop_m
