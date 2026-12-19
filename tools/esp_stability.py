"""Record Tower (ESP32-CAM) behaviour for a while: serial log (boot banners, reset reasons) + reachability every few seconds.

    python -m tools.esp_stability --port COM4 --ip 172.31.189.9 --minutes 30 --power "laptop USB" [--no-reset]

Why (2026-12-15): the Tower dropped off the hotspot three times during the classroom session. Suspects: the new 2 x 18650 pack / buck
converter (brownout), the laptop USB port, the higher-resolution enrolment setting, Wi-Fi. The serial log names the reset reason
(`rst:0xf` BROWNOUT_RST, `rst:0xc` software, `rst:0x1` power-on, `rst:0x8`/`0x7` watchdog) and prints "Brownout detector was triggered".
Reads only: GET /status on port 80 (never the stream on port 81: the Tower serves one stream client at a time) and one ICMP ping per sample.
The DTR line stays low (IO0 high, normal boot); unless --no-reset, EN is pulsed once at the start so the first boot banner is captured.
Output in --out: serial.log (laptop time + line), samples.csv (t, ping_ms, http_ms, framesize, quality), summary.json.
"""
import argparse
import csv
import json
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import serial

RST = re.compile(r"rst:(0x[0-9a-f]+)\s*\(([A-Z_0-9]+)\)")


def ping_ms(ip, timeout_ms=1500):
    out = subprocess.run(["ping", "-n", "1", "-w", str(timeout_ms), ip], capture_output=True, text=True).stdout
    m = re.search(r"time[=<](\d+)ms", out)
    return int(m.group(1)) if m and "TTL=" in out else None


def http_status(ip, timeout=2.5):
    t = time.perf_counter()
    try:
        d = json.loads(urllib.request.urlopen("http://%s/status" % ip, timeout=timeout).read())
        return round((time.perf_counter() - t) * 1000), d.get("framesize"), d.get("quality")
    except (OSError, ValueError):
        return None, None, None


def reader(port, baud, reset, path, stop, stats):
    ser = serial.Serial(port, baud, timeout=0.2)
    ser.setDTR(False)
    if reset:
        ser.setRTS(True)
        time.sleep(0.15)
        ser.setRTS(False)
    buf = b""
    with open(path, "w", encoding="utf-8") as f:
        while not stop.is_set():
            buf += ser.read(512)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", "replace").rstrip()
                f.write("%.3f %s\n" % (time.time(), text))
                f.flush()
                m = RST.search(text)
                if m:
                    stats["resets"].append((round(time.time(), 1), m.group(1), m.group(2)))
                if "Brownout" in text:
                    stats["brownout_lines"] += 1
    ser.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="serial port; omit (pack-only power, USB unplugged) to log reachability only")
    ap.add_argument("--ip", required=True)
    ap.add_argument("--minutes", type=float, default=30.0)
    ap.add_argument("--every", type=float, default=5.0, help="seconds between reachability samples")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--power", default="unknown", help="what powers the Tower during this record (written to the summary)")
    ap.add_argument("--no-reset", action="store_true")
    ap.add_argument("--out", default="data/esp32_stability_1215")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=False)
    stop, stats = threading.Event(), {"resets": [], "brownout_lines": 0}
    th = threading.Thread(target=reader, args=(a.port, a.baud, not a.no_reset, out / "serial.log", stop, stats), daemon=True) if a.port else None
    if th:
        th.start()
    t0 = time.time()
    rows, down_since, outages = [], None, []
    with open(out / "samples.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_s", "ping_ms", "http_ms", "framesize", "quality"])
        while time.time() - t0 < a.minutes * 60:
            p = ping_ms(a.ip)
            h, fs, q = http_status(a.ip)
            t = round(time.time() - t0, 1)
            w.writerow([t, p, h, fs, q])
            f.flush()
            rows.append((t, p, h))
            up = p is not None and h is not None
            if not up and down_since is None:
                down_since = t
            if up and down_since is not None:
                outages.append((down_since, t))
                down_since = None
            time.sleep(max(0.0, a.every - 0.5))
    stop.set()
    if th:
        th.join(3)
    if down_since is not None:
        outages.append((down_since, None))
    pings = [r[1] for r in rows if r[1] is not None]
    summary = dict(power=a.power, minutes=round((time.time() - t0) / 60, 1), samples=len(rows), ping_lost=sum(r[1] is None for r in rows),
                   http_failed=sum(r[2] is None for r in rows), ping_ms_median=sorted(pings)[len(pings) // 2] if pings else None,
                   ping_ms_max=max(pings) if pings else None, outages_t_s=outages, serial_resets=stats["resets"], brownout_lines=stats["brownout_lines"],
                   reset_pulse_at_start=bool(a.port) and not a.no_reset, serial=bool(a.port))
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1), flush=True)


if __name__ == "__main__":
    main()
