"""Write <out>/jetbot_meta.jsonl holding only the rows of one labelled segment of a recorded folder (absolute `file` paths, nothing copied), for
`tools.pursue_live --replay <out>`. usage: python make_segment_replay_1212.py <data folder> "<segment label>" <out folder>"""
import csv
import json
import sys
from pathlib import Path

src, label, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
t0 = t1 = None
for row in csv.reader(open(src / "segments.csv", encoding="utf-8")):
    t, kind, name = row[0], row[1], row[2].split()[0] if label.isdigit() else row[2]
    if name == label and kind == "start":
        t0 = float(t)
    elif name == label and kind == "end":
        t1 = float(t)
assert t0 is not None and t1 is not None, "segment not found: " + label
rows = []
for ln in open(src / "jetbot_meta.jsonl", encoding="utf-8-sig"):
    if ln.strip():
        m = json.loads(ln)
        if t0 <= m["t_local"] <= t1:
            f = Path(m["file"])
            m["file"] = str(f if f.is_absolute() else src / "jetbot" / f)
            rows.append(m)
out.mkdir(parents=True, exist_ok=True)
(out / "jetbot_meta.jsonl").write_text("\n".join(json.dumps(m) for m in rows) + "\n", encoding="utf-8")
print("%s: %d frames, %.1f s" % (label, len(rows), t1 - t0))
