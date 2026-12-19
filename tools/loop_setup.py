"""Registrations the full loop needs before the first stage (2026-12-19): which ones exist, which one the console uses, how to redo them.

Demo set = the registrations that exist today (Tower pose 1219_1, handshake `class_door_front`, `wl_both`, `body_1219`): used as they are until a newer one is made.
Pure functions (tested in tests/test_loop_setup.py); the console shows the result and launches the two tools that need a window.
"""
import json
import re
import time
from pathlib import Path

ENTRANCE = "data/entrance/class_door"
HANDSHAKE_DEMO = "data/handshake/class_door_front"
WHITELIST = "data/session_1219/wl_both"
GALLERIES = "data/galleries/body_1219"
NAMES = {"P01": "DQK", "P02": "HNHL"}
MIN_SWEEP = 20                                            # negative frames the handshake threshold is calibrated on (the demo folder has 222)
POSE_RE = re.compile(r"camera_pose_tower_(\d{4})_(\d+)\.json$")


def newest_pose(root):
    """Newest Tower pose file by modification time (names carry no year), or None."""
    files = [p for p in (Path(root) / "calib").glob("camera_pose_tower_*.json") if POSE_RE.search(p.name)]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def sweep_name(today=None):
    return "class_door_" + (today or time.strftime("%m%d"))


def handshake_dir(root, today=None):
    """Today's door-view registration when it has a sweep, else the demo one (relative path)."""
    mine = "data/handshake/" + sweep_name(today)
    return mine if _count(Path(root) / mine / "sweep", "*.jpg") >= MIN_SWEEP else HANDSHAKE_DEMO


def _count(folder, pattern):
    return len(list(Path(folder).glob(pattern))) if Path(folder).is_dir() else 0


def scan(root, target="KR", today=None):
    """-> (items, chosen). item = dict(key, label, ok, detail); chosen = relative paths the console passes to the tools (None for a missing one)."""
    root, today = Path(root), today or time.strftime("%m%d")
    items = []
    pose = newest_pose(root)
    if pose is None:
        items.append(dict(key="tilt", label="Tower tilt", ok=False, detail="no calib/camera_pose_tower_*.json: register it (button)"))
    else:
        m = POSE_RE.search(pose.name)
        try:
            pitch = "%.2f deg" % json.loads(pose.read_text(encoding="utf-8"))["pitch_down_deg"]
        except (OSError, ValueError, KeyError):
            pitch = "pitch unreadable"
        fresh = m.group(1) == today
        items.append(dict(key="tilt", label="Tower tilt", ok=fresh,
                          detail="%s, %s, %s" % (pose.name, pitch, "registered today" if fresh else "DEMO (from %s-%s): register again if the Tower moved" % (m.group(1)[:2], m.group(1)[2:]))))
    hs = handshake_dir(root, today)
    n = _count(root / hs / "sweep", "*.jpg")
    items.append(dict(key="door_view", label="Door view (Tower sweep)", ok=hs != HANDSHAKE_DEMO,
                      detail="%s, %d negative frames, %s" % (hs.split("/")[-1], n, "registered today" if hs != HANDSHAKE_DEMO else "DEMO")))
    ent = root / ENTRANCE / "entrance.json"
    try:
        rng = json.loads(ent.read_text(encoding="utf-8")).get("ref_range_m")
    except (OSError, ValueError):
        rng = None
    items.append(dict(key="entrance", label="Door range (Sentry eye)", ok=bool(rng) and rng > 0,
                      detail=("ref_range_m %.2f m, DEMO (this classroom door only)" % rng) if rng else "missing ref_range_m in %s/entrance.json" % ENTRANCE))
    wl = sorted(p.stem for p in (root / WHITELIST).glob("P*.npz"))
    items.append(dict(key="faces", label="Whitelist faces", ok=len(wl) > 0,
                      detail=(", ".join("%s=%s" % (p, NAMES.get(p, "?")) for p in wl) + ", DEMO") if wl else "no P*.npz in %s" % WHITELIST))
    gal = root / GALLERIES / (target + ".npz")
    items.append(dict(key="gallery", label="Chase target (%s)" % target, ok=gal.exists(), detail=("%s, DEMO" % gal.name) if gal.exists() else "no %s in %s" % (gal.name, GALLERIES)))
    chosen = dict(pose=str(pose.relative_to(root)).replace("\\", "/") if pose else None, handshake=hs)
    return items, chosen


def tilt_cmd(py, ip):
    """Tower tilt wizard: sentry_ui opens in tower mode (4 faces, writes calib/camera_pose_tower_<date>_<n>.json). Needs its own window."""
    return [py, "-m", "tools.sentry_ui", "--ip", ip or "auto", "--mode", "tower"]


def sweep_cmd(py, name):
    """Door-view negatives from the Tower held by hand (25 s sweep with the door NOT in view). A new folder: the demo one is never overwritten."""
    return [py, "-m", "tools.handshake_test", "sweep", "--name", name]
