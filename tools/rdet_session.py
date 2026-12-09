"""r_det session (plan W9): how far from the robot does OSNet still match ONE enrolled person? The robot stays still, no motors, no e-stop.
A window tells the person what to do and when (stand at a tape mark, hold still), scores every frame against the person's own gallery and fills the table live.

  python -m tools.rdet_session --label r1 --ip auto                        # live: robot video
  python -m tools.rdet_session --label rehearsal --replay data/D6_reid_1128_s1/jetbot --max-frames 1100 --snap data/rdet/snaps   # rehearsal on recorded frames

Schedule (SCHEDULE below): READY (get to the first mark) -> ENROL (turn slowly in place: front, side, back; builds the gallery) -> per mark: MOVE, HOLD (recorded).
Distance = the tape mark (the truth you stand on). Similarity = max cosine of the largest person's OSNet vector over the gallery; a frame with no person counts as a miss.
r_det (single person) = the farthest mark whose match fraction is >= --min-frac with every nearer mark also passing. ONE person, no impostors: it is an upper bound,
not the plan's 3-person value (false matches of two other people need them). Output: data/rdet/<label>_<n>/ log.csv + summary.json (similarities, no vectors) and, when --out is under the
gitignored data/, the raw frames + start-of-step images (faces: local only); --snap must be under data/ too.
"""
import argparse
import csv
import json
import time
from pathlib import Path

import cv2
import numpy as np

from sentry.config import frames_allowed, is_private
from tools.sentry_ui import BLUE, GREEN, GREY, RED, WHITE, YELLOW, text

MARKS = (1.2, 1.8, 2.4, 3.0, 3.6, 4.2, 4.8)
SETTLE_S = 1.5                                     # the first seconds of a HOLD are not scored (still arriving / stopping)


def build_schedule(marks=MARKS, ready_s=4.0, enrol_s=12.0, move_s=6.0, hold_s=8.0):
    """-> [(phase, mark, start_s, duration_s)]"""
    s, t = [("READY", marks[0], 0.0, ready_s)], ready_s
    s.append(("ENROL", marks[0], t, enrol_s))
    t += enrol_s
    for k, m in enumerate(marks):
        mv = move_s if k else 0.0                      # the person already stands on the first mark after ENROL
        if mv:
            s.append(("MOVE", m, t, mv))
        s.append(("HOLD", m, t + mv, hold_s))
        t += mv + hold_s
    return s


def phase_at(schedule, t):
    for i, (_, _, start, dur) in enumerate(schedule):
        if start <= t < start + dur:
            return i
    return None


def instruction(phase, mark):
    return {"READY": "Stand at the %.1f m mark, face the robot" % mark, "ENROL": "Turn slowly on the spot: front, side, back, front",
            "MOVE": "Walk to the %.1f m mark, face the robot" % mark, "HOLD": "STAND STILL at %.1f m, face the robot" % mark}[phase]


def summarize(rows, marks, thr, min_frac=0.9, min_frames=20):
    """rows: (t_in_phase, phase, mark, sim or None). -> (per-mark dict list, r_det or None)."""
    per, r_det, ok = [], None, True
    for m in marks:
        r = [x for x in rows if x[1] == "HOLD" and x[2] == m and x[0] >= SETTLE_S]
        sims = [x[3] for x in r if x[3] is not None]
        frac = (sum(1 for v in sims if v >= thr) / len(r)) if r else None
        per.append(dict(mark=m, frames=len(r), detected=len(sims), median=float(np.median(sims)) if sims else None,
                        p10=float(np.percentile(sims, 10)) if sims else None, match_fraction=frac))
        ok = ok and frac is not None and len(r) >= min_frames and frac >= min_frac
        if ok:
            r_det = m
    return per, r_det


def beeps(phase):
    """Audio cue for the start of a step (background thread: winsound.Beep blocks). MOVE: double beep = walk to the next mark; ENROL / HOLD: one beep = start turning / stand still."""
    import threading
    pattern = {"READY": [(600, 500)], "MOVE": [(1500, 200), (1500, 200)], "ENROL": [(1000, 400)], "HOLD": [(1000, 400)]}.get(phase)   # READY (low tone) = recording started
    if pattern is None:
        return

    def run():
        try:
            import winsound
            for f, ms in pattern:
                winsound.Beep(f, ms)
                time.sleep(0.1)
        except ImportError:
            print("", end="", flush=True)
    threading.Thread(target=run, daemon=True).start()


def frames_live(ip):
    from sentry.net.zmq_rx import ZMQReceiver
    with ZMQReceiver(ip=ip) as rx:
        while True:
            f = rx.read(timeout=0.2)
            yield None if f is None else f.frame_bgr


def frames_replay(folder, max_frames):
    for p in sorted(Path(folder).glob("*.jpg"))[:max_frames]:
        yield cv2.imread(str(p))


def largest(people):
    c = [p for p in people if p.embedding is not None]
    return max(c, key=lambda p: (p.xyxy[2] - p.xyxy[0]) * (p.xyxy[3] - p.xyxy[1]), default=None)


def render(sched, i, t, frame, person, sim, thr, per, r_det, n_gallery, label):
    img = np.full((600, 960, 3), 30, np.uint8)
    text(img, "%s   r_det session (one person, robot still)" % label, (20, 28), 0.6, GREY)
    if i is None:
        text(img, "DONE", (20, 100), 1.3, GREEN, 3)
    else:
        phase, mark, start, dur = sched[i]
        text(img, instruction(phase, mark), (20, 100), 1.0, YELLOW if phase in ("READY", "MOVE") else BLUE if phase == "HOLD" else GREEN, 3)
        text(img, "%s   %.1f s left in this step   |   step %d of %d" % (phase, start + dur - t, i + 1, len(sched)), (20, 145), 0.7, WHITE, 2)
    total = sched[-1][2] + sched[-1][3]
    cv2.rectangle(img, (20, 165), (940, 185), (70, 70, 70), -1)
    for k, (phase, _, start, dur) in enumerate(sched):
        col = {"READY": (90, 90, 90), "ENROL": (60, 140, 60), "MOVE": (60, 90, 140), "HOLD": (200, 140, 60)}[phase]
        cv2.rectangle(img, (20 + int(920 * start / total) + 1, 165), (20 + int(920 * (start + dur) / total) - 1, 185), col if k == i else tuple(c // 2 for c in col), -1)
    x = 20 + int(920 * min(t, total) / total)
    cv2.rectangle(img, (x, 160), (x + 3, 190), WHITE, -1)
    if frame is not None:                                           # camera thumbnail with the scored person
        th = cv2.resize(frame, (400, 300))
        if person is not None:
            sx, sy = 400 / frame.shape[1], 300 / frame.shape[0]
            x0, y0, x1, y1 = person.xyxy
            cv2.rectangle(th, (int(x0 * sx), int(y0 * sy)), (int(x1 * sx), int(y1 * sy)), GREEN if sim is not None and sim >= thr else RED, 2)
        img[215:515, 20:420] = th
    else:
        text(img, "no video", (150, 370), 0.8, RED)
    ok = sim is not None and sim >= thr
    if i is not None and sched[i][0] == "ENROL":                        # a gallery frame matches itself: show no score while enrolling
        text(img, "enrolling: %s" % ("no person in view" if person is None else "person seen"), (20, 540), 0.7, GREEN if person is not None else RED, 2)
    else:
        text(img, "similarity %s  (match >= %.2f)  %s" % ("-" if sim is None else "%.2f" % sim, thr, "MATCH" if ok else ("no person" if sim is None else "no match")), (20, 540), 0.7, GREEN if ok else RED, 2)
    text(img, "gallery %d vectors" % n_gallery, (20, 570), 0.55, GREY)
    text(img, "mark   frames  median   p10   matched", (450, 235), 0.55, GREY)
    for k, p in enumerate(per):
        f = p["match_fraction"]
        line = "%.1f m  %5d   %s   %s   %s" % (p["mark"], p["frames"], "  -  " if p["median"] is None else "%.2f" % p["median"], " -  " if p["p10"] is None else "%.2f" % p["p10"], "   -" if f is None else "%3.0f %%" % (100 * f))
        text(img, line, (450, 265 + 30 * k), 0.6, WHITE if p["frames"] else GREY)
    text(img, "r_det so far: %s" % ("-" if r_det is None else "%.1f m" % r_det), (450, 265 + 30 * len(per) + 20), 0.8, GREEN if r_det else GREY, 2)
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", default="rdet")
    ap.add_argument("--ip", default="auto")
    ap.add_argument("--replay", default=None, help="folder of jpg frames: rehearsal at --fps with a virtual clock")
    ap.add_argument("--fps", type=float, default=10.0)
    ap.add_argument("--max-frames", type=int, default=100000)
    ap.add_argument("--marks", type=float, nargs="+", default=list(MARKS))
    ap.add_argument("--min-frac", type=float, default=0.9)
    ap.add_argument("--threshold", type=float, default=0.70, help="cosine at or above which a frame counts as a match. PROVISIONAL 0.70: just above the highest KR-vs-DQK similarity seen offline (0.69, D7 walks, DQK gallery of rdet r2_1). "
                    "NOT the face value 0.45 (config [thresholds] whitelist_cosine): OSNet's lock threshold is calibrated against impostors at FAR <= 1 %% (tools.evaluate_reid)")
    ap.add_argument("--out", default="data/rdet")
    ap.add_argument("--snap", default=None, help="save the window at the start of every step into this folder (rehearsal evidence; faces: must be under the gitignored data/)")
    ap.add_argument("--no-window", action="store_true")
    fr = ap.add_mutually_exclusive_group()
    fr.add_argument("--save-frames", dest="save_frames", action="store_true", help="keep EVERY raw frame (<run>/frames/*.jpg + frames.csv with the box and similarity) plus the annotated start-of-step images in <run>/steps; faces: only allowed when --out is under the gitignored data/")
    fr.add_argument("--no-save-frames", dest="save_frames", action="store_false", help="keep no images")
    ap.set_defaults(save_frames=None)                    # default: kept when --out is under data/ (rework/training data), never elsewhere
    ap.add_argument("--beep", action="store_true", help="audio cue at each step start (use with --no-window)")
    a = ap.parse_args()
    try:
        a.save_frames = frames_allowed(a.out, a.save_frames)
    except ValueError as exc:
        ap.error(str(exc))
    if a.snap and not is_private(a.snap):
        ap.error("--snap images show the person: the folder must be under the gitignored data/")
    from sentry.perception.reid import PersonReID
    thr = a.threshold
    reid = PersonReID.from_config()
    sched = build_schedule(tuple(a.marks))
    if a.replay:
        src = frames_replay(a.replay, a.max_frames)
    else:
        from sentry.net.discover import resolve
        src = frames_live(resolve(a.ip))
    print("threshold %.2f | %d steps, %.0f s | window 'rdet' (Q or Esc quits)" % (thr, len(sched), sched[-1][2] + sched[-1][3]), flush=True)
    gallery, rows, n, t0, last_i = [], [], 0, time.time(), -1
    person = sim = frame = None
    per, r_det = summarize(rows, a.marks, thr, a.min_frac)
    snap = Path(a.snap) if a.snap else None
    if snap:
        snap.mkdir(parents=True, exist_ok=True)
    total = sched[-1][2] + sched[-1][3]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    k = 1 + max([int(p.name[len(a.label) + 1:]) for p in out.glob(a.label + "_*") if p.name[len(a.label) + 1:].isdigit()], default=0)
    run = out / ("%s_%d" % (a.label, k))
    run.mkdir()
    keep = a.save_frames
    if keep:
        (run / "steps").mkdir()
        (run / "frames").mkdir()
    frame_log = []
    mid_saved = set()
    for frame in src:
        t = n / a.fps if a.replay else time.time() - t0
        n += 1
        if t >= total:
            break
        i = phase_at(sched, t)
        if frame is not None and i is not None:
            person = largest(reid(frame, t).people)
            phase, mark, start, _ = sched[i]
            if person is not None and phase == "ENROL" and len(gallery) < 240:
                gallery.append(person.embedding)
            sim = float(np.max(np.stack(gallery) @ person.embedding)) if person is not None and gallery else None
            if phase == "HOLD" and gallery:
                rows.append((t - start, phase, mark, sim))
                if n % 10 == 0:
                    per, r_det = summarize(rows, a.marks, thr, a.min_frac)
        elif frame is None:
            person = sim = None
        img = render(sched, i, t, frame, person, sim, thr, per, r_det, len(gallery), a.label)
        if keep and frame is not None:
            cv2.imwrite(str(run / "frames" / ("%06d.jpg" % n)), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
            frame_log.append((n, round(t, 3), "" if i is None else sched[i][0], "" if i is None else sched[i][1], "" if person is None else ",".join("%.0f" % v for v in person.xyxy),
                              "" if sim is None else round(sim, 4)))
        if keep and frame is not None and i is not None:
            phase, mark, start, _ = sched[i]
            if i != last_i or (phase == "HOLD" and t - start >= 4.0 and i not in mid_saved):
                mid_saved.add(i) if i == last_i else None
                shot = frame.copy()
                if person is not None:
                    x0, y0, x1, y1 = (int(v) for v in person.xyxy)
                    cv2.rectangle(shot, (x0, y0), (x1, y1), GREEN if sim is not None and sim >= thr else RED, 2)
                text(shot, "%s %.1f m t=%.1fs sim=%s" % (phase, mark, t, "-" if sim is None else "%.2f" % sim), (10, 24), 0.6, WHITE, 1)
                cv2.imwrite(str(run / "steps" / ("step_%02d_%s_%.1fm_%s.jpg" % (i, phase, mark, "start" if i != last_i else "mid"))), shot)
        if i != last_i and i is not None:
            print("t %5.1f  %s  %s" % (t, sched[i][0], instruction(sched[i][0], sched[i][1])), flush=True)
            if a.beep:
                beeps(sched[i][0])
        if snap and i != last_i:
            cv2.imwrite(str(snap / ("step_%02d.png" % (0 if i is None else i))), img)
        last_i = i
        if not a.no_window:
            cv2.imshow("rdet", img)
            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27) or cv2.getWindowProperty("rdet", cv2.WND_PROP_VISIBLE) < 1:
                break
    per, r_det = summarize(rows, a.marks, thr, a.min_frac)
    if keep:
        with open(run / "frames.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(("frame", "t", "phase", "mark_m", "person_xyxy", "similarity"))
            w.writerows(frame_log)
    with open(run / "log.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(("t_in_step", "phase", "mark_m", "similarity"))
        w.writerows((round(r[0], 3), r[1], r[2], "" if r[3] is None else round(r[3], 4)) for r in rows)
    (run / "summary.json").write_text(json.dumps(dict(label=a.label, replay=a.replay, threshold=thr, min_frac=a.min_frac, gallery_vectors=len(gallery), per_mark=per,
                                                      r_det_single_person_m=r_det, note="one person, no impostors: upper bound, not the plan's 3-person r_det",
                                                      date=time.strftime("%Y-%m-%d %H:%M")), indent=1, allow_nan=False))
    if a.beep:
        for _ in range(3):
            beeps("ENROL")
            time.sleep(0.6)
    print("r_det (single person): %s | saved %s" % ("none" if r_det is None else "%.1f m" % r_det, run), flush=True)
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
