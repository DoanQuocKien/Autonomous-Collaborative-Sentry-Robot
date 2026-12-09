"""Regression tests for latent bugs discovered in the Week 9 audit across kouun-rokku modules."""
import ast
import json
import math
from pathlib import Path
import sys
import threading
import time

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "jetson") not in sys.path:
    sys.path.insert(0, str(ROOT / "jetson"))

import espcam as jetson_espcam  # noqa: E402
from sentry.app.audio import render_prompt_wav
from sentry.app.phase2_pipeline import MockAppearanceExtractor, Phase2Pipeline
from sentry.app.state_machine import State, StateMachine
from sentry.app.target_queue import IntruderRecord, TargetQueue
from sentry.nav.hold_detector import HoldConfig, HoldDetector
from sentry.nav.localization import LocalizationTracker, MarkerAnchor, MarkerDetection
from sentry.nav.wheel_model import WheelModel
from sentry.net.mjpeg_rx import MJPEGReceiver, split_jpegs
from sentry.perception.sector import DepartureSector, SectorConfig, SectorTracker, TrajectoryPoint, classify_sector
from sentry.perception.tracker import PersonTracker
from third_party.bytetrack.byte_tracker import BYTETracker
from tools.evaluate_strike_false_triggers import main as eval_strike_main
from tools.label_events import EventRecorder, EventRow, load_meta_frames, save_events


def test_python36_ast_compatibility_on_jetson_and_vendored_bytetrack():
    for rel in ("jetson/espcam.py", "third_party/bytetrack/basetrack.py", "third_party/bytetrack/byte_tracker.py"):
        p = ROOT / rel
        src = p.read_text(encoding="utf-8")
        ast.parse(src, filename=str(p), feature_version=(3, 6))


def test_jetson_espcam_incomplete_header_and_truncated_packets_and_lifecycle(monkeypatch):
    rx = jetson_espcam.TileReceiver(wb="none")
    tile_raw = np.full((jetson_espcam.TH, jetson_espcam.TW), 200, np.uint8)
    hdr, scan = jetson_espcam._jpeg_parts(tile_raw, quality=90)

    # T_HDR alone must NOT expose uninitialized grey frame before T_END
    rx.handle(jetson_espcam.HDR.pack(b"ST", jetson_espcam.T_HDR, 0, 1, 10, len(hdr), 0) + hdr)
    frame, fid, age = rx.latest()
    assert frame is None and fid == -1 and math.isinf(age)

    # Truncated T_HDR (p1=0 or p1 > len(payload)) must not corrupt existing header
    rx.handle(jetson_espcam.HDR.pack(b"ST", jetson_espcam.T_HDR, 0, 1, 10, 0, 0))
    rx.handle(jetson_espcam.HDR.pack(b"ST", jetson_espcam.T_HDR, 0, 1, 10, len(hdr) + 50, 0) + hdr[:4])
    assert rx.header == hdr

    # Truncated T_TILES payload stops cleanly without crashing
    trunc_tiles = struct.pack("<HH", 0, len(scan) + 20) + scan[:5]
    rx.handle(jetson_espcam.HDR.pack(b"ST", jetson_espcam.T_TILES, 0, 1, 10, 1, 0) + trunc_tiles)
    assert rx.tiles == 0

    # T_FULL + T_END works even on a fresh receiver with no T_HDR, and ACK OSError is swallowed
    rx_full = jetson_espcam.TileReceiver(wb="none")
    rx_full.handle(jetson_espcam.HDR.pack(b"ST", jetson_espcam.T_FULL, 0, 7, 100, 0, 0) + hdr + scan)

    class BrokenAckSock(object):
        def sendto(self, data, addr):
            raise OSError("network unreachable")

    rx_full.handle(jetson_espcam.HDR.pack(b"ST", jetson_espcam.T_END, 0, 7, 100, 1, 1), ("10.0.0.2", 5601), BrokenAckSock())
    bgr, fid2, _ = rx_full.latest()
    assert bgr is not None and fid2 == 7

    # Start/stop lifecycle: cannot restart a stopped receiver
    rx_live = jetson_espcam.TileReceiver(port=0).start()
    try:
        with pytest.raises(RuntimeError):
            rx_live.start()
    finally:
        rx_live.stop()
    with pytest.raises(RuntimeError):
        rx_live.start()


import struct  # noqa: E402


def test_state_machine_evade_turn_sign_persists_across_ticks_and_guards_inputs():
    sm = StateMachine(initial_state=State.STANDBY, t0=0.0)
    with pytest.raises(ValueError):
        StateMachine(t0=True)
    with pytest.raises(ValueError):
        sm.tick(True)

    sm.handle_event("INTRUDER_QUEUED", {"id": "T1"}, t=1.0)
    r_ev = sm.handle_event("STRIKE", {"left_obstacle_m": 0.35, "right_obstacle_m": None, "turn_sign": None}, t=2.0)
    assert r_ev.state == State.EVADE and r_ev.command.w == pytest.approx(-0.8)

    # Subsequent ticks during EVADE must preserve the right-turn sign (-0.8), not flip to +0.8
    r_tick = sm.tick(2.2)
    assert r_tick.state == State.EVADE and r_tick.command.w == pytest.approx(-0.8)

    # TARGET_EXITED with mismatched target ID is ignored without ending EVADE or completing T1
    r_wrong = sm.handle_event("TARGET_EXITED", {"id": "other_intruder"}, t=2.25)
    assert r_wrong.ignored and sm.state == State.EVADE and sm.active_target == "T1"

    # Enqueue T2 and T3; explicit next_target removes from queue so it is not served twice
    sm.tick(2.4)
    assert sm.state == State.PURSUE
    sm.handle_event("INTRUDER_QUEUED", {"id": "T2"}, t=2.5)
    sm.handle_event("INTRUDER_QUEUED", {"id": "T3"}, t=2.6)
    sm.handle_event("TARGET_EXITED", {"next_target": "T3"}, t=3.0)
    assert sm.active_target == "T3" and list(sm.queue) == ["T2"]

    # Non-finite entrance bearing is ignored cleanly
    sm_exp = StateMachine(initial_state=State.EXPLORE, t0=0.0)
    r_bad_door = sm_exp.handle_event("ENTRANCE_FOUND", {"bearing_rad": float("nan")}, t=1.0)
    assert r_bad_door.ignored and sm_exp.state == State.EXPLORE


def test_target_queue_reused_ids_sync_and_reload(tmp_path):
    sm = StateMachine(initial_state=State.STANDBY, t0=0.0)
    tq = TargetQueue()

    with pytest.raises(ValueError):
        tq.push({"id": "bad"}, t=True)
    with pytest.raises(ValueError):
        IntruderRecord(id="   ")

    # First "T1" enters, loses track, and is dropped
    tq.push(IntruderRecord(id="T1"), t=1.0)
    sm.handle_event("INTRUDER_QUEUED", {"id": "T1"}, t=1.0)
    tq.sync_with(sm, t=1.0)
    sm.handle_event("TRACK_LOST", t=2.0)
    sm.handle_event("SEARCH_EXHAUSTED", t=3.0)
    tq.sync_with(sm, t=3.0)
    assert len(tq.all_dropped()) == 1 and len(tq.all_completed()) == 0

    # Later, another record also named "T1" enters and exits cleanly (completed, NOT dropped)
    tq.push(IntruderRecord(id="T1"), t=10.0)
    sm.handle_event("INTRUDER_QUEUED", {"id": "T1"}, t=10.0)
    tq.sync_with(sm, t=10.0)
    sm.handle_event("TARGET_EXITED", t=15.0)
    tq.sync_with(sm, t=15.0)
    assert len(tq.all_dropped()) == 1
    assert len(tq.all_completed()) == 1
    assert tq.all_completed()[0].status == "completed"

    # Save & reload keeps both historical records distinct
    out_json = tmp_path / "tq.json"
    tq.save(out_json)
    reloaded = TargetQueue.load(out_json)
    assert len(reloaded.all_dropped()) == 1
    assert len(reloaded.all_completed()) == 1
    assert len(reloaded.all_history()) == 2
    assert reloaded.all_history()[0] is not reloaded.all_history()[1]


def test_phase2_pipeline_sanitizes_snapshot_and_skips_ignored_queue_and_audio_validation(tmp_path):
    tq = TargetQueue()
    sm = StateMachine(initial_state=State.WAIT_CAMERA, t0=0.0)
    snap_dir = tmp_path / "snaps"
    pipeline = Phase2Pipeline(
        target_queue=tq,
        state_machine=sm,
        appearance_extractor=MockAppearanceExtractor(),
        snapshot_dir=snap_dir,
    )
    crop = np.full((128, 64, 3), 120, dtype=np.uint8)
    pts = [TrajectoryPoint(t=1.0, x=0.5), TrajectoryPoint(t=2.0, x=0.7), TrajectoryPoint(t=3.0, x=0.8)]

    # Ignored in WAIT_CAMERA -> TargetQueue is not polluted, and "../evil" stays inside snap_dir
    res = pipeline.process_entry("../evil/id", pts, person_crop_bgr=crop, timestamp=5.0)
    assert res.timestamp == pytest.approx(5.0)
    assert res.state_machine_transition.ignored
    assert len(tq) == 0 and len(tq.all_history()) == 0
    assert Path(res.record.snapshot_path).parent == snap_dir

    with pytest.raises(ValueError):
        render_prompt_wav("hello", tmp_path / "bad.wav", backend="synth", sample_rate=True)


def test_hold_detector_exits_hold_under_low_fps_and_validates_config():
    with pytest.raises(ValueError):
        HoldConfig(window_s=0.3, min_window_span_s=0.5)
    with pytest.raises(ValueError):
        HoldConfig(max_observation_gap_s=0.0)
    with pytest.raises(ValueError):
        HoldConfig(min_samples=True)

    det = HoldDetector(HoldConfig(speed_threshold_mps=0.1, dwell_time_s=1.0, exit_speed_mps=0.2, window_s=0.5, min_samples=5))
    t = 0.0
    for _ in range(30):
        t += 0.05
        det.update_world(t, 0.0, 0.0)
    assert det.in_hold

    # Simulate FPS drop to 4 Hz (dt=0.25 s < max_observation_gap_s=1.0 s) while target walks away at 0.5 m/s
    x = 0.0
    events = []
    for _ in range(8):
        t += 0.25
        x += 0.5 * 0.25
        st = det.update_world(t, x, 0.0)
        if st.event:
            events.append(st.event)
    assert not det.in_hold
    assert "TARGET_MOVING" in events


def test_localization_csv_heading_deg_and_single_drift_and_nearest_marker(tmp_path):
    tracker = LocalizationTracker(motion_calib=None, camera_calib=None)
    tracker.load_anchors_csv(ROOT / "assets" / "d1" / "marker_positions_template.csv")
    assert 0 in tracker.anchors
    assert tracker.anchors[0].yaw_rad == pytest.approx(math.pi)

    with pytest.raises(ValueError, match="withdrawn"):
        LocalizationTracker(motion_calib={"usable": False}, camera_calib=None)

    # Drift compensation must be applied exactly once whether configured via dict or WheelModel
    wm = WheelModel(drift_rad_per_m=0.15)
    t_wm = LocalizationTracker(motion_calib=None, camera_calib=None, wheel_model=wm)
    t_wm.apply_drift_compensation = True
    t_wm.drift_rad_per_m = 0.15
    t_dict = LocalizationTracker(motion_calib={"drift_rad_per_m": 0.15}, camera_calib=None)
    p1 = t_wm.update_odometry(0.7, 0.0, 0.5)
    p2 = t_dict.update_odometry(0.7, 0.0, 0.5)
    assert p1.theta == pytest.approx(p2.theta, abs=1e-6) and p1.theta > 0.0

    # Nearest valid marker wins over a farther noisy marker first in list
    t_fuse = LocalizationTracker(motion_calib=None, camera_calib=None, max_marker_distance_m=2.0)
    a_far = MarkerAnchor(0, 3.0, 1.0, yaw_rad=math.pi)
    a_near = MarkerAnchor(1, 1.5, 0.0, yaw_rad=math.pi)
    t_fuse.add_anchor(a_far)
    t_fuse.add_anchor(a_near)
    t_fuse.set_pose(0.0, 0.0, 0.0)

    def _det(anchor, rx, ry):
        R_cm = np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])  # unused; construct exact frontal view
        axes_world = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, 1.0], [-1.0, 0.0, 0.0]])
        cam = np.array([[0.0, -1.0, 0.0], [0.0, 0.0, -1.0], [1.0, 0.0, 0.0]])
        R = cam @ axes_world.T
        tv = cam @ np.array([anchor.x - rx, anchor.y - ry, 0.0])
        return MarkerDetection(anchor.marker_id, np.zeros((4, 2)), tv.reshape(3, 1), cv2.Rodrigues(R)[0], float(np.linalg.norm(tv)), 0.0)

    det_far = _det(a_far, 1.7, 1.0)   # dist = 1.3 m -> implies robot at (1.7, 1.0)
    det_near = _det(a_near, 1.0, 0.0)  # dist = 0.5 m -> implies robot at (1.0, 0.0)
    t_fuse.detect_markers = lambda _f: [det_far, det_near]
    pose, _ = t_fuse.update_with_markers(np.zeros((8, 8, 3), np.uint8), alpha=1.0)
    assert pose.x == pytest.approx(1.0, abs=1e-5) and pose.y == pytest.approx(0.0, abs=1e-5)


def test_sector_uniform_scaling_and_finalization_lock():
    # Left-edge pixel bbox starting with xc=0.8 px <= 1.0 moving right to xc=80 px must be RIGHT, not LEFT
    obs_px = [
        (0.0, (0.0, 100.0, 1.6, 300.0)),
        (1.0, (20.0, 100.0, 60.0, 300.0)),
        (2.0, (60.0, 100.0, 100.0, 300.0)),
    ]
    sec_px, drift_px = classify_sector(obs_px, frame_width=640.0)
    assert sec_px == DepartureSector.RIGHT.value and drift_px > 0.08

    # Normalized scalar trajectory slightly overshooting 1.0 (0.80 -> 1.04) must be RIGHT, not LEFT
    obs_norm = [(0.0, 0.80), (1.0, 0.92), (2.0, 1.04)]
    sec_norm, drift_norm = classify_sector(obs_norm, frame_width=640.0)
    assert sec_norm == DepartureSector.RIGHT.value and drift_norm > 0.08

    # SectorTracker locks result once finalized after window_s with >= min_points
    st = SectorTracker(config=SectorConfig(window_s=2.0, drift_threshold=0.08, min_points=3), frame_width=640.0)
    st.update((270.0, 100.0, 370.0, 300.0), t=0.0)
    st.update((350.0, 100.0, 450.0, 300.0), t=1.0)
    st.update((430.0, 100.0, 530.0, 300.0), t=2.0)
    assert st.is_finalized and st.sector == DepartureSector.RIGHT.value
    # Late opposite-side point after window_s cannot overwrite finalized sector
    st.update((10.0, 100.0, 50.0, 300.0), t=5.0)
    assert st.sector == DepartureSector.RIGHT.value


def test_vendored_bytetrack_instance_isolation_and_lost_removal_and_person_tracker_crop():
    cfg = {"track_high_thresh": 0.5, "track_low_thresh": 0.1, "new_track_thresh": 0.5, "track_buffer": 2, "match_thresh": 0.8}
    bt1 = BYTETracker(cfg, frame_rate=30)
    bt2 = BYTETracker(cfg, frame_rate=30)

    # 1D array + degenerate zero-area/NaN boxes filtered cleanly
    out1 = bt1.update(np.array([10.0, 20.0, 110.0, 220.0, 0.9, 0.0], dtype=np.float32))
    assert len(out1) == 1 and int(out1[0, 4]) == 1

    bt2.reset()  # must NOT reset bt1's track ID counter
    dets_f2 = np.array([
        [10.0, 20.0, 110.0, 220.0, 0.9, 0.0],
        [300.0, 20.0, 400.0, 220.0, 0.9, 0.0],
        [50.0, 50.0, 50.0, 100.0, 0.95, 0.0],          # zero width -> ignored
        [float("nan"), 0.0, 10.0, 10.0, 0.95, 0.0],    # NaN -> ignored
    ], dtype=np.float32)
    bt1.update(dets_f2)             # frame 2: initiates unconfirmed track #2
    out1_next = bt1.update(dets_f2) # frame 3: activates track #2 -> both [1, 2] emitted
    ids = sorted(int(r[4]) for r in out1_next)
    assert ids == [1, 2]

    # Empty updates expire lost_stracks right after max_time_lost=2 frames
    bt1.update(np.empty((0, 6), np.float32))  # frame 4 (lost @ frame 3 -> diff=1)
    bt1.update(np.empty((0, 6), np.float32))  # frame 5 (diff=2)
    bt1.update(np.empty((0, 6), np.float32))  # frame 6 (diff=3 > 2 -> removed immediately!)
    assert len(bt1.lost_stracks) == 0

    # PersonTracker survives out-of-frame Kalman-predicted bbox from backend without crashing crop_person
    class StubEncoder:
        model_id = "stub-osnet"

        def encode(self, crops):
            return [np.ones(512, np.float32) for _ in crops]

    class OutOfFrameBackend:
        def reset(self):
            pass

        def update(self, rows, shape):
            return np.array([[-50.0, -50.0, -10.0, -10.0, 1.0, 0.9, 0.0, 0.0]], dtype=np.float32)

    t_settings = {
        "track_low_thresh": 0.1,
        "track_high_thresh": 0.5,
        "new_track_thresh": 0.6,
        "track_buffer": 30,
        "match_thresh": 0.8,
        "fuse_score": True,
        "max_frame_gap_s": 1.0,
        "lock_similarity": 0.6,
        "lock_margin": 0.05,
        "confirm_frames": 2,
        "lost_timeout_s": 1.0,
    }
    r_settings = {"min_crop_height": 32, "min_crop_width": 16}
    pt = PersonTracker(lambda _img: [], StubEncoder(), t_settings, r_settings, backend=OutOfFrameBackend())
    res = pt(np.zeros((120, 160, 3), np.uint8), 1.0)
    assert len(res.tracks) == 1 and res.tracks[0].embedding is None


def test_mjpeg_split_across_soi_boundary_and_fast_close():
    ok, enc = cv2.imencode(".jpg", np.full((32, 32, 3), 90, np.uint8))
    assert ok
    jpg = enc.tobytes()
    assert jpg[:2] == b"\xff\xd8"

    # Split right between 0xFF and 0xD8 across two chunks
    c1 = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n\xff"
    c2 = jpg[1:]
    f1, rest1 = split_jpegs(c1)
    assert f1 == [] and rest1 == b"\xff"
    f2, rest2 = split_jpegs(rest1 + c2)
    assert f2 == [jpg] and rest2 == b""

    # Blocking stream wakes on close() via stream.close()
    unblock = threading.Event()

    class BlockingStream:
        def read(self, _n=-1):
            unblock.wait(5.0)
            return b""

        def close(self):
            unblock.set()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

    rx = MJPEGReceiver(url="http://127.0.0.1:81/stream", join_timeout_s=1.0, urlopen=lambda req, timeout=None: BlockingStream())
    rx.start()
    time.sleep(0.03)
    t0 = time.perf_counter()
    rx.close()
    assert (time.perf_counter() - t0) < 0.8


def test_label_events_ignores_invalidated_segments_and_strike_cli_excludes_onsets_in_neg(tmp_path):
    ev_csv = tmp_path / "events.csv"
    save_events(ev_csv, [
        EventRow(1, "neg_start", "", 10.0, "2026-01-01 00:00:10.000", 1.0, valid=False),
    ])
    rec = EventRecorder(ev_csv, wall_clock=lambda: 20.0, perf_clock=lambda: 11.0)
    assert rec._in_neg is False

    meta_p = tmp_path / "meta.jsonl"
    meta_p.write_text('{"seq": 1, "t_local": null, "file": "001.jpg"}\n{"seq": 2, "t_local": 5.0, "file": "002.jpg"}\n', encoding="utf-8")
    assert len(load_meta_frames(meta_p)) == 1

    # Strike CLI excludes valid lunge onset even when negative_intervals are also present
    preds = tmp_path / "preds.jsonl"
    samples = [{"t": round(i * 0.1, 2), "strike": (i == 50)} for i in range(400)]
    preds.write_text("\n".join(json.dumps(s) for s in samples) + "\n", encoding="utf-8")
    save_events(ev_csv, [
        EventRow(1, "neg_start", "", 0.0, "2026-01-01 00:00:00.000", 0.0, valid=True),
        EventRow(2, "lunge", "A", 5.0, "2026-01-01 00:00:05.000", 5.0, valid=True),
        EventRow(3, "neg_end", "", 39.0, "2026-01-01 00:00:39.000", 39.0, valid=True),
    ])
    out_rep = tmp_path / "rep.json"
    eval_strike_main(["--predictions", str(preds), "--events", str(ev_csv), "--out", str(out_rep)])
    rep = json.loads(out_rep.read_text(encoding="utf-8"))
    assert rep["false_triggers"]["evade_entries"] == 0
    assert rep["onset_recall"]["matched_onsets"] == 1
