"""Compare the 12-02 dead band (stop on entering +/-0.2 m) with the hysteresis stop (stop +/-0.08, restart 0.18) in the 1-D pursuit sim of
week-09/sim1d_pursuit.py (same protocol, wheel model, noise 0.12 m, latency 0.15 s). Hypothesis tool, not evidence. PYTHONPATH=. python ..."""
import dataclasses, numpy as np
from sentry.nav.controllers import PursuitController, PursuitConfig
from sentry.nav.wheel_model import WheelModel
from sentry.nav.standoff import standoff_parked
wm = WheelModel()

def run(u, vmax, kp, hyst, scale=0.9, noise=0.12, lat=0.15, seed=0, fps=15.0, stop=0.08, restart=0.18):
    rng = np.random.RandomState(seed)
    ctl = PursuitController(dataclasses.replace(PursuitConfig(), v_max=vmax, kp_distance=kp)); dt = 1 / fps
    xr, xp, hist, pend, v_cmd, ib, t, parked = 0.0, 1.2, [], [], 0.0, 0.0, 0.0, False
    while t < 60.0:
        xp += (0.0 if (t < 10 or 35 <= t < 42) else u) * dt
        hist = (hist + [max(0.05, xp - xr + rng.randn() * noise)])[-5:]
        v, w, _, _ = ctl.compute(t + dt, hist[-1], 0.0)
        if hyst:
            parked = standoff_parked(parked, hist, 1.2, stop, restart)
            if parked: v = 0.0
        elif v != 0.0 and abs(np.median(hist) - 1.2) <= 0.2: v = 0.0
        pend.append((t + lat, v))
        while pend and pend[0][0] <= t: v_cmd = pend.pop(0)[1]
        xr += (wm.body_speeds(v_cmd, 0.0)[0] * scale if v_cmd else 0.0) * dt; t += dt
        ib += abs((xp - xr) - 1.2) <= 0.2
    return ib / (60.0 / dt)

if __name__ == "__main__":
    print("in-band fraction of 60 s, mean of 20 seeds: old dead band | hysteresis 0.08/0.18")
    for kp, vm in ((0.8, 0.55), (3.0, 0.80)):
        for u in (0.10, 0.15, 0.20):
            o = np.mean([run(u, vm, kp, False, seed=s) for s in range(20)]); h = np.mean([run(u, vm, kp, True, seed=s) for s in range(20)])
            print("kp %.1f vmax %.2f walk %.2f m/s: %.2f | %.2f" % (kp, vm, u, o, h))
