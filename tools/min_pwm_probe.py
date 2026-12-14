"""Per-wheel min_pwm from the VIDEO (no eyes): ramp ONE wheel's final value, the robot pivots about the other wheel, the picture moves.

  python -m tools.min_pwm_probe --label mp_1210 --ip auto --wheels-on-ground-ack        # robot on the table, 0.3 m clear, e-stop armed, R1 held

Conditions (same exception as tools.link_cut_test, decided by DQK): wheels on a surface, pivot in place, e-stop armed, R1 held for each ramp.
Method: robot_udp applies  left = v - k*w, right = v + k*w  (k from calib/motion.json), times --max-speed (0.3), then the dead zone min_pwm.
To measure below the old 0.12 the robot's min_pwm is set to 0 for the test (backup kept, restored in finally) and the service restarted.
One ramp = one wheel, one direction: the wheel's FINAL value steps from --start to --stop by --step, each step held --hold-s; the wheel counts as moving at the first
step where the median picture motion exceeds max(noise*FACTOR, noise+ABS) for CONFIRM steps in a row. Result is a surface-dependent upper bound at the step size;
a different floor (the classroom's glossy floor) changes it: repeat there before writing it to motion.json. Output: data/min_pwm/<label>/ramps.csv + summary.json.
"""
import argparse
import csv
import json
import os
import time
from pathlib import Path

FACTOR, ABS_, CONFIRM = 2.0, 1.5, 2
ESTOP_LATCH = "/home/jetbot/sentry/ESTOP"
CALIB = "/home/jetbot/sentry/calib/motion.json"


def wheel_command(wheel, final, max_speed, k=1.0):
    """(v, w) that puts `final` (signed, in wheel units after the speed cap) on ONE wheel and 0 on the other, for left = v - k*w, right = v + k*w."""
    x = final / max_speed
    if wheel == "right":
        return x / 2.0, x / (2.0 * k)
    if wheel == "left":
        return x / 2.0, -x / (2.0 * k)
    raise ValueError("wheel must be left or right")


def first_moving_step(medians, noise):
    """Index of the first step starting CONFIRM consecutive steps above the motion threshold, or None."""
    thr = max(noise * FACTOR, noise + ABS_)
    for i in range(len(medians) - CONFIRM + 1):
        if all(m > thr for m in medians[i:i + CONFIRM]):
            return i
    return None


def put_calib(ssh, d):
    """Write the robot's calib/motion.json over SFTP (no shell quoting)."""
    sftp = ssh.open_sftp()
    with sftp.open(CALIB, "w") as f:
        f.write(json.dumps(d, indent=2))
    sftp.close()


def _demo():
    assert wheel_command("right", 0.15, 0.3) == (0.25, 0.25) and wheel_command("left", 0.15, 0.3) == (0.25, -0.25)
    v, w = wheel_command("right", -0.15, 0.3)
    assert abs((v - w) * 0.3) < 1e-9 and abs((v + w) * 0.3 + 0.15) < 1e-9
    assert first_moving_step([1, 1, 2, 9, 9, 9], 1.0) == 3 and first_moving_step([1, 9, 1, 9], 1.0) is None
    print("min_pwm_probe self-check ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--user", default="jetbot")
    ap.add_argument("--password", default=os.environ.get("JETBOT_PASSWORD"))
    ap.add_argument("--start", type=float, default=0.06)
    ap.add_argument("--stop", type=float, default=0.30)
    ap.add_argument("--step", type=float, default=0.02)
    ap.add_argument("--hold-s", type=float, default=1.5)
    ap.add_argument("--rest-s", type=float, default=4.0)
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--max-speed", type=float, default=0.3)
    ap.add_argument("--wait", type=float, default=180.0)
    ap.add_argument("--min-battery", type=float, default=11.4)
    ap.add_argument("--wheels-on-ground-ack", action="store_true")
    ap.add_argument("--out", default="data/min_pwm")
    a = ap.parse_args()
    if not a.wheels_on_ground_ack:
        raise SystemExit("ABORT: pass --wheels-on-ground-ack (pivot in place, robot on a table or floor with 0.3 m clear, e-stop armed, R1 held)")
    import cv2
    import numpy as np
    from sentry.config import load
    from sentry.net.discover import resolve
    from sentry.net.udp_tx import UDPSender
    from sentry.net.zmq_rx import ZMQReceiver
    from tools import jetbot_ssh
    from tools.calibrate_motion import _sh
    from tools.jetbot_status import ina219_bus_volts
    from tools.link_cut_test import motion_series
    import winsound

    a.ip = resolve(a.ip)
    pw = jetbot_ssh.password(a.password)
    ssh = jetbot_ssh.connect(a.ip, a.user, pw)
    volts = ina219_bus_volts(jetbot_ssh.sudo(ssh, "i2cget -y 1 0x41 0x02 w", pw))
    print("battery %.2f V" % volts, flush=True)
    if volts < a.min_battery:
        raise SystemExit("ABORT: battery %.2f V < %.1f V" % (volts, a.min_battery))
    out = Path(a.out) / a.label
    out.mkdir(parents=True, exist_ok=True)
    old = json.loads(_sh(ssh, "cat %s" % CALIB))
    k = float(old.get("k", 1.0))
    (out / "motion_before.json").write_text(json.dumps(old, indent=1))
    tmp = dict(old, min_pwm=0.0)
    put_calib(ssh, tmp)
    jetbot_ssh.sudo(ssh, "systemctl restart sentry-control", pw)
    time.sleep(6)
    port = load()["net"]["control_port"]
    rx = ZMQReceiver(ip=a.ip)
    rows = []
    steps = []
    x = a.start
    while x <= a.stop + 1e-9:
        steps.append(round(x, 4))
        x += a.step
    try:
        rx.start()

        def r1_held():
            return _sh(ssh, "test -e %s && echo no || echo yes" % ESTOP_LATCH).strip() == "yes"

        def grab(dur):
            frames, end = [], time.time() + dur
            while time.time() < end:
                f = rx.read(timeout=0.2)
                if f is not None:
                    frames.append((time.time(), cv2.cvtColor(cv2.resize(f.frame_bgr, (80, 60)), cv2.COLOR_BGR2GRAY)))
            return frames

        def median_motion(frames):
            s = sorted(m for _, m in motion_series(frames))
            return s[len(s) // 2] if s else 0.0

        rest = grab(a.rest_s)
        noise = median_motion(rest)
        print("picture noise at rest: %.2f (%d frames)" % (noise, len(rest)), flush=True)
        if len(rest) < 20:
            raise SystemExit("ABORT: only %d rest frames; fix the link first" % len(rest))
        for wheel in ("left", "right"):
            for sign in (1, -1):
                for rep in range(1, a.repeats + 1):
                    tag = "%s %s #%d" % (wheel, "fwd" if sign > 0 else "rev", rep)
                    print("\nRAMP %s: ARM the e-stop and HOLD R1 (the %s wheel only, final value %.2f to %.2f)" % (tag, wheel, a.start, a.stop), flush=True)
                    winsound.Beep(1000, 400)
                    t_end, since = time.time() + a.wait, None
                    while True:
                        held, now = r1_held(), time.time()
                        since = (since or now) if held else None
                        if since and now - since >= 0.5:
                            break
                        if now > t_end:
                            raise SystemExit("ABORT: R1 not held in time")
                        time.sleep(0.2)
                    s = UDPSender(a.ip, port, 30)
                    meds, aborted = [], False
                    for fin in steps:
                        v, w = wheel_command(wheel, sign * fin, a.max_speed, k)
                        end = time.time() + a.hold_s
                        frames = []
                        while time.time() < end:
                            s.send(v, w)
                            f = rx.read(timeout=0.03)
                            if f is not None:
                                frames.append((time.time(), cv2.cvtColor(cv2.resize(f.frame_bgr, (80, 60)), cv2.COLOR_BGR2GRAY)))
                        m = median_motion(frames)
                        meds.append(m)
                        rows.append({"wheel": wheel, "dir": sign, "rep": rep, "final": fin, "median_motion": round(m, 3), "noise": round(noise, 3), "frames": len(frames)})
                        print("  %.2f -> motion %.2f (noise %.2f)" % (fin, m, noise), flush=True)
                        if not r1_held():
                            aborted = True
                            break
                        i = first_moving_step(meds, noise)
                        if i is not None:
                            break
                    s.send(0.0, 0.0)
                    i = first_moving_step(meds, noise)
                    rows.append({"wheel": wheel, "dir": sign, "rep": rep, "final": steps[i] if i is not None else None, "median_motion": "FIRST_MOVING", "noise": round(noise, 3), "frames": 0})
                    print("  %s: first moving step %s%s" % (tag, steps[i] if i is not None else "none up to %.2f" % a.stop, " (R1 released: partial)" if aborted else ""), flush=True)
                    time.sleep(2.0)
    finally:
        try:
            put_calib(ssh, old)
            jetbot_ssh.sudo(ssh, "systemctl restart sentry-control", pw)
            print("restored the robot's motion.json (min_pwm %s) and restarted sentry-control" % old.get("min_pwm"), flush=True)
        finally:
            rx.close()
    with open(out / "ramps.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["wheel", "dir", "rep", "final", "median_motion", "noise", "frames"])
        wr.writeheader()
        wr.writerows(rows)
    res = {}
    for r in rows:
        if r["median_motion"] == "FIRST_MOVING":
            res.setdefault("%s_%s" % (r["wheel"], "fwd" if r["dir"] > 0 else "rev"), []).append(r["final"])
    summary = {"first_moving_final_value": res, "step": a.step, "start": a.start, "stop": a.stop, "noise": noise, "battery_v": volts,
               "note": "pivot in place on the test surface; upper bound at the step size; the min_pwm to use is the highest of the four wheel/direction medians plus one step, re-checked on the real floor"}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    import sys
    if "--self-check" in sys.argv:
        _demo()
    else:
        main()
