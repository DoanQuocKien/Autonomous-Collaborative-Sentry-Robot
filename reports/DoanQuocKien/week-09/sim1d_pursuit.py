"""1-D pursuit sim of the C7 protocol: robot speed from the wheel model x scale, range noise, latency, the pursue_live dead band. Hypothesis tool, not evidence."""
import numpy as np, dataclasses, sys
from sentry.nav.controllers import PursuitController, PursuitConfig
from sentry.nav.wheel_model import WheelModel
wm = WheelModel()
def run(u, vmax, kp=0.8, scale=0.9, noise=0.12, lat=0.15, seed=0, fps=15.0, vmin_fwd=0.45):
    rng = np.random.RandomState(seed)
    cfg = dataclasses.replace(PursuitConfig(), v_max=vmax, v_min_forward=vmin_fwd, kp_distance=kp)
    ctl = PursuitController(cfg); dt = 1.0 / fps
    xr, xp = 0.0, 1.2; hist = []; pend = []; v_cmd = 0.0; inband = 0.0; n = 0
    t = 0.0
    while t < 60.0:
        vp = 0.0 if (t < 10 or 35 <= t < 42) else u            # protocol: still, walk away, stop >2 s, walk again
        xp += vp * dt
        d_meas = max(0.05, xp - xr + rng.randn() * noise); hist = (hist + [d_meas])[-5:]
        v, w, _, _ = ctl.compute(t + dt, d_meas, 0.0)
        if v != 0.0 and abs(np.median(hist) - 1.2) <= 0.2: v = 0.0
        pend.append((t + lat, v))
        while pend and pend[0][0] <= t: v_cmd = pend.pop(0)[1]
        sp = wm.body_speeds(v_cmd, 0.0)[0] * scale if v_cmd != 0 else 0.0
        xr += sp * dt; t += dt
        inband += abs((xp - xr) - 1.2) <= 0.2
    return inband / (60.0 / dt)
print("in-band fraction of 60 s (mean of 20 seeds, noise 0.12 m, latency 0.15 s, scale 0.9)")
cfgs=[("now kp0.8 vmax0.55",0.8,0.55),("kp1.5 vmax0.55",1.5,0.55),("kp2.0 vmax0.70",2.0,0.70),("kp3.0 vmax0.70",3.0,0.70),("kp3.0 vmax0.80",3.0,0.80)]
print("%-6s"%"u" + "".join("%-22s"%c[0] for c in cfgs))
for u in (0.10,0.15,0.20,0.25,0.35):
    print("%-6.2f"%u + "".join("%-22.2f"%np.mean([run(u,c[2],kp=c[1],seed=s) for s in range(20)]) for c in cfgs))
print("speed at vmax: 0.55->%.2f 0.70->%.2f 0.80->%.2f m/s (x0.9 scale)" % tuple(wm.body_speeds(v,0.0)[0]*0.9 for v in (0.55,0.7,0.8)))
