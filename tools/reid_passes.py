"""Cue one person through the D3b passes (docs/ReID Collection Protocol.md) and write segments.csv for tools.record automatically (start/end lines with time.time(), the format of D6).
Start `python -m tools.record <name>` first, then per person:  python -m tools.reid_passes <name> --person DQK --session s1 --passes gallery query
Beeps: low tone = pass starts (get ready 3 s before), 1 beep = next quarter turn / next trip, 3 beeps = pass ends. The robot stays still; no motors, no e-stop."""
import argparse
import time
from pathlib import Path

PASSES = {"gallery": (20, 5, "stand at 2.4 m facing the robot, quarter turn every beep: front, left, back, right"),
          "query": (60, 15, "walk toward the robot 3.0 -> 1.2 m then away; one trip per beep (4 trips), bag in hand once"),
          "cross": (60, 15, "both walk toward the robot from 3.0 to 1.2 m and back, passing each other (one behind the other), crossing sideways across the view; a new crossing every beep")}   # door walk-ins (C3b) need no cues: tools.record d3b_1205 records the ESP32 and the robot together


def beep(n, hz=1000, quiet=False):
    if quiet:
        return
    import winsound
    for _ in range(n):
        winsound.Beep(hz, 250)
        time.sleep(0.1)


def run_pass(f, label, kind, speed=1.0, quiet=False, lead_s=3.0):
    total, step, text = PASSES[kind]
    print("\n%s: %s (%d s)" % (label, text, total), flush=True)
    beep(1, 600, quiet)
    time.sleep(lead_s * speed)
    f.write("%.3f,start,%s\n" % (time.time(), label)); f.flush()
    t0 = time.time()
    for k in range(1, int(total // step)):
        time.sleep(max(0.0, t0 + k * step * speed - time.time()))
        beep(1, 1000, quiet)
    time.sleep(max(0.0, t0 + total * speed - time.time()))
    f.write("%.3f,end,%s\n" % (time.time(), label)); f.flush()
    beep(3, 1500, quiet)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recording", help="folder name inside data/ used with tools.record")
    ap.add_argument("--person", required=True)
    ap.add_argument("--session", required=True, help="s1 (calibration, same clothes) or s2 (test, clothes changed)")
    ap.add_argument("--passes", nargs="+", default=["gallery", "query"], help="gallery query; cross:<PARTNER> for a two-person crossing")
    ap.add_argument("--rest", type=float, default=8.0, help="seconds between passes")
    ap.add_argument("--speed", type=float, default=1.0, help="time scale for a dry run (0.02), real recording = 1")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    out = Path("data") / a.recording
    if not out.is_dir():
        raise SystemExit("%s does not exist: start tools.record first" % out)
    with open(out / "segments.csv", "a", encoding="utf-8") as f:
        for p in a.passes:
            kind, _, partner = p.partition(":")
            label = "%s s%s %s" % (a.person, a.session.lstrip("s"), kind) + (" with %s" % partner if partner else "")
            run_pass(f, label, kind, a.speed, a.quiet)
            time.sleep(a.rest * a.speed)
    print("segments written to", out / "segments.csv")


if __name__ == "__main__":
    main()
