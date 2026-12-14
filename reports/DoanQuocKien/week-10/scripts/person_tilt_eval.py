"""Replay sentry.perception.person_tilt on saved frames (2026-12-11). Writes ../data/person_tilt_eval_1211.json (numbers and frame names only; frames stay local).

  PYTHONPATH=. python reports/DoanQuocKien/week-10/scripts/person_tilt_eval.py      (needs data/furniture/person_*_1111, data/pursuit/*1211*, data/models/yolov8n-pose.pt)

Per frame: the largest person of YOLOv8n-pose (raw frame, conf 0.4) -> person_pitch at roll 0 (per-frame numbers) and the PersonTilt filter (start = the run's
pose file pitch, roll fitted when the bearings spread). Reference: 2026-11-11 sets = the ArUco page pitch -4.11 deg of the same session (calib/camera_pose_self_1111_3.json),
tape 1.2 / 1.8 / 2.4 m from the robot front. 12-11 sets: no pitch reference (the tower pose -9.86 was registered on 12-10)."""
import glob
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from ultralytics import YOLO

from sentry.perception.camera import CameraGeometry
from sentry.perception.person_tilt import PersonTilt, person_pitch

R = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parents[1] / "data" / "person_tilt_eval_1211.json"
model = YOLO(str(R / "data/models/yolov8n-pose.pt"))
SETS = [("furniture/person_%s_%s_1111" % (p, d), -4.11, float(d[0] + "." + d[2])) for p in "ABC" for d in ("1p2", "1p8", "2p4")]
SETS += [("pursuit/" + s, None, None) for s in ("strike_1211_chk_1", "strike_1211_chk_2", "strike_1211_chk_3", "strike_1211_chk_4", "strike_1211_walk_1",
                                                "strike_1211_lunge_1", "d3_1211_chk_1", "d3_1211_1")]
OFFSETS = (0.0, 2.0, 3.5, 5.0)


def pose_of(run):
    if run.startswith("furniture"):
        return R / "calib/camera_pose_self_1111_3.json"
    return R / json.load(open(R / "data" / run / "summary.json"))["camera_pose_file"]


def stat(v):
    v = [x for x in v if x is not None]
    return dict(n=len(v), median=round(float(np.median(v)), 3), p10=round(float(np.percentile(v, 10)), 3), p90=round(float(np.percentile(v, 90)), 3)) if v else dict(n=0)


out, ms = {}, []
for run, ref, tape in SETS:
    files = sorted(glob.glob(str(R / "data" / run / "frames/*.jpg")), key=lambda f: float(Path(f).stem) if run.startswith("pursuit") else f)
    step = max(1, len(files) // 400)
    geom = CameraGeometry.from_files(R / "calib/camera.json", pose_of(run))
    start = math.degrees(geom.pitch)
    tilt = PersonTilt(geom)
    per_off = {o: [] for o in OFFSETS}
    trace, n_person, xp = [], 0, []
    for f in files[::step]:
        img = cv2.imread(f)
        t0 = time.perf_counter()
        r = model(img, conf=0.4, verbose=False)[0]
        ms.append(1000 * (time.perf_counter() - t0))
        if r.boxes is None or not len(r.boxes):
            continue
        n_person += 1
        b = r.boxes.xyxy.cpu().numpy()
        k = int(np.argmax((b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])))
        box, kxy, kc = b[k], r.keypoints.xy[k].cpu().numpy(), r.keypoints.conf[k].cpu().numpy()
        for o in OFFSETS:
            e = person_pitch(geom, box, kxy, kc, feet_row_offset_px=o)
            per_off[o].append(None if e is None else e["pitch_deg"])
            if o == 3.5 and e is not None:
                xp.append((e["x"], e["pitch_deg"]))
        t1 = time.perf_counter()
        acc = tilt.update(box, kxy, kc)
        trace.append([Path(f).stem, None if acc is None else round(acc["pitch_deg"], 3), round(tilt.pitch_deg, 3), round(tilt.roll_deg, 2),
                      None if acc is None else round(acc["distance_m"], 3), round(1000 * (time.perf_counter() - t1), 2)])
    res = dict(ref_pitch_deg=ref, tape_front_m=tape, start_pitch_deg=round(start, 2), frames=len(files), used=len(files[::step]), with_person=n_person,
               per_frame_roll0={str(o): stat(per_off[o]) for o in OFFSETS},
               filter_final=dict(pitch_deg=round(tilt.pitch_deg, 3), roll_deg=round(tilt.roll_deg, 2), accepted=sum(1 for t in trace if t[1] is not None), rejected=tilt.rejected),
               filter_pitch_after_5=stat([t[2] for t in trace if t[1] is not None][4:]), accepted_distance_m=stat([t[4] for t in trace]),
               update_ms=stat([t[5] for t in trace]), trace=trace,
               roll0_x_range=[round(min(x for x, _ in xp), 2), round(max(x for x, _ in xp), 2)] if xp else None,
               roll0_slope_deg_per_x=round(float(np.polyfit(*zip(*xp), 1)[0]), 2) if len(xp) > 10 and max(x for x, _ in xp) - min(x for x, _ in xp) > 0.1 else None)
    if ref is not None:
        res["error_deg_3p5"] = None if not res["per_frame_roll0"]["3.5"]["n"] else round(res["per_frame_roll0"]["3.5"]["median"] - ref, 3)
    out[run] = res
    print(run, {k: v for k, v in res.items() if k != "trace"}, flush=True)
out["_meta"] = dict(pose_infer_ms=stat(ms), model="yolov8n-pose.pt conf 0.4, largest person", feet_offsets_px=OFFSETS, date="2026-12-11")
OUT.write_text(json.dumps(out, indent=1, allow_nan=False))
print("wrote", OUT)
