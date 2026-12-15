"""Second window for every camera or moving task: the Sentry camera as the pipeline gets it, the live numbers of the running tool, the e-stop strip and the battery.
Read-only: a second video subscriber (the Sentry publishes to any number of them; it adds about one more stream of Wi-Fi downlink) plus the same read-only SSH
strip as tools.session_ui. It sends nothing to the Sentry and never touches the control path. session_ui starts it by itself with the first moving step.

  python -m tools.run_view [--ip auto] [--status data/pursuit/live_status.json]      Q or Esc closes it
  python -m tools.run_view --selftest
"""
import argparse
import time
from collections import deque

import cv2
import numpy as np

from tools.sentry_ui import BLUE, GREEN, GREY, RED, WHITE, YELLOW, text
from tools.session_ui import Link
from tools.trial_ui import estop_state, read_status

IMG_W, IMG_H, PANEL_W = 640, 480, 380
FIELDS = [("mode", "mode"), ("state", "state"), ("t", "run time s"), ("dist_m", "distance m"), ("v", "v m/s"), ("w", "omega rad/s"),
          ("tracked", "tracked"), ("in_band", "in band"), ("centred", "centred"), ("holds", "holds")]


def fmt(v):
    return ("%.2f" % v) if isinstance(v, float) else str(v)


def render(frame, fps, age, latch, volts, status, why=""):
    img = np.full((IMG_H + 60, IMG_W + PANEL_W, 3), 30, np.uint8)
    if frame is not None:
        img[60:60 + IMG_H, :IMG_W] = cv2.resize(frame, (IMG_W, IMG_H))
    else:
        text(img, "no camera frame yet", (180, 300), 0.8, YELLOW, 2)
    es, ec = estop_state(latch) if latch is not None else ("Sentry OFFLINE (%s)" % why, YELLOW)
    cv2.rectangle(img, (0, 0), (img.shape[1], 56), (45, 45, 45), -1)
    text(img, es, (12, 24), 0.7, ec, 2)
    text(img, "battery %s   video %.0f fps   frame age %s" % ("?" if volts is None else "%.2f V" % volts, fps, "-" if age is None else "%.1f s" % age),
         (12, 48), 0.5, RED if age is not None and age > 1.0 else WHITE, 1)
    x, y = IMG_W + 14, 90
    if status is None:
        for ln in ("no live numbers from the running tool", "(only pursue_live writes them;", "explore / min_pwm show video only)"):
            text(img, ln, (x, y), 0.5, GREY, 1)
            y += 22
    else:
        for k, name in FIELDS:
            if k in status:
                text(img, "%-12s %s" % (name, fmt(status[k])), (x, y), 0.55, GREEN if k == "state" and status[k] == "RUN" else WHITE, 1)
                y += 26
        if status.get("ended"):
            text(img, "RUN ENDED", (x, y + 10), 0.8, YELLOW, 2)
    return img


def selftest():
    f = np.zeros((480, 640, 3), np.uint8)
    for lat in (None, "", "startup"):
        assert render(f, 20.0, 0.05, lat, 12.4, {"mode": "PURSUE", "state": "RUN", "t": 3.2, "holds": []}, "x").shape == (540, 1020, 3)
    assert render(None, 0, None, None, None, None).shape == (540, 1020, 3)
    print("run_view selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--status", default="data/pursuit/live_status.json")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    from sentry.net.discover import resolve
    from sentry.net.zmq_rx import ZMQReceiver
    link = Link(a.ip)
    link.start()
    stamps, frame, last = deque(maxlen=30), None, None
    with ZMQReceiver(ip=resolve(a.ip)) as rx:
        while True:
            f = rx.read(timeout=0.05)
            if f is not None:
                stamps.append(f.t_rx)
                frame, last = f.frame_bgr, time.time()
            fps = (len(stamps) - 1) / (stamps[-1] - stamps[0]) if len(stamps) > 1 and stamps[-1] > stamps[0] else 0.0
            cv2.imshow("run view", render(frame, fps, None if last is None else time.time() - last, "R1 released" if link.latch and link.lastlog.startswith("ARMED") else link.latch, link.volts, read_status(a.status), link.why))
            k = cv2.waitKey(1) & 0xFF
            if k in (27, ord("q")) or cv2.getWindowProperty("run view", cv2.WND_PROP_VISIBLE) < 1:
                break
    link.stop = True


if __name__ == "__main__":
    main()
