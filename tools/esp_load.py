"""Stream-load test of the Tower (ESP32-CAM) for the stability record: one clean stream client, two phases, fps per 10 s to a CSV.

    python -m tools.esp_load --ip 172.31.189.9 --start-after 540 --phase-s 600 --out data/esp32_stability_1215/load.csv

Phase 1 = the deployed setting (VGA, JPEG q25); phase 2 = the enrolment setting (SVGA, q12, `tools.enroll_door --hires`).
Sets the camera over GET /control on port 80 and ALWAYS restores VGA q25 at the end. Run with tools.esp_stability (serial log) alongside:
a brownout or reset in phase 2 only is the hi-res current peak, in both phases the supply. Only one stream client may run at a time.
"""
import argparse
import csv
import time
import urllib.request

import cv2


def ctl(ip, **vals):
    for k, v in vals.items():
        urllib.request.urlopen("http://%s/control?var=%s&val=%d" % (ip, k, v), timeout=3).read()


def phase(ip, name, seconds, w):
    cap = cv2.VideoCapture("http://%s:81/stream" % ip)
    t0 = tw = time.time()
    n = n_all = bad = 0
    while time.time() - t0 < seconds:
        ok, f = cap.read()
        if ok:
            n += 1
            n_all += 1
            h, wd = f.shape[:2]
        else:
            bad += 1
            time.sleep(0.2)
        if time.time() - tw >= 10:
            w.writerow([name, round(time.time() - t0), round(n / (time.time() - tw), 2), bad, "%dx%d" % (wd, h) if n_all else ""])
            n, bad, tw = 0, 0, time.time()
    cap.release()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", required=True)
    ap.add_argument("--start-after", type=float, default=0)
    ap.add_argument("--phase-s", type=float, default=600)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    time.sleep(a.start_after)
    with open(a.out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["phase", "t_s", "fps", "failed_reads", "size"])
        try:
            phase(a.ip, "VGA_q25", a.phase_s, w); f.flush()
            ctl(a.ip, framesize=9, quality=12)
            phase(a.ip, "SVGA_q12", a.phase_s, w)
        finally:
            try:
                ctl(a.ip, framesize=8, quality=25)
            except OSError as exc:
                print("WARNING: could not restore VGA q25:", exc)


if __name__ == "__main__":
    main()
