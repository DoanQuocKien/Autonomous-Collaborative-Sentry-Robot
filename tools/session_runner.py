"""Executes the steps of tools/session_ui.py: auto-configured environment, preflight checks, launch, supervision, auto-run of a whole task.

Everything it starts is tracked by a handle, and only those handles can be stopped from the UI (never another program). Motion steps (pursue_live,
explore_live, session_run, min_pwm_probe, ...) are only launched when the Sentry link and a battery reading exist and the battery is >= 11.4 V;
`--no-estop` is refused; the Sentry still moves only while R1 is held (jetson/estop.py), nothing here arms or bypasses that.
Output of every step goes to data/session_1215/logs/<task>_<step>.log (no images).
"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGDIR = "data/session_1215/logs"
DEFAULT_PW = "jetbot"            # the image's documented default (docs/JetBot Notes.md); JETBOT_PASSWORD in the environment wins
BATT_LIVE_MIN = 11.4
GATE_S = 10.0                    # countdown before a motion / protocol step starts by itself (W holds, L starts now)
MOTION_TOOLS = ("pursue_live", "explore_live", "session_run", "min_pwm_probe", "find_door", "deploy_live")
FALLBACK_POSE = "calib/camera_pose_tower_1212_1.json"
VIEW = ("view", 0)              # handle of the second window tools.run_view
CREATE_NEW_CONSOLE = 0x00000010
CREATE_NO_WINDOW = 0x08000000


def child_env(base=None):
    """The environment every step runs in: the sentry interpreter first on PATH, PYTHONPATH, UTF-8, unbuffered output, HF cache on D:."""
    e = dict(os.environ if base is None else base)
    env_dir = Path(sys.executable).parent
    e["PATH"] = os.pathsep.join([str(env_dir), str(env_dir / "Scripts"), e.get("PATH", "")])
    e.update(PYTHONPATH=".", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    e.setdefault("HF_HOME", r"D:\huggingface")
    if not e.get("JETBOT_PASSWORD"):
        e["JETBOT_PASSWORD"] = DEFAULT_PW
    return e


LOCAL_TOWER = "http://127.0.0.1:81/stream"       # tools.esp_mjpeg_relay (GC2145 board, UDP tile stream)


def _is_mjpeg(ip, timeout=1.5):
    import http.client
    try:
        c = http.client.HTTPConnection(ip, 81, timeout=timeout)
        c.request("GET", "/stream")
        ok = "multipart" in (c.getresponse().getheader("Content-Type") or "")
        c.close()
        return ok
    except Exception:
        return False


def find_tower(local_ip=None, probe=_is_mjpeg):
    """URL of a Tower that serves MJPEG itself (OV2640 board: http://<ip>:81/stream, the IP changes with every hotspot start), else None.
    Scans the laptop's /24 for hosts with port 81 open, then asks each for a multipart stream."""
    import socket
    from concurrent.futures import ThreadPoolExecutor
    if local_ip is None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            local_ip = s.getsockname()[0]
        except OSError:
            return None
        finally:
            s.close()
    base = local_ip.rsplit(".", 1)[0]

    def open81(ip):
        try:
            socket.create_connection((ip, 81), 0.4).close()
            return ip
        except OSError:
            return None
    with ThreadPoolExecutor(64) as ex:
        hosts = [ip for ip in ex.map(open81, ["%s.%d" % (base, i) for i in range(1, 255) if "%s.%d" % (base, i) != local_ip]) if ip]
    for ip in hosts:
        if probe(ip):
            return "http://%s:81/stream" % ip
    return None


class _Done:
    """Stand-in process for a step that needs no process (rc 0)."""
    pid = 0

    def poll(self):
        return 0


def fresh_out_dir(cmd, root="."):
    """monitor_door refuses an existing --out-dir: a rerun gets <dir>_2, <dir>_3 ... (the first run's data stays untouched)."""
    import re
    m = re.search(r"--out-dir (\S+)", cmd)
    if "monitor_door" not in cmd or not m or not (Path(root) / m.group(1)).exists():
        return cmd
    n = 2
    while (Path(root) / ("%s_%d" % (m.group(1), n))).exists():
        n += 1
    return cmd.replace(m.group(0), "--out-dir %s_%d" % (m.group(1), n))


def is_motion(cmd):
    return any(t in cmd for t in MOTION_TOOLS)


def refuse(cmd, volts, link_ok):
    """Reason not to launch this command now, or None."""
    if "--no-estop" in cmd:
        return "refused: --no-estop is never used"
    if is_motion(cmd):
        if not link_ok or volts is None:
            return "refused: no Sentry link / battery reading (check JETBOT_PASSWORD and the hotspot)"
        if volts < BATT_LIVE_MIN:
            return "refused: battery %.2f V < %.1f V (live tools refuse it too): charge" % (volts, BATT_LIVE_MIN)
    return None


def resolve_pose(pose, root="."):
    """The pose placeholder text from the UI means 'no file yet': fall back to the 12-12 registration if it exists."""
    if pose.startswith("<"):
        return FALLBACK_POSE if (Path(root) / FALLBACK_POSE).exists() else None
    return pose


def free_ram_gb():
    try:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong),
                        ("av", ctypes.c_ulonglong), ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]
        m = MS()
        m.l = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ap / 2 ** 30
    except Exception:
        return None


def startup_checks(root="."):
    """List of (ok, text) shown once at the start: the things that silently broke earlier sessions."""
    r = Path(root)
    out = [(True, "python %s" % sys.executable)]
    ram = free_ram_gb()
    out.append((ram is None or ram >= 2.5, "free RAM %s GB (close Discord / idle editors below 2.5)" % ("?" if ram is None else "%.1f" % ram)))
    out.append(((r / FALLBACK_POSE).exists() or any(r.glob("calib/camera_pose_tower_*.json")), "Tower pose file for --camera-pose"))
    out.append((all((r / "data/galleries/body_1215" / (n + ".npz")).exists() for n in ("DQK", "HNHL", "KR")), "body galleries DQK / HNHL / KR"))
    out.append(((r / "data/models/yolov8s.pt").exists(), "door person detector yolov8s.pt"))
    out.append(((r / "data/public/models/adaface_ir50_wf4m.onnx").exists(), "AdaFace IR50 weights (else the face recipe falls back to buffalo_s)"))
    return out


class Handle:
    def __init__(self, popen, log, persistent, t0, cmd=""):
        self.p, self.log, self.persistent, self.t0, self.cmd = popen, log, persistent, t0, cmd

    def rc(self):
        return self.p.poll()

    def alive_s(self):
        return time.time() - self.t0


class Runner:
    """One step = one subprocess in a PowerShell (key-press tools in their OWN console window, the rest hidden). Auto-run chains the steps of a task."""

    def __init__(self, root=".", spawn=None, now=time.time):
        self.root, self.now = Path(root).resolve(), now
        self.h = {}                  # (task id, step index) -> Handle
        self.manual = set()          # confirmed manual steps
        self.auto = None             # dict(task, idx, gate_t0, held, msg)
        self.reported = set()        # (task, step) whose end was already reported
        self.done_tasks = []         # tasks whose auto-run finished all steps (the UI turns these into a task_done record for review)
        self._spawn = spawn or self._popen
        self.tower = None            # URL of the Tower stream, found on first use

    # ---- start / stop ------------------------------------------------------------------------------------------------------------------------------
    def _popen(self, cmd, log, console):
        Path(self.root / log).parent.mkdir(parents=True, exist_ok=True)
        wrapped = "& { %s } 2>&1 | Tee-Object -FilePath '%s'; exit $LASTEXITCODE" % (cmd, log.replace("/", "\\"))
        args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", wrapped]
        flags = (CREATE_NEW_CONSOLE if console else CREATE_NO_WINDOW) if os.name == "nt" else 0
        return subprocess.Popen(args, cwd=str(self.root), env=child_env(), creationflags=flags, stdin=None if console else subprocess.DEVNULL,
                                stdout=None if console else subprocess.DEVNULL, stderr=None if console else subprocess.DEVNULL)

    def tower_url(self):
        if self.tower is None:
            self.tower = find_tower() or LOCAL_TOWER
        return self.tower

    def launch(self, tid, k, step, cmd, volts, link_ok):
        """Start one step; returns a message. A persistent step (relay) that is alive is reused."""
        key = (tid, k)
        self.reported.discard(key)       # a retry must be reported (step_done) when it ends too
        old = self.h.get(key)
        if old is not None and old.rc() is None:
            return "already running (K stops it)"
        why = refuse(cmd, volts, link_ok)
        if why:
            return why
        if "{tower}" in cmd or "relay" in step.label.lower():
            if self.tower is None or self.tower == LOCAL_TOWER:         # look again: the Tower may have come up since
                self.tower = None
            url = self.tower_url()
            if "relay" in step.label.lower() and url != LOCAL_TOWER:
                self.h[key] = Handle(_Done(), "", False, self.now())
                return "no relay needed: the Tower serves MJPEG itself at %s" % url
            cmd = cmd.replace("{tower}", url)
        cmd = fresh_out_dir(cmd, self.root)
        persistent = "relay" in step.label.lower()
        if persistent:                                               # one relay for the whole session, whichever task started it
            for k2, h in self.h.items():
                if k2 != VIEW and h.persistent and h.rc() is None:       # not the second window's handle (also persistent)
                    self.h[key] = h
                    return "relay already running"
        if (step.win == "B" or is_motion(cmd)) and "run_view" not in cmd:      # every camera / moving step gets the second window (read-only), once per session
            v = self.h.get(VIEW)
            if v is None or v.rc() is not None:
                self.h[VIEW] = Handle(self._spawn("python -m tools.run_view --ip auto", LOGDIR + "/run_view.log", False), LOGDIR + "/run_view.log", True, self.now())
        log = "%s/%s_%d.log" % (LOGDIR, tid, k + 1)
        self.h[key] = Handle(self._spawn(cmd, log, step.win == "B"), log, persistent, self.now(), cmd)
        return "started (log %s)" % log

    def ready(self, tid, k):
        """False while a door monitor is still loading its models (about 12 s: it writes <out-dir>/session.json when it starts recording)."""
        import re
        h = self.h.get((tid, k))
        m = re.search(r"--out-dir (\S+)", h.cmd) if h is not None else None
        if h is None or h.rc() is not None or "monitor_door" not in h.cmd or not m:
            return True
        return (self.root / m.group(1) / "session.json").exists()

    def close(self):
        """Quit: stop the second window this runner started (steps are left alone: K stops them one by one)."""
        v = self.h.get(VIEW)
        if v is not None and v.rc() is None and os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(v.p.pid), "/T", "/F"], capture_output=True)

    def stop(self, tid, k):
        """Stop only a process this runner started (the handle), with its children."""
        h = self.h.get((tid, k))
        if h is None or h.rc() is not None:
            return "nothing of ours is running"
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(h.p.pid), "/T", "/F"], capture_output=True)
        else:
            h.p.terminate()
        return "stopped"

    # ---- status -----------------------------------------------------------------------------------------------------------------------------------
    def status(self, tid, k, step):
        """(state, text): idle / running / ok / fail / manual / gate."""
        if not step.cmd:
            return ("ok", "confirmed") if (tid, k) in self.manual else ("manual", "confirm with V")
        h = self.h.get((tid, k))
        a = self.auto
        if h is None:
            if a and a["task"] == tid and a["idx"] == k and a.get("gate_t0") is not None:
                return "gate", "starts in %.0f s (W holds, L now)" % max(0.0, GATE_S - (self.now() - a["gate_t0"]))
            return "idle", ""
        rc = h.rc()
        if rc is None:
            return "running", "%.0f s%s" % (h.alive_s(), " (stays up)" if h.persistent else "")
        return ("ok", "exit 0") if rc == 0 else ("fail", "exit %d" % rc)

    def pop_finished(self):
        """Steps whose process ended since the last call: [(task, step, rc, log)]."""
        out = []
        for key, h in self.h.items():
            if key not in self.reported and h.rc() is not None:
                self.reported.add(key)
                out.append((key[0], key[1], h.rc(), h.log))
        return out

    def tail(self, tid, k, n=1):
        h = self.h.get((tid, k))
        if h is None:
            return ""
        try:
            raw = (self.root / h.log).read_bytes()                       # Tee-Object writes UTF-16 on Windows PowerShell 5.1
            txt = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-16-le" if b"\x00" in raw[:200] else "utf-8", errors="replace")
            lines = [ln.strip("\ufeff\x00 ") for ln in txt.splitlines() if ln.strip("\ufeff\x00 ")]
            return " | ".join(lines[-n:])[-140:]
        except OSError:
            return ""

    def confirm(self, tid, k):
        self.manual.add((tid, k))

    # ---- auto-run of a task ------------------------------------------------------------------------------------------------------------------------
    def start_auto(self, tid, first=0):
        self.auto = dict(task=tid, idx=first, gate_t0=None, held=False, msg="auto-run started")

    def hold(self):
        if self.auto:
            self.auto["held"] = not self.auto["held"]
            self.auto["gate_t0"] = None

    def tick(self, tasks, pose, volts, link_ok):
        """Called every UI frame. Advances the auto-run; returns a message or ''."""
        a = self.auto
        if not a:
            return ""
        task = next(t for t in tasks if t.id == a["task"])
        if a["idx"] >= len(task.steps):
            self.auto = None
            self.done_tasks.append(task.id)
            return "task %s: all steps finished, recorded for review (Claude judges pass / fail from the log)" % task.id.upper()
        if a["held"]:
            return "auto-run HELD (W resumes)"
        k, step = a["idx"], task.steps[a["idx"]]
        state, _ = self.status(task.id, k, step)
        if not step.cmd:                                              # manual step: wait for V
            if state == "ok":
                a["idx"] += 1
            return "step %d is manual: do it, then press V" % (k + 1)
        if state in ("idle", "gate"):
            cmd = step.cmd.replace("{pose}", pose or "")
            if "{pose}" in step.cmd and pose is None:
                self.auto = None
                return "auto-run stopped: no Tower pose file: run task 1 (sentry_ui key T) or copy one to calib/"
            if (step.proto or step.win == "B" or is_motion(cmd)) and "relay" not in step.label.lower():
                if a["gate_t0"] is None:
                    a["gate_t0"] = self.now()
                if self.now() - a["gate_t0"] < GATE_S:
                    return "step %d starts in %.0f s: get in position (W holds, L starts now)" % (k + 1, GATE_S - (self.now() - a["gate_t0"]))
            m = self.launch(task.id, k, step, cmd, volts, link_ok)
            a["gate_t0"] = None
            if m.startswith("refused"):
                self.auto = None
                return "auto-run stopped: " + m
            return "step %d %s" % (k + 1, m)
        h = self.h[(task.id, k)]
        if state == "running" and h.persistent and h.alive_s() >= 3:
            a["idx"] += 1
        elif state == "ok":
            a["idx"] += 1
        elif state == "fail":
            self.auto = None
            return "step %d FAILED (%s): see %s; L retries it, N notes it" % (k + 1, self.status(task.id, k, step)[1], h.log)
        return "step %d running" % (k + 1)
