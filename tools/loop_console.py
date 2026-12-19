"""Operator console for the full loop (2026-12-19, DQK): find door + place Tower -> Tower decides who enters -> Sentry chases the rejected person
-> the chase ends on a 30 s lost target, the time cap, STOP or R1 release.

One window, you are the observer. It starts each stage as a hidden child process (only these are ever stopped from here), shows what the Tower decided,
what the Sentry is doing, tells you the next action, and records everything under data/session_1219/loop_<time>/ (private: faces, never commit):
  events.jsonl (every console event), notes.jsonl (your notes), door/ (Tower watch: entries.jsonl, exit_events.jsonl, raw.avi), pursuit/ (chase run),
  deploy/ (stage 1), *.log (child output), loop_summary.json (written by Finish, with a to-fix list for home).
The console never arms the e-stop and never holds R1: DQK arms (Start 1.5 s) and holds R1 on the gamepad, as always. `--no-estop` is never used.

  python -m tools.loop_console                # real run
  python -m tools.loop_console --dry-run      # harmless stand-in processes, to learn the window (nothing touches the robot or the Tower)

Limits (see sentry/app/door_empty.py): "the intruder left" = no person detected at the door for 2.5 s after the intruder decision; identity-free,
so a second person who stays in the Tower's view masks it (the chase then ends on --lost-end-s 30). Person names come from the whitelist ids (P01 DQK, P02 HNHL).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
from tools import loop_setup as setup                     # which registrations exist and which one is used (Tower tilt, door view, door range, faces, gallery)
POSE = "calib/camera_pose_tower_1219_1.json"              # fallback = the demo registration; the window rescans and uses the newest
GALLERIES, WHITELIST, HANDSHAKE, NAMES = setup.GALLERIES, setup.WHITELIST, setup.HANDSHAKE_DEMO, setup.NAMES
NO_WINDOW = 0x08000000
EXIT_EMPTY_S = 2.5
LOST_END_S = 30.0
DOOR_LIMIT_M = 0.8            # forward progress cap for the chase: the Sentry parks 2.25 m+ from the door, so it stays >= 1.4 m inside the room (DQK 2026-12-19: do not chase near the door)


# ---------------------------------------------------------------- pure logic (tested in tests/test_loop_console.py)
def decision_line(row):
    """(kind, text) for one entries.jsonl row, or None for rows that are not decisions (interrupted entries)."""
    d = row.get("decision")
    scores = row.get("decision_entry_scores") or {}
    best = max(scores.values()) if scores else None
    best_txt = "" if best is None else " (best match %.2f)" % best
    if d == "authorized":
        who = NAMES.get(row.get("authorized_id"), row.get("authorized_id") or "?")
        return "ok", "AUTHORIZED: %s%s" % (who, best_txt)
    if d == "queued":
        return "alert", "REJECTED, intruder%s" % best_txt
    if d == "unresolved":
        return "dim", "no decision (not enough clear face)"
    return None


def instruction(f):
    """The next action for the operator. f: dict(stage1 none|running|ok|failed, skip1 bool, watch bool, chase off|loading|ready|running|ended|failed,
    authorized bool, intruder bool, left bool). Returns (colour, text), colour in info|go|alert|bad|done."""
    if f["chase"] == "failed":
        return "bad", "The chase process stopped before it ran (see the Sentry log). Note it, press Stop everything, fix, start again from [2]."
    if f["chase"] == "ended":
        return "done", "The chase ended (reason in the Sentry log). Add notes, then Finish to save the record."
    if f["chase"] == "running":
        return "alert", "CHASING. DQK: keep R1 held. The Sentry ends the chase after 30 s without finding the target, and never drives more than 0.8 m forward (it stays away from the door). Release R1 to stop."
    if f["intruder"] and f["chase"] == "ready":
        return "alert", "INTRUDER REJECTED. DQK: HOLD R1 NOW. The chase starts the moment R1 is held. The intruder runs away from the Sentry."
    if f["chase"] == "ready":
        if f["authorized"]:
            return "go", "Authorized person is in. Now the intruder enters the door and stops at the door line."
        return "go", "READY. First the authorized person (HNHL) enters and stands at the door line; then the intruder (KR)."
    if f["chase"] == "loading" or (f["watch"] and f["chase"] == "off"):
        return "info", "Loading the models (30-60 s). Wait for READY."
    if f["stage1"] == "failed":
        return "bad", "Stage 1 failed: %s. Note it. Retry [1], or tick 'Tower already placed' and go to [2]." % f.get("why", "see stage1.log")
    if f["stage1"] == "running":
        return "info", "FIND DOOR is running. DQK: arm the e-stop, hold R1. Place the Tower on the beep (0.25 m in front of the Sentry). Release R1 at STANDBY."
    if f["stage1"] == "ok" or f["skip1"]:
        return "go", "Stage 1 done. Press [2]: Tower watch + chase load. The Sentry stays where it stopped."
    return "info", "PREPARE: Sentry 2-3 m from the door, facing it, floor clear; Tower in front of it. Then press [1]."


def tower_readout(text):
    """(colour, text) for the Tower placement from the last 'TOWER r=.. b=.. window .. IN|OUT' / 'PLACE THE TOWER .. (now: ..)' line of the stage 1 log, or None."""
    for l in reversed(text.splitlines()[-200:]):
        if l.startswith("TOWER r="):
            ok = l.rstrip().endswith("IN")
            return ("#1f9d3a" if ok else "#d9822b"), l.replace("TOWER ", "Tower marker: ", 1) + ("  -> hold it still" if ok else "  -> move it into the window")
        if l.startswith("PLACE THE TOWER") and "(now: None)" in l:
            return "#e03030", "Tower marker NOT SEEN by the Sentry: back marker toward the Sentry, 0.15-0.40 m in front"
        if l.startswith("PLACE THE TOWER"):
            return "#d9822b", l[:140]
    return None


def view_readout(text):
    """Last 'TOWERVIEW inliers=N need=M door_in_view=YES|NO' line of the stage 1 log as a short sentence, or ''."""
    for l in reversed(text.splitlines()[-200:]):
        if l.startswith("TOWERVIEW"):
            return "Tower camera: " + l.replace("TOWERVIEW ", "").replace("door_in_view=", "door seen: ")
    return ""


def why_failed(text):
    """Reason line of a failed stage from its log: the ENDED / ABORT / 'did not reach' line, else the last non-empty line."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    for key in ("did not reach STANDBY", "ENDED:", "ABORT", "Traceback", "no ESP32", "cannot"):
        for l in reversed(lines):
            if key in l:
                return l[:260]
    return lines[-1][:260] if lines else "(no output)"


def classify_chase_line(text):
    """Chase state from its log text: ready | running | ended (with the reason) | None."""
    if "ENDED:" in text:
        return "ended", text.split("ENDED:", 1)[1].split("|", 1)[0].strip()
    if "R1 held: pursuing" in text:
        return "running", ""
    if "WAITING FOR GO" in text or "ARM the e-stop" in text:
        return "ready", ""
    return None, ""


def fresh_rows(path, offset):
    """New complete JSON lines of a growing file since byte `offset`: (rows, new_offset). Missing file: ([], offset)."""
    p = Path(path)
    if not p.exists():
        return [], offset
    with p.open("rb") as fh:
        fh.seek(offset)
        data = fh.read()
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset
    rows = []
    for line in data[:end + 1].splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows, offset + end + 1


def r1_state(text):
    """Sentry e-stop state from the poll command's output: 'LATCH' or 'GO', then the age in seconds of the ESTOP_ALIVE heartbeat.
    -> 'noestop' (estop.py not running / heartbeat stale), 'wait' (latch present: not armed, or R1 not held), 'ready' (armed and R1 held)."""
    parts = text.split()
    try:
        age = int(parts[1])
    except (IndexError, ValueError):
        return "noestop"
    if age > 3 or age < -3:
        return "noestop"
    return "ready" if parts[0] == "GO" else "wait"


R1_CMD = ("if [ -e /home/jetbot/sentry/ESTOP ]; then echo LATCH; else echo GO; fi; "
          "echo $(( $(date +%s) - $(stat -c %Y /home/jetbot/sentry/ESTOP_ALIVE 2>/dev/null || echo 0) ))")
R1_TEXT = dict(noestop=("#999999", "E-STOP not running on the Sentry (start estop on the gamepad host)"),
               wait=("#e03030", "R1 NOT READY: hold Start 1.5 s to arm, then hold R1"),
               ready=("#1f9d3a", "R1 READY: armed and held, the Sentry may move"),
               unknown=("#bbbbbb", "R1: no link to the Sentry yet"))


class R1Watch:
    """Polls the Sentry's e-stop latch over its own SSH session (about 1.5 per second). Read-only: never arms, never touches motors."""

    def __init__(self, ip, on_change):
        import threading
        self.ip, self.state, self.on_change, self.stop = ip, "unknown", on_change, threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        from tools import jetbot_ssh
        ssh = None
        while not self.stop.is_set():
            try:
                if ssh is None:
                    ssh = jetbot_ssh.connect(self.ip, "jetbot", jetbot_ssh.password(None), timeout=8)
                new = r1_state(jetbot_ssh.run(ssh, R1_CMD, timeout=5))
            except Exception:
                new, ssh = "unknown", None
            if new != self.state:
                self.state = new
                self.on_change(new)
            self.stop.wait(0.7)


class SentryView:
    """The Sentry's video for the window, from its own PUB/SUB subscription, only while no tool is using the link heavily
    (stage 1 and the wait for R1); once the chase runs, pursue_live writes the same preview file itself."""

    def __init__(self, ip, path):
        import threading
        self.ip, self.path, self.stop = ip, path, threading.Event()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        from sentry.app.preview import PreviewWriter
        from sentry.net.zmq_rx import ZMQReceiver
        w = PreviewWriter(self.path, every_s=0.4)
        try:
            rx = ZMQReceiver(ip=self.ip)
            rx.start()
            while not self.stop.is_set():
                f = rx.read(timeout=0.5)
                if f is not None:
                    w.maybe(f.frame_bgr)
            rx.close()
        except Exception:
            pass


def todo_list(state):
    """What to check at home, from the facts of the run."""
    todo = []
    if state["stage1"] == "failed":
        todo.append("stage 1 (find door / place Tower) failed: see deploy/ and stage1.log")
    if not state["authorized"]:
        todo.append("no AUTHORIZED decision was seen: check door/entries.jsonl and raw.avi (was the authorized person at the door line?)")
    if not state["intruder"]:
        todo.append("no intruder REJECTED decision was seen: the chase could not be started from the Tower decision")
    if state["chase"] in ("off", "loading", "ready", "failed"):
        todo.append("the chase never ran (state %s): see chase.log" % state["chase"])
    if state["chase"] == "ended":
        todo.append("read the chase end reason in chase.log / pursuit/ and check on the Sentry frames whether KR was chased (not HNHL) and whether the 0.8 m door limit cut the approach (rows with door_limit)")
    return todo


# ---------------------------------------------------------------- processes
class Proc:
    """One child process with its own log. Only handles created here are ever stopped."""

    def __init__(self, name, cmd, log, env):
        self.name, self.cmd, self.logpath, self.env = name, cmd, Path(log), env
        self.p = None

    def start(self):
        self.logpath.parent.mkdir(parents=True, exist_ok=True)
        with open(self.logpath, "w", encoding="utf-8") as fh:
            self.p = subprocess.Popen(self.cmd, cwd=str(ROOT), env=self.env, stdout=fh, stderr=subprocess.STDOUT, creationflags=NO_WINDOW if os.name == "nt" else 0)
        return self.p.pid

    def alive(self):
        return self.p is not None and self.p.poll() is None

    def code(self):
        return None if self.p is None else self.p.poll()

    def text(self):
        try:
            return self.logpath.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    def stop(self):
        if self.alive():
            if os.name == "nt":                                              # the whole tree (session_run -> deploy_live), only what this console started
                subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True)
            else:
                self.p.terminate()
            try:
                self.p.wait(3)
            except subprocess.TimeoutExpired:
                self.p.kill()


DRY = {
    "stage1": "import time,json,sys;d=sys.argv[1];print('find door...',flush=True);time.sleep(6);print('STANDBY',flush=True);"
              "import pathlib;p=pathlib.Path(d)/'dry_a_1';p.mkdir(parents=True,exist_ok=True);(p/'summary.json').write_text(json.dumps({'success':True}))",
    "watch": "import time,json,sys,os;d=sys.argv[1];stop=sys.argv[2];os.makedirs(d,exist_ok=True);f=open(d+'/entries.jsonl','a');g=open(d+'/exit_events.jsonl','a')\n"
             "time.sleep(10);f.write(json.dumps({'decision':'authorized','authorized_id':'P02','decision_entry_scores':{'P02':0.71,'P01':0.2}})+'\\n');f.flush()\n"
             "time.sleep(10);f.write(json.dumps({'decision':'queued','decision_entry_scores':{'P02':0.22,'P01':0.25}})+'\\n');f.flush()\n"
             "time.sleep(25);open(stop,'w').write('x');g.write(json.dumps({'event':'intruder_left'})+'\\n');g.flush();time.sleep(60)",
    "chase": "import time,os,sys;stop=sys.argv[1];time.sleep(4);print('start checks passed',flush=True);print('ARM the e-stop (hold Start 1.5 s) and HOLD R1 within 60 s.',flush=True)\n"
             "time.sleep(18);print('R1 held: pursuing for up to 120 s (q = stop)',flush=True)\n"
             "while not os.path.exists(stop): time.sleep(0.2)\n"
             "print('ENDED: stop file (Tower saw the target leave, or operator STOP) | {}',flush=True)",
}


def child_env():
    from tools.session_runner import child_env as env      # PYTHONPATH, UTF-8, JETBOT_PASSWORD (image default or the environment's); never written anywhere
    return env()


class Loop:
    """All state of one run. No Tk in here, so the logic can be exercised without a display."""

    def __init__(self, dry, ip, tower, target, seconds, skip1=False):
        self.dry, self.ip, self.tower, self.target, self.seconds, self.skip1 = dry, ip, tower, target, seconds, skip1
        self.pose, self.handshake = POSE, HANDSHAKE
        self.dir = ROOT / "data/session_1219" / time.strftime("loop_%H%M%S")
        self.dir.mkdir(parents=True, exist_ok=False)
        self.tower_jpg, self.sentry_jpg = self.dir / "tower_preview.jpg", self.dir / "sentry_preview.jpg"
        self.r1 = "unknown"
        self.stop_file = self.dir / "stop.flag"                  # ends the chase (pursue_live --stop-file); also written by the Tower when the intruder left
        self.go_file = self.dir / "go.flag"                      # written when the Tower rejects the intruder: only then the chase starts (waits for R1)
        self.quit_file = self.dir / "quit.flag"                  # ends the Tower watch cleanly so raw.avi is finalised
        self.procs = {}
        self.t0 = time.time()
        self.f = dict(why="", stage1="none", skip1=skip1, watch=False, chase="off", authorized=False, intruder=False, left=False)
        self.decisions = []
        self.off = {"entries": 0, "exit": 0}
        self.chase_reason = ""
        self.env = child_env()
        self.log_event("console", "run folder %s dry=%s" % (self.dir.name, dry))

    # -- recording
    def log_event(self, kind, text):
        row = dict(wall=time.time(), t=round(time.time() - self.t0, 1), kind=kind, text=text)
        with (self.dir / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        return row

    def add_note(self, text, tag="note"):
        step = instruction(self.f)[1][:60]
        with (self.dir / "notes.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(wall=time.time(), t=round(time.time() - self.t0, 1), tag=tag, text=text, state=dict(self.f), screen=step)) + "\n")
        self.log_event("note", "[%s] %s" % (tag, text))

    # -- actions
    def start_stage1(self):
        if "stage1" in self.procs and self.procs["stage1"].alive():
            return
        out = self.dir / "deploy"
        if self.dry:
            cmd = [PY, "-c", DRY["stage1"], str(out)]
        else:
            # deploy_live directly, with NO --camera-pose: that switches the obstacle stop off for stage 1 (DQK, 2026-12-19: it false-stopped on the
            # reflective floor at 0.3 m with a clear floor; the floor is cleared by hand and R1 is the stop). The chase keeps its own obstacle layer.
            cmd = [PY, "-X", "utf8", "-u", "-m", "tools.deploy_live", "--label", "loop_1219_a", "--find-door",
                   "--handshake", self.handshake, "--handshake-from-robot", "--tower-place", "--wait", "120", "--aim-deg", "-7", "--tower-range", "0.15", "0.40", "--preview-esp", str(self.tower_jpg), "--out", str(out)]   # window widened from 0.20-0.30 (DQK 2026-12-19: the Tower read 0.31-0.32 m)
            if self.ip and self.ip != "auto":
                cmd += ["--ip", self.ip]
            host = (self.tower or "").split("//")[-1].split(":")[0].split("/")[0]       # auto-discovery of the Tower fails on the hotspot: pass its address
            if host:
                cmd += ["--esp-ip", host]
        self.procs["stage1"] = Proc("stage1", cmd, self.dir / "stage1.log", self.env)
        self.log_event("cmd", " ".join(cmd) if not self.dry else "dry stage1")
        self.f["stage1"] = "running"
        self.log_event("start", "stage 1 find-door pid %d" % self.procs["stage1"].start())

    def start_watch_and_chase(self):
        if self.f["watch"]:
            return
        if self.stop_file.exists():
            self.stop_file.unlink()
        door = self.dir / "door"
        if self.dry:
            wcmd = [PY, "-c", DRY["watch"], str(door), str(self.stop_file)]
            ccmd = [PY, "-c", DRY["chase"], str(self.stop_file)]
        else:
            wcmd = [PY, "-m", "tools.monitor_door", "--url", self.tower, "--whitelist", WHITELIST, "--out-dir", str(door), "--seconds", "1500",
                    "--save-raw", "--diagnostics", "--save-overlay", "--face-model", "adaface_ir50", "--synthetic-enrol", "--decision-frames", "6",
                    "--inference-hz", "10", "--quit-file", str(self.quit_file),
                    "--preview-jpg", str(self.tower_jpg)]
            ccmd = [PY, "-m", "tools.pursue_live", "--ip", self.ip or "auto", "--label", "loop_chase", "--camera-pose", self.pose, "--out", str(self.dir / "pursuit"),
                    "--seconds", str(self.seconds), "--wait", "600", "--door-limit-m", str(DOOR_LIMIT_M), "--search", "--lost-end-s", str(LOST_END_S), "--tower-avoid",
                    "--reid-similarity", "0.65", "--jump-gate", "--probe-top", "0.45", "--relative-score",
                    "--enrolled-dir", GALLERIES, "--enrolled-target", self.target, "--stop-file", str(self.stop_file), "--go-file", str(self.go_file),
                    "--preview-jpg", str(self.sentry_jpg)]
        self.procs["watch"] = Proc("watch", wcmd, self.dir / "watch.log", self.env)
        self.log_event("cmd", " ".join(wcmd) if not self.dry else "dry watch")
        self.log_event("cmd", " ".join(ccmd) if not self.dry else "dry chase")
        self.procs["chase"] = Proc("chase", ccmd, self.dir / "chase.log", self.env)
        self.log_event("start", "Tower watch pid %d" % self.procs["watch"].start())
        self.log_event("start", "chase (waiting for R1) pid %d" % self.procs["chase"].start())
        self.f["watch"], self.f["chase"] = True, "loading"

    def stop_everything(self):
        self.stop_file.write_text("operator stop", encoding="utf-8")        # the chase ends cleanly on this, like key q
        self.quit_file.write_text("operator stop", encoding="utf-8")
        self.log_event("stop", "stop + quit files written by the operator")
        s1 = self.procs.get("stage1")
        if s1 is not None and s1.alive():                                    # stage 1 has no clean-stop input; the robot's own watchdog stops the motors within 0.3 s
            s1.stop()
            self.f["stage1"] = "failed"
            self.log_event("stop", "terminated stage1")

    def kill_leftovers(self):
        """After a grace period: terminate what ignored the clean stop (the log says which)."""
        for name, pr in self.procs.items():
            if pr.alive():
                pr.stop()
                self.log_event("stop", "terminated %s (did not stop cleanly)" % name)

    # -- polling (called every 500 ms by the window; returns the list of new (kind, text) lines to show and beep flags)
    def poll(self):
        out, beeps = [], []
        s1 = self.procs.get("stage1")
        if s1 is not None and self.f["stage1"] == "running" and not s1.alive():
            ok = any(_success(p) for p in (self.dir / "deploy").glob("*/summary.json"))
            self.f["stage1"] = "ok" if ok else "failed"
            out.append(("events", "info" if ok else "alert", "stage 1 %s (exit %s)" % ("finished OK" if ok else "FAILED", s1.code())))
            self.f["why"] = "" if ok else why_failed(s1.text())
            out.append(("events", "info", "stage 1 log: " + self.f["why"])) if not ok else None
            self.log_event("stage1", "%s %s" % (self.f["stage1"], self.f["why"]))
            beeps.append("ok" if ok else "bad")
        rows, self.off["entries"] = fresh_rows(self.dir / "door/entries.jsonl", self.off["entries"])
        for r in rows:
            line = decision_line(r)
            if line is None:
                continue
            self.decisions.append(dict(wall=time.time(), kind=line[0], text=line[1]))
            out.append(("door", line[0], line[1]))
            self.log_event("door", line[1])
            if line[0] == "ok" and not self.f["authorized"]:
                self.f["authorized"] = True
            if line[0] == "alert" and not self.f["intruder"]:
                self.f["intruder"] = True
                self.go_file.write_text("intruder rejected", encoding="utf-8")
                self.log_event("go", "go.flag written: the chase may start (R1)")
                beeps.append("alert")
        rows, self.off["exit"] = fresh_rows(self.dir / "door/exit_events.jsonl", self.off["exit"])
        for r in rows:
            if r.get("event") == "intruder_left" and not self.f["left"]:
                self.f["left"] = True
                out.append(("events", "alert", "TOWER: no person at the door for %.1f s after the intruder: LEFT" % r.get("empty_s", EXIT_EMPTY_S)))
                self.log_event("door", "intruder left (empty door)")
                beeps.append("left")
        ch = self.procs.get("chase")
        if ch is not None and self.f["chase"] in ("loading", "ready", "running"):
            state, reason = classify_chase_line(ch.text())
            if state and state != self.f["chase"] and _order(state) > _order(self.f["chase"]):
                self.f["chase"] = state
                self.chase_reason = reason
                out.append(("events", "info", "chase: %s %s" % (state, reason)))
                self.log_event("chase", "%s %s" % (state, reason))
                if state == "ready":
                    beeps.append("ok")
            elif not ch.alive():
                last = ([l for l in ch.text().splitlines() if l.strip()] or ["(no output)"])[-1][:120]
                if self.f["chase"] == "running":
                    self.f["chase"], self.chase_reason = "ended", "process exited: " + last
                else:
                    self.f["chase"] = "failed"
                    beeps.append("bad")
                out.append(("events", "alert", "chase process ended (%s): %s" % (self.f["chase"], last)))
                self.log_event("chase", "%s: %s" % (self.f["chase"], last))
        return out, beeps

    def tail(self, name, n=8):
        pr = self.procs.get(name)
        return [] if pr is None else [l for l in pr.text().splitlines() if l.strip()][-n:]

    def finish(self):
        summary = dict(run=self.dir.name, dry=self.dry, duration_s=round(time.time() - self.t0, 1), state=self.f, chase_reason=self.chase_reason,
                       target=self.target, decisions=self.decisions, todo_at_home=todo_list(self.f),
                       notes=sum(1 for _ in (self.dir / "notes.jsonl").open(encoding="utf-8")) if (self.dir / "notes.jsonl").exists() else 0)
        (self.dir / "loop_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        self.log_event("finish", "summary written")
        return summary


_RANK = {"off": 0, "loading": 1, "ready": 2, "running": 3, "ended": 4}


def _order(state):
    return _RANK.get(state, 0)


def _success(path):
    try:
        return bool(json.loads(Path(path).read_text(encoding="utf-8")).get("success"))
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- window
PAGE = "#f3f4f6"                                                          # window background (restyle 2026-12-19)
COLORS = dict(info="#dfe9f5", go="#d5f0d5", alert="#ffd9d0", bad="#ff9d9d", done="#e5e5e5", ok="#1b7f1b", dim="#888888")


def beep(kind):
    try:
        import winsound
        tone = dict(ok=(880, 200), alert=(1200, 600), left=(660, 500), bad=(300, 700)).get(kind, (880, 200))
        winsound.Beep(*tone)
    except Exception:
        pass


def run_window(a):
    import threading
    import tkinter as tk
    from tkinter import scrolledtext
    tower = a.tower
    loop = Loop(a.dry_run, a.ip, tower, a.target, a.seconds)
    root = tk.Tk()
    root.title("Sentry full loop: operator console" + ("  [DRY RUN]" if a.dry_run else ""))
    root.geometry("1000x1010+150+0")
    root.configure(bg=PAGE)
    for pat in ("Frame", "Label", "Checkbutton"):                          # flat page background for every widget made below
        root.option_add("*%s.Background" % pat, PAGE)
    root.option_add("*Label.Foreground", "#374151")
    banner = tk.Label(root, text="", font=("Segoe UI", 18, "bold"), wraplength=960, justify="left", padx=16, pady=14, anchor="w")
    banner.pack(fill="x", padx=10, pady=(10, 4))
    chips = tk.Frame(root)
    chips.pack(fill="x", padx=8)
    chip = {}
    for key, label in (("stage1", "1 Find door"), ("watch", "2 Tower watch"), ("chase", "3 Chase")):
        chip[key] = tk.Label(chips, text=label, font=("Segoe UI", 11, "bold"), width=24, relief="flat", bd=0, pady=6)
        chip[key].pack(side="left", padx=4, pady=6)
    r1chip = tk.Label(root, text="", font=("Segoe UI", 13, "bold"), fg="white", pady=7)
    r1chip.pack(fill="x", padx=12, pady=2)
    tchip = tk.Label(root, text="", font=("Segoe UI", 11, "bold"), fg="white", pady=5)
    vids = tk.Frame(root)
    vids.pack(fill="x", padx=8)
    vid = {}
    for key, title in (("tower", "Tower (door)"), ("sentry", "Sentry (robot camera)")):
        fr = tk.Frame(vids)
        fr.pack(side="left", expand=True, padx=4)
        tk.Label(fr, text=title, font=("Segoe UI", 10, "bold"), fg="#6b7280").pack(pady=(4, 2))
        vid[key] = tk.Label(fr, text="(no video yet)", width=44, height=12, bg="#111827", fg="#9ca3af")
        vid[key].pack()
    cfg = tk.Frame(root)
    cfg.pack(fill="x", padx=8, pady=2)
    ip_v, tw_v, tg_v, skip_v = tk.StringVar(value=a.ip), tk.StringVar(value=tower or ("(searching...)" if not a.dry_run else "dry")), tk.StringVar(value=a.target), tk.IntVar(value=0)
    for text, var, w in (("Sentry IP", ip_v, 16), ("Tower URL", tw_v, 34), ("Chase target", tg_v, 8)):
        tk.Label(cfg, text=text).pack(side="left")
        tk.Entry(cfg, textvariable=var, width=w, relief="flat", bg="white", highlightthickness=1, highlightbackground="#d1d5db", highlightcolor="#2563eb").pack(side="left", padx=(4, 12), ipady=3)
    tk.Checkbutton(cfg, text="Tower already placed (skip 1)", variable=skip_v).pack(side="left")

    card = tk.Frame(root, bg="white", highlightthickness=1, highlightbackground="#d1d5db")
    card.pack(fill="x", padx=10, pady=(4, 2))
    tk.Label(card, text="SETUP: registrations the loop uses (DEMO = the ones that exist today)", font=("Segoe UI", 9, "bold"), fg="#6b7280", bg="white").grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=(4, 0))
    srow = {}
    for r, key in enumerate(("tilt", "door_view", "entrance", "faces", "gallery", "battery"), start=1):
        srow[key] = tk.Label(card, text="", font=("Segoe UI", 10), bg="white", anchor="w", justify="left")
        srow[key].grid(row=r, column=0, sticky="w", padx=8)
    card.columnconfigure(0, weight=1)
    sbar = tk.Frame(card, bg="white")
    sbar.grid(row=1, column=1, rowspan=6, sticky="ne", padx=8, pady=4)

    def rescan():
        items, chosen = setup.scan(ROOT, tg_v.get().strip() or "KR")
        loop.pose, loop.handshake = chosen["pose"] or POSE, chosen["handshake"]
        for it in items:
            srow[it["key"]].config(text="%s  %s: %s" % ("\u25cf" if it["ok"] else "\u25cb", it["label"], it["detail"]), fg="#166534" if it["ok"] else "#b45309")
        return items

    def battery():
        def work():
            if a.dry_run or not loop.ip or loop.ip == "auto":
                msg, ok = "dry run or no Sentry IP: not checked", False
            else:
                try:
                    out = subprocess.run([PY, "-m", "tools.jetbot_status", loop.ip], cwd=str(ROOT), env=child_env(), capture_output=True, text=True, timeout=40).stdout
                    line = [l for l in out.splitlines() if l.startswith("battery")]
                    msg = line[0].replace("battery   :", "").strip() if line else "no answer from the Sentry"
                    ok = "OK" in msg and "LOW" not in msg and "CRITICAL" not in msg
                except Exception as exc:
                    msg, ok = "check failed: %r" % (exc,), False
            root.after(0, lambda: srow["battery"].config(text="%s  Sentry battery: %s (live tools refuse below 11.4 V)" % ("\u25cf" if ok else "\u25cb", msg), fg="#166534" if ok else "#b45309"))
        srow["battery"].config(text="\u25cb  Sentry battery: checking...", fg="#6b7280")
        threading.Thread(target=work, daemon=True).start()

    reg = {}

    def register(kind):
        if reg.get(kind) is not None and reg[kind].alive():
            put(p_events, "%s registration is already open" % kind, "info")
            return
        if kind == "door_view" and any(p.alive() for p in loop.procs.values()):
            put(p_events, "The Tower serves one stream client: stop stage 1 / the watch first", "bad")
            return
        cmd = setup.tilt_cmd(PY, loop.ip) if kind == "tilt" else setup.sweep_cmd(PY, setup.sweep_name())
        if a.dry_run:
            put(p_events, "dry run: would start " + " ".join(cmd[2:]), "info")
            return
        reg[kind] = Proc("reg_" + kind, cmd, loop.dir / ("register_%s.log" % kind), loop.env)
        loop.log_event("cmd", " ".join(cmd))
        put(p_events, ("Tower tilt: in the new window press T, turn the Tower through its 4 faces" if kind == "tilt" else
                       "Door view: hold the Tower by hand, 25 s sweep around the room, door NOT in view (beeps)") + "; this card updates when it ends", "info")
        reg[kind].start()

    for text, cmd in (("Register Tower tilt", lambda: register("tilt")), ("Register door view", lambda: register("door_view")),
                      ("Re-scan", rescan), ("Check Sentry battery", battery)):
        tk.Button(sbar, text=text, command=cmd, relief="flat", bd=0, bg="#e5e7eb", activebackground="#d1d5db", padx=10, pady=4, cursor="hand2", width=20).pack(pady=1)

    bar = tk.Frame(root)
    bar.pack(fill="x", padx=8, pady=8)

    def mkbtn(text, w, bg, fg="white"):
        return tk.Button(bar, text=text, font=("Segoe UI", 12, "bold"), width=w, bg=bg, fg=fg, relief="flat", bd=0, pady=8, cursor="hand2",
                         activebackground=bg, activeforeground=fg, disabledforeground="#d1d5db")
    b1 = mkbtn("[1] Start find-door", 20, "#1f2937")
    b2 = mkbtn("[2] Start Tower watch + chase", 28, "#1f2937")
    b3 = mkbtn("STOP everything", 16, "#dc2626")
    b4 = mkbtn("Finish + save", 14, "#e5e7eb", "#111827")
    for b in (b1, b2, b3, b4):
        b.pack(side="left", padx=4)
    tk.Label(root, text="R1 (gamepad) is the real stop. This window never arms the e-stop and never holds R1.", fg="#b91c1c", font=("Segoe UI", 9)).pack(anchor="w", padx=12)

    panes = tk.Frame(root)
    panes.pack(fill="both", expand=True, padx=8, pady=4)

    def pane(title, col):
        f = tk.Frame(panes)
        f.grid(row=0, column=col, sticky="nsew", padx=3)
        tk.Label(f, text=title.upper(), font=("Segoe UI", 9, "bold"), fg="#6b7280").pack(anchor="w", pady=(0, 2))
        t = scrolledtext.ScrolledText(f, width=36, height=6, font=("Consolas", 10), state="disabled", relief="flat", bg="white", padx=6, pady=4,
                                      highlightthickness=1, highlightbackground="#d1d5db")
        t.pack(fill="both", expand=True)
        for k, c in COLORS.items():
            t.tag_config(k, foreground=c if k in ("ok", "dim") else "#000000", background=None if k in ("ok", "dim") else c)
        return t
    panes.columnconfigure((0, 1, 2), weight=1)
    panes.rowconfigure(0, weight=1)
    p_door, p_sentry, p_events = pane("Tower decisions", 0), pane("Sentry (chase log)", 1), pane("Events and notes", 2)

    def put(widget, text, tag=""):
        widget.config(state="normal")
        widget.insert("end", time.strftime("%H:%M:%S ") + text + "\n", tag)
        widget.see("end")
        widget.config(state="disabled")

    nb = tk.Frame(root)
    nb.pack(fill="x", padx=8, pady=6)
    note_v = tk.StringVar()
    ent = tk.Entry(nb, textvariable=note_v, font=("Segoe UI", 11), relief="flat", bg="white", highlightthickness=1, highlightbackground="#d1d5db", highlightcolor="#2563eb")
    ent.pack(side="left", fill="x", expand=True, ipady=4)

    def add(tag="note", text=None):
        t = (text if text is not None else note_v.get()).strip()
        if tag == "note" and not t:
            return
        loop.add_note(t or tag, tag)
        put(p_events, "NOTE [%s] %s" % (tag, t or tag), "go")
        note_v.set("")
    ent.bind("<Return>", lambda e: add())
    flat = dict(relief="flat", bd=0, bg="#e5e7eb", activebackground="#d1d5db", padx=10, pady=5, cursor="hand2")
    tk.Button(nb, text="Add note", command=add, **flat).pack(side="left", padx=4)
    for tag in ("problem", "good", "odd"):
        tk.Button(nb, text=tag.upper(), command=lambda t=tag: add(t, "marked: %s" % t), **flat).pack(side="left", padx=2)

    def do1():
        loop.ip, loop.tower, loop.target = ip_v.get().strip() or "auto", tw_v.get().strip(), tg_v.get().strip() or "KR"
        if not any(i["key"] == "entrance" and i["ok"] for i in rescan()):
            put(p_events, "Door range missing (ref_range_m in entrance.json): stage 1 cannot find the door", "bad")
            return
        loop.start_stage1()
        put(p_events, "stage 1 started", "info")

    def do2():
        loop.ip, loop.tower, loop.target = ip_v.get().strip() or "auto", tw_v.get().strip(), tg_v.get().strip() or "KR"
        if not loop.dry and not loop.tower.startswith("http"):
            put(p_events, "Tower URL missing: type http://<ip>:81/stream", "bad")
            return
        bad = [i["label"] for i in rescan() if i["key"] in ("tilt", "faces", "gallery") and not (i["ok"] or "DEMO" in i["detail"])]
        if bad and not loop.dry:
            put(p_events, "Missing registration: " + ", ".join(bad), "bad")
            return
        loop.f["skip1"] = bool(skip_v.get())
        loop.start_watch_and_chase()
        put(p_events, "Tower watch + chase started (chase waits for R1)", "info")

    def do3():
        loop.stop_everything()
        put(p_events, "STOP: stop file written. If the Sentry is still moving: RELEASE R1.", "bad")
        root.after(5000, loop.kill_leftovers)

    def do4():
        if loop.procs.get("chase") is not None and loop.procs["chase"].alive():
            put(p_events, "The chase is still running: press STOP first (or wait for it to end).", "bad")
            return
        loop.stop_everything()                                             # ends the Tower watch cleanly (raw.avi finalised)
        for _ in range(40):
            if not any(p.alive() for p in loop.procs.values()):
                break
            time.sleep(0.25)
        loop.kill_leftovers()
        s = loop.finish()
        put(p_events, "saved %s/loop_summary.json" % loop.dir.name, "go")
        for t in s["todo_at_home"]:
            put(p_events, "TODO: " + t, "alert")

    b1.config(command=do1)
    b2.config(command=do2)
    b3.config(command=do3)
    b4.config(command=do4)

    def tick():
        try:
            tick_body()
        except Exception as exc:                                           # a display glitch must never freeze the console
            put(p_events, "console error: %r (logged)" % (exc,), "bad")
            loop.log_event("console_error", repr(exc))
        root.after(500, tick)

    def tick_body():
        for k, pr in list(reg.items()):                                      # a registration window closed: show the new file
            if pr is not None and not pr.alive():
                reg[k] = None
                rescan()
                put(p_events, "%s registration ended (exit %s): see the Setup card" % (k, pr.code()), "info")
        out, beeps = loop.poll()
        for pane_name, kind, text in out:
            put(p_door if pane_name == "door" else p_events, text, kind)
        for k in beeps:
            threading.Thread(target=beep, args=(k,), daemon=True).start()
        colour, text = instruction(loop.f)
        banner.config(text=text, bg=COLORS[colour])
        st = loop.f
        stage_col = dict(none="#eeeeee", running="#cfe3ff", ok="#bfe8bf", failed="#ff9d9d")
        chip["stage1"].config(bg="#bfe8bf" if st["skip1"] and st["stage1"] == "none" else stage_col[st["stage1"]])
        chip["watch"].config(bg="#bfe8bf" if st["watch"] else "#eeeeee")
        chip["chase"].config(bg=dict(off="#eeeeee", loading="#fff2b3", ready="#bfe8bf", running="#ffb3a6", ended="#dddddd", failed="#ff9d9d")[st["chase"]], text="3 Chase: " + st["chase"])
        b1.config(state="normal" if st["stage1"] in ("none", "failed") and not st["watch"] else "disabled")
        b2.config(state="normal" if (st["stage1"] == "ok" or skip_v.get()) and not st["watch"] else "disabled")
        lines = loop.tail("chase", 9)
        p_sentry.config(state="normal")
        p_sentry.delete("1.0", "end")
        p_sentry.insert("end", "\n".join(l[:70] for l in lines) or "(chase not started)")
        p_sentry.config(state="disabled")

    if not a.dry_run and not tower:
        def scan():
            from tools.session_runner import find_tower
            url = find_tower()
            root.after(0, lambda: tw_v.set(url or ""))
        threading.Thread(target=scan, daemon=True).start()

    def show_r1(state):
        loop.r1 = state
        loop.log_event("r1", state)

    watchers = []
    if not a.dry_run and loop.ip and loop.ip != "auto":
        watchers.append(R1Watch(loop.ip, show_r1))
        watchers.append(SentryView(loop.ip, str(loop.sentry_jpg)))
    imgs = {}

    def refresh_video():
        try:
            from PIL import Image, ImageTk
            if a.dry_run:
                st = "ready" if loop.f["chase"] == "running" else "wait"
                if st != loop.r1:
                    show_r1(st)
            col, txt = R1_TEXT[loop.r1]
            r1chip.config(bg=col, text=txt)
            s1 = loop.procs.get("stage1")
            tr = tower_readout(s1.text()) if (s1 is not None and loop.f["stage1"] == "running") else None
            if tr is None:
                tchip.pack_forget()
            else:
                vr = view_readout(s1.text())
                tchip.config(bg=tr[0], text=tr[1] + (("\n" + vr) if vr else ""))
                tchip.pack(fill="x", padx=8, pady=2, before=vids)
            if loop.f["chase"] == "running":                         # pursue_live writes the Sentry preview itself now
                for w in watchers:
                    if isinstance(w, SentryView):
                        w.stop.set()
            for key, path in (("tower", loop.tower_jpg), ("sentry", loop.sentry_jpg)):
                if path.exists():
                    try:
                        im = ImageTk.PhotoImage(Image.open(path))
                    except OSError:                                  # caught mid-write: next tick
                        continue
                    imgs[key] = im                                   # keep a reference or Tk drops the picture
                    vid[key].config(image=im, text="", width=im.width(), height=im.height())
        except Exception as exc:
            loop.log_event("console_error", "video: %r" % (exc,))
        root.after(300, refresh_video)
    refresh_video()
    rescan()
    battery()

    def on_close():
        for w in watchers:
            w.stop.set()
        if any(p.alive() for p in loop.procs.values()):
            from tkinter import messagebox
            if not messagebox.askyesno("Quit", "Child processes are still running. Stop them and quit?"):
                return
            loop.stop_everything()
            loop.kill_leftovers()
        loop.finish()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)
    tick()
    root.mainloop()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="stand-in processes only: nothing touches the robot or the Tower")
    ap.add_argument("--ip", default="auto", help="Sentry IP (default auto)")
    ap.add_argument("--tower", default=None, help="Tower stream URL; default: scanned on start")
    ap.add_argument("--target", default="KR", help="person to chase = the intruder (a gallery in %s)" % GALLERIES)
    ap.add_argument("--seconds", type=float, default=120.0, help="chase time limit")
    a = ap.parse_args(argv)
    if not a.dry_run and not (ROOT / GALLERIES / (a.target + ".npz")).exists():
        raise SystemExit("no gallery for %s in %s" % (a.target, GALLERIES))
    run_window(a)


if __name__ == "__main__":
    main()
