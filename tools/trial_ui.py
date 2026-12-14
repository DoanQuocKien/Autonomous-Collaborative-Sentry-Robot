"""Monitor window for a robot trial: what to do now (big, readable from 3 m), the e-stop state and the live numbers. MONITORING ONLY: it sends nothing to the robot.

  1) python -m tools.trial_ui --ip <robot ip> --protocol c7          (needs JETBOT_PASSWORD, only to read the e-stop latch over SSH)
  2) python -m tools.pursue_live ... (writes data/pursuit/live_status.json every frame; the clock of the protocol is the run time t of that file)

Protocols (PROTOCOLS below): c7 = pursuit and hold trial, 60 s. Keys: Q or Esc quit.
The e-stop strip reads /home/jetbot/sentry/ESTOP: present = motion not allowed; its text says why (startup, button N pressed, R1 released); absent = GO.
"""
import argparse
import json
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from tools.sentry_ui import BLUE, GREEN, GREY, RED, WHITE, YELLOW, text

# (start_s, instruction, duration_s); the run ends after the last phase
PROTOCOLS = {
    "c7": [(0, "STAND STILL at 1.2 m (robot holds)", 10),
           (10, "WALK AWAY slowly, straight (1 tile per 4 s)", 25),
           (35, "STOP: stand still more than 2 s (hold entry)", 7),
           (42, "WALK slowly again, straight, no sidestep", 18)],
    # D3 re-ID following run, 90 s (half of the 180 s plan); HNHL = target, KR = distractor
    "d3": [(0, "HNHL: WALK AWAY slowly, straight.  KR: stand still, out of the way", 20),
           (20, "HNHL: keep walking.  KR: CROSS between robot and HNHL, twice", 20),
           (40, "HNHL: STOP 3 s, then walk again.  KR: stand still", 20),
           (60, "HNHL + KR: WALK SIDE BY SIDE, then separate", 20),
           (80, "KR: LEAVE the view and COME BACK.  HNHL: walk", 10)],
}
STATUS_STALE_S = 1.5


def phase_at(protocol, t):
    """(index, instruction, seconds_left) of the phase running at run time t; (None, 'DONE', 0.0) after the last one."""
    for i, (start, text_, dur) in enumerate(protocol):
        if start <= t < start + dur:
            return i, text_, start + dur - t
    return None, "DONE: stop walking", 0.0


def estop_state(latch):
    """latch = text of the ESTOP file, '' when absent, None when unknown -> (label, colour)."""
    if latch is None:
        return "E-STOP: no link to the robot", YELLOW
    if latch == "":
        return "GO: robot may move (keep R1 held)", GREEN
    if latch.startswith("R1 released"):
        return "ARMED: hold R1 to move", YELLOW
    return "STOPPED (%s): hold Start 1.5 s to arm" % latch, RED


class Latch(threading.Thread):
    """Polls the e-stop latch over SSH, reconnecting when the link drops; .value is None until the first good read."""

    def __init__(self, ip):
        super().__init__(daemon=True)
        self.ip, self.value, self.stop = ip, None, False

    def run(self):
        from tools import jetbot_ssh
        client = None
        while not self.stop:
            try:
                if client is None:
                    client = jetbot_ssh.connect(self.ip, "jetbot", os.environ["JETBOT_PASSWORD"])
                _, o, _ = client.exec_command("cat /home/jetbot/sentry/ESTOP 2>/dev/null; echo \"[$?]\"", timeout=5)
                out = o.read().decode(errors="replace").strip()
                self.value = "" if out.endswith("[1]") else out[:out.rfind("[")].strip()
            except Exception:
                self.value, client = None, None
                time.sleep(1.0)
            time.sleep(0.25)


def read_status(path):
    try:
        d = json.loads(Path(path).read_text())
        return d if time.time() - d["wall"] < STATUS_STALE_S or d.get("ended") else None
    except Exception:
        return None


def pct(x):
    return "-" if x is None else "%.0f %%" % (100 * x)


def render(proto, st, latch, label):
    img = np.full((540, 960, 3), 30, np.uint8)
    text(img, "%s   protocol %s" % (label, "c7"), (20, 30), 0.7, GREY)
    running = st is not None and not st.get("ended")
    es_text, es_col = estop_state(latch)
    if running:
        t = st["t"] or 0.0
        i, instr, left = phase_at(proto, t)
        col = BLUE if i is not None else GREEN
        text(img, instr, (20, 130), 1.1, col, 3)
        text(img, "%4.1f s left in this step   |   run time %.0f s" % (left, t), (20, 190), 0.9, WHITE, 2)
        total = proto[-1][0] + proto[-1][2]
        cv2.rectangle(img, (20, 215), (940, 245), (70, 70, 70), -1)                                       # timeline bar with the phase boundaries
        for k, (start, _, dur) in enumerate(proto):
            x0, x1 = 20 + int(920 * start / total), 20 + int(920 * (start + dur) / total)
            cv2.rectangle(img, (x0 + 1, 215), (x1 - 1, 245), (200, 140, 60) if k == i else ((110, 80, 40) if k % 2 else (80, 110, 40)), -1)
        cv2.rectangle(img, (20 + int(920 * min(t, total) / total), 212), (24 + int(920 * min(t, total) / total), 248), WHITE, -1)
    elif st is not None:
        text(img, "RUN ENDED", (20, 130), 1.3, GREEN, 3)
        text(img, "numbers below are the final ones; the log is saved in data/pursuit", (20, 190), 0.7, WHITE, 1)
    else:
        text(img, "WAITING FOR THE RUN", (20, 130), 1.2, YELLOW, 3)
        text(img, "start tools.pursue_live, then arm and hold R1", (20, 190), 0.8, WHITE, 2)
    cv2.rectangle(img, (0, 285), (960, 335), (50, 50, 50), -1)
    text(img, es_text, (20, 321), 0.95, es_col, 2)
    if st is not None:
        d = st.get("dist_m")
        rows = [("mode", st.get("mode") or "-"), ("distance", "-" if d is None else "%.2f m  (aim 1.20 +/- 0.20)" % d),
                ("command", "v %s  w %s" % (st.get("v"), st.get("w"))), ("tracked", pct(st.get("tracked"))),
                ("in band so far", pct(st.get("in_band"))), ("centred so far", pct(st.get("centred"))), ("hold events", str(st.get("holds") or []))]
        for k, (name, val) in enumerate(rows):
            text(img, "%-15s %s" % (name, val), (20, 375 + 24 * k), 0.65, WHITE, 1)
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--protocol", choices=sorted(PROTOCOLS), default="c7")
    ap.add_argument("--status", default="data/pursuit/live_status.json")
    a = ap.parse_args()
    from sentry.net.discover import resolve
    ip = resolve(a.ip)
    latch = Latch(ip)
    if "JETBOT_PASSWORD" in os.environ:
        latch.start()
    print("robot at", ip, "- window 'trial' opened (Q or Esc to quit)", flush=True)
    while True:
        cv2.imshow("trial", render(PROTOCOLS[a.protocol], read_status(a.status), latch.value, ip))
        k = cv2.waitKey(50) & 0xFF
        if k in (ord("q"), 27) or cv2.getWindowProperty("trial", cv2.WND_PROP_VISIBLE) < 1:
            break
    latch.stop = True
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
