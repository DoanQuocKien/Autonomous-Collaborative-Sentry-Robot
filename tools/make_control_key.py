"""Make the shared secret for signed control packets (docs/Setup.md).

    python -m tools.make_control_key            # writes data/control.key (gitignored: never commit it)
    python -m tools.make_control_key --force    # replace an existing key (the robot needs the new copy too)
"""
import argparse
import os
import secrets
from pathlib import Path


def make_key(path, force=False):
    path = Path(path)
    if path.exists() and not force:
        raise SystemExit("%s exists; --force replaces it (copy the new file to the robot too)" % path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secrets.token_hex(32) + "\n")
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default=str(Path(__file__).resolve().parents[1] / "data" / "control.key"))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    print("wrote %s; copy it to the robot as /home/jetbot/sentry/control.key (chmod 600)" % make_key(a.path, a.force))
