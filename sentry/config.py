"""Load config.toml (repo root by default). Laptop only: tomllib needs Python >= 3.11."""
import subprocess
import tomllib
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config.toml"
DATA_DIR = DEFAULT_PATH.parent / "data"      # gitignored (data/*): raw frames with people in them stay here


def is_private(path):
    """True when path lies under the repo's gitignored data/ (relative paths resolve against the working directory).
    Git decides: a folder under data/ that git tracks (data/D5/ is un-ignored in .gitignore) is NOT private."""
    p = Path(path).resolve()
    if not p.is_relative_to(DATA_DIR.resolve()):
        return False
    try:
        r = subprocess.run(["git", "check-ignore", "-q", str(p / "x.jpg")], cwd=str(DEFAULT_PATH.parent),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return True                                   # no git on this machine: the data/ rule alone
    return r.returncode != 1


def require_private(path, what="frames"):
    """Refuse an output folder Git could track: %s of people must stay under the gitignored data/.""" % what
    if not is_private(path):
        raise SystemExit("ABORT: %s show people, so --out/--save %s must be under %s (gitignored)" % (what, path, DATA_DIR))


def frames_allowed(out, requested):
    """Raw-frame saving for a run written to `out`. requested: True (--save-frames), False (--no-save-frames) or None (default).
    The default saves only when `out` is under data/, so a report folder elsewhere never receives faces; asking for frames
    outside data/ raises ValueError."""
    private = is_private(out)
    if requested and not private:
        raise ValueError("raw frames contain people: --out must be under %s (gitignored) to save them" % DATA_DIR)
    return private if requested is None else requested


def load(path=DEFAULT_PATH):
    with open(path, "rb") as f:
        return tomllib.load(f)
