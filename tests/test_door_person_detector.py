"""Issue #169: the door monitor uses its own person detector (yolov8s) and threshold from [door_live]."""
import tomllib
from pathlib import Path

from tools import monitor_door


def test_door_detector_is_configured_and_wired():
    cfg = tomllib.loads((Path(__file__).resolve().parents[1] / "config.toml").read_text(encoding="utf-8"))
    dl = cfg["door_live"]
    assert Path(dl["person_weights"]).name == "yolov8s.pt"
    assert 0.0 < dl["person_confidence"] < 0.5
    src = Path(monitor_door.__file__).read_text(encoding="utf-8")
    assert 'dl.get("person_weights"' in src and 'dl.get("person_confidence"' in src
