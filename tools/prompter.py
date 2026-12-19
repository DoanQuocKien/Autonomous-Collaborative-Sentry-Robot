"""Countdown window for the people in a run: what to do now, big, readable from 3 m. It starts nothing and sends nothing; the operator (Claude) starts it AFTER the tool is confirmed recording.

  python -m tools.prompter --protocol door_both --name VOLUNTEER=HNHL --start-file data/session_1219/go

Waits (yellow) until --start-file exists, then counts from the epoch seconds written in it (or from the moment it appears when the file is empty).
Without --start-file the clock starts at once. Protocols: those of tools.session_ui.PROTO plus the extras below. Keys: Q or Esc quit.
"""
import argparse
import time
from pathlib import Path

import cv2
import numpy as np

from tools.sentry_ui import BLUE, GREEN, GREY, RED, WHITE, YELLOW, text
from tools.session_ui import PROTO, entries, seq, trials
from tools.trial_ui import phase_at

EXTRA = {
    "door8": entries(8, "VOLUNTEER"),
    # room-sized lock test: short legs with turns, no long straight walk (12-19: the room is about 3 x 4 m)
    "walkfree60": [(0, "VOLUNTEER: WALK freely within 2 m of the Sentry. Once, step OUT of view 3-5 s and COME BACK on the same side. Do not touch the Sentry", 60)],
    "lockroom": [(0, "VOLUNTEER: STAND at 1.5 m, face the Sentry", 5), (5, "VOLUNTEER: WALK slowly, a curve to the LEFT", 8),
                 (13, "VOLUNTEER: STOP 3 s", 3), (16, "VOLUNTEER: WALK slowly, a curve to the RIGHT", 8),
                 (24, "VOLUNTEER: STOP 3 s, turn around", 4), (28, "VOLUNTEER: WALK slowly back, a curve to the LEFT", 9),
                 (37, "VOLUNTEER: step OUT of view 3 s, then COME BACK", 8)],
    "lockdistract": [(0, "HNHL: WALK freely in front. KR: STAND to the side", 20), (20, "KR: WALK ACROSS BEHIND HNHL (between HNHL and the Sentry), and out", 12),
                     (32, "HNHL: WALK freely. KR: STAND to the side", 6), (38, "KR: WALK ACROSS BEHIND HNHL again", 12),
                     (50, "BOTH: WALK SIDE BY SIDE, 0.5 m apart", 20), (70, "KR: step AWAY and STAND. HNHL: walk freely", 20)],
    "lunge10": trials(10, "LUNGER", "STAND still at 1.5-2 m, facing the Sentry (wait until it stops)", "LUNGE NOW: one fast step, stop 0.5 m short", "BACK to the start, stand still"),
    "walk300": [(0, "ALL: WALK naturally in front of the Sentry, no lunge", 300)],
}


def protocol(name, names=()):
    """Phase list of a protocol with the role words replaced: names = ('VOLUNTEER=HNHL', ...)."""
    p = {**PROTO, **EXTRA}[name]
    for pair in names:
        old, new = pair.split("=", 1)
        p = [(s, x.replace(old, new), d) for s, x, d in p]
    return p


def start_time(path, now):
    """None while the start file is missing, else its epoch seconds (file content), falling back to `now` when it is empty or not a number."""
    f = Path(path)
    if not f.exists():
        return None
    try:
        return float(f.read_text().strip())
    except ValueError:
        return now


def wrap(s, n=30):
    words, lines, cur = s.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > n:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + [cur] if cur else lines


def step_color(instr):
    """One colour per kind of step: LUNGE red, WALK blue, STAND/STOP/HOLD green, LEAVE/BACK yellow, anything else white."""
    for word, col in (("LUNGE", RED), ("WALK", BLUE), ("STAND", GREEN), ("STOP", GREEN), ("HOLD", GREEN), ("LEAVE", YELLOW), ("BACK", YELLOW)):
        if word in instr.upper():
            return col
    return WHITE


def render(proto, t, label):
    img = np.full((540, 960, 3), 30, np.uint8)
    text(img, label, (20, 30), 0.7, GREY)
    if t is None:
        text(img, "WAITING FOR GO", (20, 130), 1.3, YELLOW, 3)
        text(img, "the operator starts the tool first", (20, 190), 0.8, WHITE, 2)
        return img
    i, instr, left = phase_at(proto, t)
    for k, ln in enumerate(wrap(instr)[:5]):
        text(img, ln, (20, 90 + 52 * k), 1.5, step_color(instr) if i is not None else GREEN, 3)
    text(img, "%4.1f s left in this step   |   run time %.0f s" % (left, t), (20, 360), 0.9, WHITE, 2)
    total = proto[-1][0] + proto[-1][2]
    cv2.rectangle(img, (20, 400), (940, 430), (70, 70, 70), -1)
    for k, (start, _, dur) in enumerate(proto):
        x0, x1 = 20 + int(920 * start / total), 20 + int(920 * (start + dur) / total)
        cv2.rectangle(img, (x0, 400), (max(x0 + 1, x1 - 1), 430), step_color(proto[k][1]) if k == i else tuple(c // 3 for c in step_color(proto[k][1])), -1)
    x = 20 + int(920 * min(t, total) / total)
    cv2.rectangle(img, (x, 396), (x + 4, 434), WHITE, -1)
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--protocol", required=True, choices=sorted({**PROTO, **EXTRA}))
    ap.add_argument("--name", action="append", default=[], metavar="OLD=NEW", help="replace a role word in the lines, e.g. VOLUNTEER=HNHL (repeatable)")
    ap.add_argument("--start-file", default=None)
    a = ap.parse_args()
    proto = protocol(a.protocol, a.name)
    t0 = None if a.start_file else time.time()
    while True:
        if t0 is None:
            t0 = start_time(a.start_file, time.time())
        cv2.imshow("prompter", render(proto, None if t0 is None else time.time() - t0, "protocol %s" % a.protocol))
        k = cv2.waitKey(50) & 0xFF
        if k in (ord("q"), 27) or cv2.getWindowProperty("prompter", cv2.WND_PROP_VISIBLE) < 1:
            break
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
