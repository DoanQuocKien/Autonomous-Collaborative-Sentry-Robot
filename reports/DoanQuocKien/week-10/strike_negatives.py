"""Strike false triggers on extra negative recordings (no lunges): D6/D7/d3b_1205 walking.
Wraps tools.detect_lunges: same detector and settings, but the detector clock is the robot's t_cap (the extra recordings
have laptop wall-clock resets inside an epoch, which the original t_local check rejects). Detector state is reset per epoch, as in the original.
Walking time = sum over epochs of (t_cap last - t_cap first), frames with a person only counted via `people_count >= 1` share.
Run: python reports/DoanQuocKien/week-10/strike_negatives.py D7_neg_1128 [...]   (writes data/<rec>/pose-strike1206/ + prints rate)
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
src = (ROOT / "tools/detect_lunges.py").read_text(encoding="utf-8")
old = "            row['t_local'] = last_t = local\n"
assert old in src
src = src.replace(old, "            row['t_local'] = row['t']\n")  # use the robot's t_cap as the clock (t_local has wall-clock resets); detector window uses it
src = src.replace("raise ValueError('t_local must increase; split recordings at wall-clock resets')", "pass")
ns = {"__name__": "detect_lunges_epoch"}
exec(compile(src, "detect_lunges_epoch", "exec"), ns)
from sentry.perception.pose import YOLOPoseEstimator  # noqa: E402

if __name__ == "__main__":
    est = YOLOPoseEstimator(None, device=None)
    for name in sys.argv[1:]:
        out = ROOT / "data" / name / "pose-strike1206"
        if not out.exists():
            ns["run"](ROOT / "data" / name, out, est)
        rows = [json.loads(l) for l in (out / "strikes.jsonl").open(encoding="utf-8")]
        dur, persons = 0.0, 0
        for e in sorted({r["epoch"] for r in rows}):
            t = [r["t_cap"] for r in rows if r["epoch"] == e]
            dur += t[-1] - t[0]
        persons = sum(r["people_count"] >= 1 for r in rows)
        hits = [r for r in rows if r["strike"]]
        res = dict(recording=name, frames=len(rows), seconds=round(dur, 1), frames_with_person=persons,
                   strikes=len(hits), per_5min=round(len(hits) / max(dur, 1) * 300, 2),
                   strike_t_cap=[round(r["t_cap"], 2) for r in hits][:40])
        print(json.dumps(res), flush=True)
        (ROOT / "reports/DoanQuocKien/week-10" / f"strike_neg_{name}.json").write_text(json.dumps(res, indent=1))
