import csv, glob, numpy as np, cv2
from sentry.nav.stuck import MotionGauge, StuckDetector
run = "data/dr_path/c5_1202_s2"
fs = sorted(glob.glob(run + "/frames/*.jpg")); T = [float(f.split("_")[-1][:-4]) for f in fs]
cm = [(float(r["t"]), float(r["v"])) for r in csv.DictReader(open(run + "/commands.csv"))]
g, sd = MotionGauge(), StuckDetector(); sd.noise = 1.85
t0 = T[0]; out = []
for f, t in zip(fs, T):
    sc = g.push(t, cv2.imread(f)); v = [x[1] for x in cm if x[0] <= t][-1] if cm and cm[0][0] <= t else 0.0
    out.append((t - t0, sc, sd.update(t, sc, v)))
print("frames", len(fs), "span %.1f s" % (T[-1] - t0))
print("t:score  ", " ".join("%.1f:%s%s" % (a, "-" if b is None else "%.1f" % b, "*" if c else "") for a, b, c in out[::3]))
print("stuck flagged at:", [round(a, 1) for a, b, c in out if c])
