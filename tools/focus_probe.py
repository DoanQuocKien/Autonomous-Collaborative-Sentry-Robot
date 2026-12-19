"""Which Tower camera setting gives the highest face sharpness (the number the enrolment gate compares with [door_live] min_sharpness)?

A person stands still in front of the Tower (1-2 m, facing the lens). For each setting below: apply it over /control (port 80), wait, read frames for --seconds,
and print the median face width, median sharpness (same function as the gate: tools.enroll_door -> sentry.perception.face.face_sharpness) and the share of frames >= the gate.
ONE stream client only (do not run it next to enroll_door / monitor_door). Saves numbers only (no frames, no faces). The Tower's registers are restored at the end.

  python -m tools.focus_probe --ip 10.x.x.x --seconds 5
"""
import argparse
import json
import statistics
import time
import urllib.request
from pathlib import Path

from sentry.config import DEFAULT_PATH, load
from sentry.net.mjpeg_rx import MJPEGReceiver
from sentry.perception.face import face_sharpness
from tools.monitor_door import face_options, load_door_encoder

# (name, registers): each setting is applied on top of the RESTORED defaults, so they do not stack
SETTINGS = [
    ("svga q12 (the enrolment default)", dict(framesize=9, quality=12)),
    ("svga q12 + contrast +1", dict(framesize=9, quality=12, contrast=1)),
    ("svga q12 + exposure level -1", dict(framesize=9, quality=12, ae_level=-1)),
    ("svga q12 + manual exposure 100 (auto gave 204)", dict(framesize=9, quality=12, aec=0, aec_value=100)),
    ("svga q12 + manual exposure 60, gain ceiling 8x", dict(framesize=9, quality=12, aec=0, aec_value=60, gainceiling=2)),
    ("svga q6 (less JPEG loss)", dict(framesize=9, quality=6)),
    ("svga q12 + dcw off", dict(framesize=9, quality=12, dcw=0)),
    ("vga q12", dict(framesize=8, quality=12)),
]
# this firmware answers HTTP 500 to the sensor 'sharpness' register, so it is not tested
XGA = [("xga q%d%s" % (q, " + contrast +1" if c else ""), dict(framesize=10, quality=q, **({"contrast": 1} if c else {})))
       for q in (12, 18, 24) for c in (0, 1)]       # --xga: the size enrolment nearly worked at (2/5 poses), which quality / contrast keeps the sharpness up
RESTORE = dict(framesize=8, quality=25, contrast=0, ae_level=0, aec=1, gainceiling=0, dcw=1)


def ctl(ip, **vals):
    for var, val in vals.items():
        urllib.request.urlopen("http://%s/control?var=%s&val=%d" % (ip, var, val), timeout=3).read()


def summarise(widths, sharps, n_frames, seconds, gate):
    """One row of the table from the per-frame lists (frames with exactly one face) and the frame count."""
    if not sharps:
        return dict(frames=n_frames, fps=round(n_frames / seconds, 1), faces=0)
    s = sorted(sharps)
    return dict(frames=n_frames, fps=round(n_frames / seconds, 1), faces=len(s), width_median=round(statistics.median(widths)),
                sharp_median=round(statistics.median(s), 1), sharp_p25=round(s[len(s) // 4], 1), sharp_p75=round(s[3 * len(s) // 4], 1),
                share_ge_gate=round(sum(v >= gate for v in s) / len(s), 2))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", required=True)
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--xga", action="store_true", help="test XGA 1024x768 at several qualities instead of the default list")
    ap.add_argument("--settle", type=float, default=1.5)
    ap.add_argument("--out", default="data/session_1219/focus_probe.json")
    a = ap.parse_args()
    cfg = load(DEFAULT_PATH)
    model, _, _ = face_options(cfg, "adaface_ir50", True)      # the enrolment recipe
    encoder = load_door_encoder(DEFAULT_PATH, model)
    gate = float(cfg["door_live"]["min_sharpness"])
    rows = []
    try:
        ctl(a.ip, **RESTORE)
        with MJPEGReceiver(url="http://%s:81/stream" % a.ip, request_timeout_s=2., join_timeout_s=3.) as src:
            for name, regs in (XGA if a.xga else SETTINGS):
                ctl(a.ip, **RESTORE)
                ctl(a.ip, **regs)
                t0 = time.perf_counter()
                while time.perf_counter() - t0 < a.settle:
                    src.read(timeout=.2)
                widths, sharps, n, t0 = [], [], 0, time.perf_counter()
                while time.perf_counter() - t0 < a.seconds:
                    fr = src.read(timeout=.2)
                    if fr is None:
                        continue
                    n += 1
                    faces = encoder.extract(fr.frame_bgr)
                    if len(faces) == 1:
                        x1, y1, x2, y2 = faces[0]["bbox"]
                        widths.append(x2 - x1)
                        sharps.append(face_sharpness(fr.frame_bgr, faces[0]["bbox"]))
                row = dict(setting=name, registers=regs, **summarise(widths, sharps, n, a.seconds, gate))
                rows.append(row)
                print(json.dumps(row), flush=True)
    finally:
        ctl(a.ip, **RESTORE)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(dict(gate=gate, rows=rows), indent=1))
    print("saved", a.out)


if __name__ == "__main__":
    main()
