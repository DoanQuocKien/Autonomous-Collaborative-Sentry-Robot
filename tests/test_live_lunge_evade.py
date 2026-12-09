"""T0 & replay tests for Issue #155: LungeDetector wired into live pursuit/evasion loop.

Covers:
1. Replay of tools.record sequences (`pursue_live --replay <dir> --evade`):
   - Recorded lunge sequence triggers STRIKE -> EVADE (-1.0, +-0.8 away from obstacle),
     writes strikes.json with detector-input & command timestamps, rejects follow-on
     strikes during pulse/cooldown, and resumes PURSUE after 0.4 s.
   - Recorded normal-walking sequence (approach + cross-walk) produces 0 strikes
     and never enters EVADE.
2. Live ZMQ + UDP loop (`pursue_live.main` with `--evade`):
   - Immediate wake-up of sender thread via `send_urgent`, logging `det_in_to_cmd_ms`,
     `perceive_to_cmd_ms`, `rx_to_cmd_ms`, and Cristian-synced `capture_to_cmd_ms` (< 150 ms).
   - R1 dead-man release immediately halts evasion and sends stop; `--no-estop` is rejected.
3. UDPSender.send_urgent rate-limiter bypass and Pursuit edge cases (occlusion reset,
   track_id reacquire reset, epoch reset, tower-avoid reset, ankle-rise pose cue).
"""
import csv
import json
import socket
import sys
import time

import cv2
import numpy as np
import pytest

from common.protocol import decode_control
from sentry.app.state_machine import State, StateMachine
from sentry.nav.controllers import InterceptionController
from sentry.nav.evasion import EvasionOverride
from sentry.nav.wheel_model import WheelModel
from sentry.net.clock_sync import ClockEstimate
from sentry.net.frame import VideoFrame
from sentry.net.udp_tx import UDPSender
from sentry.perception.camera import GroundPoint
from sentry.perception.obstacle import Detection, Obstacle, ObstacleResult
from sentry.perception.pose import LungeDetector, LungeSettings
import tools.pursue_live as pl

W, H = 640, 480


class FakeGeom:
    size = (W, H)
    pitch = 0.0
    height_m = 0.1
    K = np.array([[500.0, 0.0, 320.0], [0.0, 500.0, 240.0], [0.0, 0.0, 1.0]])

    @classmethod
    def from_files(cls, *args):
        return cls()

    def undistort_points(self, pts):
        return [tuple(p) for p in pts]

    def ground_point(self, u, v):
        if v <= 210:
            return None
        fwd = 150.0 / (v - 200.0)
        return GroundPoint(fwd, (320.0 - u) / 320.0 * fwd * 0.5)


def person_box_at_range(dist_m, u=320.0):
    """Pinhole-consistent person bbox (1.7 m tall, 0.5 m wide, f ~ 165 px) strictly inside 640x480."""
    foot_v = min(465.0, 200.0 + 150.0 / dist_m)
    box_h = min(foot_v - 15.0, 260.0 / dist_m)
    box_w = box_h * 0.48
    x1 = max(5.0, u - box_w / 2.0)
    x2 = min(W - 5.0, u + box_w / 2.0)
    y1 = max(5.0, foot_v - box_h)
    return (float(x1), float(y1), float(x2), float(foot_v))


def _encode_seq_frame(seq):
    """Encode seq into top-left pixels with lossless PNG bytes or high-quality JPEG block blocks."""
    img = np.zeros((H, W, 3), dtype=np.uint8)
    # 8-bit binary watermark across 16x16 blocks so JPEG compression preserves seq 100% intact
    for bit in range(12):
        if (seq >> bit) & 1:
            x0 = bit * 24
            img[0:24, x0:x0 + 20, :] = 255
    return img


def _decode_seq_frame(img):
    seq = 0
    for bit in range(12):
        x0 = bit * 24
        if float(img[4:20, x0 + 4:x0 + 16, 0].mean()) > 127.0:
            seq |= (1 << bit)
    return seq


def _write_recording(rec_dir, boxes_by_seq, fps=20.0, t0_local=1_700_000_000.0, t0_cap=500.0):
    """Write a tools.record-compatible directory (`jetbot/*.jpg` + `jetbot_meta.jsonl`)."""
    jb_dir = rec_dir / "jetbot"
    jb_dir.mkdir(parents=True, exist_ok=True)
    meta_lines = []
    for seq, _ in enumerate(boxes_by_seq):
        img = _encode_seq_frame(seq)
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        assert ok
        fname = f"{seq:06d}.jpg"
        (jb_dir / fname).write_bytes(jpg.tobytes())
        dt = seq / float(fps)
        meta = {
            "seq": seq,
            "t_cap": round(t0_cap + dt, 6),
            "w": W,
            "h": H,
            "t_rx": round(1000.0 + dt + 0.008, 6),
            "t_decode": round(1000.0 + dt + 0.010, 6),
            "laptop_clock": "perf_counter",
            "t_local": round(t0_local + dt, 6),
            "file": fname,
        }
        meta_lines.append(json.dumps(meta))
    (rec_dir / "jetbot_meta.jsonl").write_text("\n".join(meta_lines) + "\n", encoding="utf-8")


@pytest.mark.replay
def test_replay_normal_walking_does_not_trigger_evade(monkeypatch, tmp_path):
    """T0 replay: normal approach (1.1 m/s to 1.35 m) + lateral walking never triggers EVADE."""
    boxes = []
    fps = 20.0
    # 1.5 s steady walk from 3.0 m to 1.35 m (1.1 m/s), then 1.5 s cross-walk at 1.35 m with slight bbox jitter
    for i in range(30):
        dist = 3.0 - (1.65 * i / 29.0)
        boxes.append([(1, person_box_at_range(dist, u=320.0))])
    for i in range(30):
        u = 260.0 + 120.0 * (i / 29.0)
        jitter = 1.0 + (0.015 if i % 2 == 0 else -0.015)
        b = person_box_at_range(1.35 / jitter, u=u)
        boxes.append([(1, b)])

    rec_dir = tmp_path / "rec_walk"
    out_dir = tmp_path / "out_walk"
    _write_recording(rec_dir, boxes, fps=fps)

    class EmptyObs:
        geometry = FakeGeom()

        @classmethod
        def from_config(cls, **kw):
            return cls()

        def __call__(self, frame, t, mode="pursuit"):
            return ObstacleResult(t, (), 0.0, None)

    monkeypatch.setattr(pl, "make_perception", lambda device_cfg=None: (lambda frame: boxes[_decode_seq_frame(frame)]))
    monkeypatch.setattr("sentry.perception.camera.CameraGeometry.from_files", FakeGeom.from_files)
    monkeypatch.setattr("sentry.perception.obstacle.ObstacleDetector.from_config", EmptyObs.from_config)
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "walk", "--camera-pose", "pose.json", "--replay", str(rec_dir), "--evade", "--out", str(out_dir)],
    )
    pl.main()

    run_dir = out_dir / "walk_1"
    rows = list(csv.DictReader((run_dir / "log.csv").open()))
    summary = json.loads((run_dir / "summary.json").read_text())
    strikes = json.loads((run_dir / "strikes.json").read_text())

    assert len(rows) == 60
    assert strikes == []
    assert summary["frames_evade"] == 0
    assert summary["evasion"]["count"] == 0
    assert summary["evasion"]["detector_strikes_accepted"] == 0
    assert all(r["mode"] != "EVADE" and r["event"] != "STRIKE" for r in rows)


@pytest.mark.replay
def test_replay_lunge_sequence_triggers_evade_away_from_obstacle_and_logs_timestamps(monkeypatch, tmp_path):
    """T0 replay: recorded lunge (>40% bbox growth within 100 ms) triggers EVADE away from left obstacle,
    enforces pulse/cooldown rejection, logs strikes.json timestamps, and resumes PURSUE after 0.4 s."""
    boxes = []
    fps = 20.0
    # Frames 0..9 (t=0.00..0.45): person steady at 2.0 m
    for _ in range(10):
        boxes.append([(1, person_box_at_range(2.0, u=320.0))])
    # Frames 10..13 (t=0.50, 0.55, 0.60, 0.65): rapid forward lunge 2.0 m -> 1.75 m -> 1.55 m -> 1.35 m
    # From t=0.50 (2.0 m) to t=0.60 (1.55 m, dt=0.10 s): area grows by ~(2.0/1.55)^2 - 1 = +66% (> 40%)!
    # Frame 13 (t=0.65, 1.35 m): still >40% over t=0.55, must be REJECTED because EVADE pulse is already active.
    for d in (2.0, 1.75, 1.55, 1.35):
        boxes.append([(1, person_box_at_range(d, u=320.0))])
    # Frames 14..39 (t=0.70..1.95): person backs off / stays at 2.0 m so PURSUE resumes after 0.4 s pulse
    for _ in range(26):
        boxes.append([(1, person_box_at_range(2.0, u=320.0))])

    rec_dir = tmp_path / "rec_lunge"
    out_dir = tmp_path / "out_lunge"
    _write_recording(rec_dir, boxes, fps=fps)

    class LeftObstacle:
        geometry = FakeGeom()

        @classmethod
        def from_config(cls, **kw):
            return cls()

        def __call__(self, frame, t, mode="pursuit"):
            chair_left = Obstacle(Detection(56, 0.9, (80.0, 200.0, 180.0, 320.0)), GroundPoint(0.42, 0.15))
            return ObstacleResult(t, (chair_left,), 0.0, None)

    monkeypatch.setattr(pl, "make_perception", lambda device_cfg=None: (lambda frame: boxes[_decode_seq_frame(frame)]))
    monkeypatch.setattr("sentry.perception.camera.CameraGeometry.from_files", FakeGeom.from_files)
    monkeypatch.setattr("sentry.perception.obstacle.ObstacleDetector.from_config", LeftObstacle.from_config)
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "lunge", "--camera-pose", "pose.json", "--replay", str(rec_dir), "--evade", "--out", str(out_dir)],
    )
    pl.main()

    run_dir = out_dir / "lunge_1"
    rows = list(csv.DictReader((run_dir / "log.csv").open()))
    summary = json.loads((run_dir / "summary.json").read_text())
    strikes = json.loads((run_dir / "strikes.json").read_text())

    assert summary["evasion"]["count"] == 1
    assert summary["evasion"]["detector_strikes_accepted"] == 1
    assert summary["evasion"]["detector_strikes_rejected"] >= 1
    assert summary["frames_evade"] == 8  # 0.40 s pulse at 20 fps (t=0.60..0.95)

    evade_rows = [r for r in rows if r["mode"] == "EVADE"]
    assert len(evade_rows) == 8
    assert evade_rows[0]["event"] == "STRIKE"
    assert float(evade_rows[0]["t"]) == pytest.approx(0.60, abs=1e-3)
    # Obstacle on left (+bearing) -> evade reverses (-1.0) and yaws RIGHT (-0.8)
    for r in evade_rows:
        assert float(r["v"]) == pytest.approx(-1.0)
        assert float(r["w"]) == pytest.approx(-0.8)

    # At t=1.00 (frame 20), 0.40 s pulse has completed -> back to PURSUE driving forward
    post_row = rows[20]
    assert float(post_row["t"]) == pytest.approx(1.00, abs=1e-3)
    assert post_row["mode"] == "PURSUE"
    assert float(post_row["v"]) > 0.0

    accepted = [s for s in strikes if s["accepted"]]
    rejected = [s for s in strikes if not s["accepted"]]
    assert len(accepted) == 1 and len(rejected) >= 1
    st = accepted[0]
    assert st["source"] == "detector"
    assert st["area_growth"] > 0.40
    assert 0.0 < st["interval_s"] <= 0.10 + 1e-6
    assert st["obstacle_side"] == "left"
    assert st["cmd_v"] == -1.0 and st["cmd_w"] == -0.8
    assert st["play"] == "alarm"
    assert st["t_det_in_perf"] is not None and st["t_cmd_ready_perf"] >= st["t_det_in_perf"]
    assert 0.0 <= st["det_in_to_ready_ms"] < 150.0


def test_live_loop_urgent_udp_send_latency_logging_and_r1_safety_interlock(monkeypatch, tmp_path):
    """Live path: lunge frame wakes sender via send_urgent (<150 ms frame-to-command) and R1 release stops immediately."""
    # Sequence of boxes: 3 warmup frames, then steady frames at 2.0 m, then lunge at live frame #4..6, then R1 drops
    boxes_live = [
        [(1, person_box_at_range(2.0))],  # warmup 1
        [(1, person_box_at_range(2.0))],  # warmup 2
        [(1, person_box_at_range(2.0))],  # warmup 3
        [(1, person_box_at_range(2.0))],  # live seq 1 (t_cap + 0.00)
        [(1, person_box_at_range(2.0))],  # live seq 2 (t_cap + 0.05)
        [(1, person_box_at_range(1.75))], # live seq 3 (t_cap + 0.10)
        [(1, person_box_at_range(1.45))], # live seq 4 (t_cap + 0.15 -> >40% over seq 2 -> STRIKE!)
    ]
    call_idx = {"perceive": 0}
    strike_sent_event = {"seen": False}

    class LiveRx:
        def __init__(self, ip=None):
            self.seq = 0

        def start(self):
            pass

        def read(self, timeout=0.5):
            time.sleep(0.015)
            now_p = time.perf_counter()
            f = VideoFrame(
                seq=self.seq,
                t_cap=now_p - 0.008,  # simulated 8 ms capture+WiFi latency (clock offset = 0)
                t_rx=now_p - 0.002,
                t_decode=now_p,
                frame_bgr=_encode_seq_frame(self.seq),
                jpeg=b"\xff\xd8\xff\xd9",
            )
            self.seq += 1
            return f

        def close(self):
            pass

    class SpySender:
        instances = []

        def __init__(self, ip, port, hz):
            self.sent = []
            self.urgent = []
            self.stopped = False
            SpySender.instances.append(self)

        def send(self, v, w):
            self.sent.append((time.perf_counter(), v, w))
            return True

        def send_urgent(self, v, w):
            self.urgent.append((time.perf_counter(), v, w))
            strike_sent_event["seen"] = True
            return True

        def close(self, stop=False):
            self.stopped = bool(stop)

    class EmptyObs:
        geometry = FakeGeom()

        @classmethod
        def from_config(cls, **kw):
            return cls()

        def __call__(self, frame, t, mode="pursuit"):
            return ObstacleResult(t, (), 0.0, None)

    def make_perception(device_cfg=None):
        def run(frame):
            idx = call_idx["perceive"]
            call_idx["perceive"] += 1
            if idx < len(boxes_live):
                return boxes_live[idx]
            return [(1, person_box_at_range(2.0))]
        return run

    def fake_sh(ssh, cmd):
        # Once the urgent strike packet has gone out on the wire, simulate operator releasing R1!
        if strike_sent_event["seen"]:
            return "no"
        return "yes"

    monkeypatch.setattr(pl, "make_perception", make_perception)
    monkeypatch.setattr("sentry.perception.camera.CameraGeometry.from_files", FakeGeom.from_files)
    monkeypatch.setattr("sentry.net.zmq_rx.ZMQReceiver", LiveRx)
    monkeypatch.setattr("sentry.perception.obstacle.ObstacleDetector.from_config", EmptyObs.from_config)
    monkeypatch.setattr("sentry.net.udp_tx.UDPSender", SpySender)
    monkeypatch.setattr("sentry.net.discover.resolve", lambda ip: "127.0.0.1")
    monkeypatch.setattr(
        "sentry.net.clock_sync.synchronize",
        lambda ip=None: ClockEstimate(offset_s=0.0, rtt_s=0.006, samples=5, t_sync=time.perf_counter()),
    )
    monkeypatch.setattr("tools.jetbot_ssh.password", lambda p: "x")
    monkeypatch.setattr("tools.jetbot_ssh.connect", lambda *a, **k: object())
    monkeypatch.setattr("tools.jetbot_ssh.sudo", lambda *a, **k: "raw")
    monkeypatch.setattr("tools.calibrate_motion._sh", fake_sh)
    monkeypatch.setattr("tools.jetbot_status.ina219_bus_volts", lambda _raw: 12.1)
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "live_ev", "--camera-pose", "pose.json", "--seconds", "3.0", "--wait", "5", "--evade", "--no-audio", "--out", str(tmp_path)],
    )
    pl.main()

    sender = SpySender.instances[0]
    assert len(sender.urgent) == 1
    assert sender.urgent[0][1:] == (-1.0, 0.8)
    assert sender.stopped is True

    run_dir = tmp_path / "live_ev_1"
    summary = json.loads((run_dir / "summary.json").read_text())
    strikes = json.loads((run_dir / "strikes.json").read_text())

    assert summary["end_reason"] == "R1 released (e-stop latch present)"
    assert summary["evasion"]["wire_sent_strikes"] == 1
    assert summary["evasion"]["clock_synced"] is True
    assert len(strikes) >= 1
    st = strikes[0]
    assert st["sent_wire"] is True
    assert st["t_cmd_sent_perf"] >= st["t_det_in_perf"]
    assert 0.0 <= st["det_in_to_cmd_ms"] < 150.0
    assert 0.0 <= st["perceive_to_cmd_ms"] < 150.0
    assert 0.0 <= st["rx_to_cmd_ms"] < 150.0
    assert 0.0 <= st["capture_to_cmd_ms"] < 150.0
    assert 0.0 <= st["capture_to_cmd_upper_ms"] < 150.0


def test_pursue_live_never_accepts_no_estop_flag(monkeypatch, tmp_path):
    """Safety requirement: --no-estop must not exist on tools.pursue_live."""
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "bad", "--camera-pose", "pose.json", "--no-estop", "--out", str(tmp_path)],
    )
    with pytest.raises(SystemExit):
        pl.main()


@pytest.mark.loopback
def test_udp_sender_send_urgent_bypasses_30hz_rate_limiter(tmp_path):
    """UDPSender.send_urgent immediately transmits the initial STRIKE packet inside one 30 Hz period."""
    rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_sock.bind(("127.0.0.1", 0))
    rx_sock.settimeout(0.5)
    port = rx_sock.getsockname()[1]
    key_file = tmp_path / "control.key"
    key_bytes = b"0123456789abcdef0123456789abcdef"
    key_file.write_bytes(key_bytes)

    now = [100.0]
    try:
        with UDPSender("127.0.0.1", port, 30.0, clock=lambda: now[0], key_path=key_file) as tx:
            # Normal pursuit send at t=100.000
            assert tx.send(0.5, 0.0) is True
            # Normal send 5 ms later is rate-limited
            now[0] = 100.005
            assert tx.send(0.5, 0.0) is False
            # Urgent strike pulse 5 ms later bypasses the 30 Hz limiter immediately
            assert tx.send_urgent(-1.0, -0.8) is True
            # Immediate stop 2 ms later still bypasses rate limiting too
            now[0] = 100.007
            assert tx.stop() is True

        pkts = [decode_control(rx_sock.recv(256), key_bytes) for _ in range(3)]
        assert [(round(p["v"], 2), round(p["w"], 2)) for p in pkts] == [
            (0.5, 0.0),
            (-1.0, -0.8),
            (0.0, 0.0),
        ]
    finally:
        rx_sock.close()


def test_pursuit_lunge_resets_on_missing_frame_reacquire_epoch_and_tower_avoid():
    """Occlusion gaps, ByteTrack ID switches, camera stream restarts, and tower avoidance must never cause false strikes."""
    geom = FakeGeom()
    sm = StateMachine(initial_state=State.PURSUE, t0=0.0)
    sm.active_target = "pursuit_target"
    ev = EvasionOverride.from_toml()
    det = LungeDetector()
    p = pl.Pursuit(
        InterceptionController(), WheelModel(), geom.ground_point, geom.undistort_points, geom.size,
        integrate=False, lunge_detector=det, state_machine=sm, evasion=ev,
    )

    # 1. Missing frame clears baseline: small box -> empty frame -> huge box within 100 ms does NOT strike
    p.update(0.00, [(1, person_box_at_range(2.2))], t_cap=10.00, ev_clock=0.00)
    p.update(0.04, [], t_cap=10.04, ev_clock=0.04)
    v, _ = p.update(0.08, [(1, person_box_at_range(1.4))], t_cap=10.08, ev_clock=0.08)
    assert ev.count == 0 and v >= 0.0

    # 2. ByteTrack REACQUIRE (track_id 1 -> 9) clears baseline: no false strike on new ID's first frame
    p.update(0.20, [(1, person_box_at_range(2.2))], t_cap=10.20, ev_clock=0.20)
    v, _ = p.update(0.25, [(9, person_box_at_range(1.4))], t_cap=10.25, ev_clock=0.25)
    assert p.target_id == 9 and p.rows[-1]["event"] == "REACQUIRE"
    assert ev.count == 0 and v >= 0.0

    # 3. Epoch increment (video_pub restart) clears baseline
    p.update(0.40, [(9, person_box_at_range(2.2))], t_cap=10.40, epoch=0, ev_clock=0.40)
    v, _ = p.update(0.45, [(9, person_box_at_range(1.4))], t_cap=0.05, epoch=1, ev_clock=0.45)
    assert ev.count == 0 and v >= 0.0

    # 4. Tower avoidance resets detector baseline
    p.update(0.60, [(9, person_box_at_range(2.2))], t_cap=0.20, epoch=1, ev_clock=0.60)
    p.avoid_step(0.63, 0.0, 0.5, "TURN")
    p.resume_after_avoid(0.64)
    v, _ = p.update(0.65, [(9, person_box_at_range(1.4))], t_cap=0.25, epoch=1, ev_clock=0.65)
    assert ev.count == 0 and v >= 0.0

    # 5. Genuine 2-frame lunge on stable track_id & epoch DOES trigger EVADE
    p.update(0.80, [(9, person_box_at_range(2.2))], t_cap=0.40, epoch=1, ev_clock=0.80)
    v_ev, w_ev = p.update(0.85, [(9, person_box_at_range(1.5))], t_cap=0.45, epoch=1, ev_clock=0.85)
    assert ev.count == 1 and (v_ev, w_ev) == (-1.0, 0.8) and sm.state == State.EVADE


def test_pursuit_ankle_rise_pose_cue_triggers_evade_when_enabled():
    """When [strike] ankle_rise_fraction > 0, pose keypoints matched to target_id trigger EVADE even without 40% area growth."""
    geom = FakeGeom()
    settings = LungeSettings(area_growth=0.40, window_s=0.10, min_bbox_area_px2=400.0, keypoint_confidence=0.5, ankle_rise_fraction=0.15)
    det = LungeDetector(settings=settings)
    sm = StateMachine(initial_state=State.PURSUE, t0=0.0)
    sm.active_target = "pursuit_target"
    ev = EvasionOverride.from_toml()
    p = pl.Pursuit(
        InterceptionController(), WheelModel(), geom.ground_point, geom.undistort_points, geom.size,
        integrate=False, lunge_detector=det, state_machine=sm, evasion=ev,
    )

    box = person_box_at_range(1.8)
    box_h = box[3] - box[1]
    kconf = np.ones(17, dtype=float)
    kxy_stand = np.zeros((17, 2), dtype=float)
    kxy_stand[:, 0] = 320.0
    kxy_stand[11, 1] = kxy_stand[12, 1] = box[1] + 0.50 * box_h  # hips
    kxy_stand[15, 1] = kxy_stand[16, 1] = box[1] + 0.95 * box_h  # ankles near floor

    kxy_kick = kxy_stand.copy()
    kxy_kick[15, 1] = box[1] + 0.70 * box_h  # left ankle rises by 0.25 * box_h (> 0.15 threshold)

    p.update(0.00, [(1, box)], people=[(box, kxy_stand, kconf)], t_cap=1.00, ev_clock=0.00)
    assert ev.count == 0
    v_ev, w_ev = p.update(0.05, [(1, box)], people=[(box, kxy_kick, kconf)], t_cap=1.05, ev_clock=0.05)
    assert ev.count == 1
    assert (v_ev, w_ev) == (-1.0, 0.8)
    assert p.strike_events[-1]["reason"] == "ankle_rise"


@pytest.mark.loopback
def test_udp_sender_blocking_io_error_on_stop_allows_immediate_retry(monkeypatch, tmp_path):
    """Regression test: if send(0, 0) hits BlockingIOError, an immediate retry 5 ms later must NOT be rate-limited."""
    rx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx_sock.bind(("127.0.0.1", 0))
    rx_sock.settimeout(0.5)
    port = rx_sock.getsockname()[1]
    key_file = tmp_path / "control.key"
    key_bytes = b"0123456789abcdef0123456789abcdef"
    key_file.write_bytes(key_bytes)
    now = [10.0]
    fail_next = [False]
    try:
        with UDPSender("127.0.0.1", port, 30.0, clock=lambda: now[0], key_path=key_file) as tx:
            real_sock = tx._socket

            class FlakySock:
                def sendto(self, data, addr):
                    if fail_next[0]:
                        fail_next[0] = False
                        raise BlockingIOError("tx buffer full")
                    return real_sock.sendto(data, addr)

                def close(self):
                    return real_sock.close()

            tx._socket = FlakySock()
            assert tx.send(0.5, 0.0) is True
            now[0] = 10.004
            fail_next[0] = True
            assert tx.send(0.0, 0.0) is False  # dropped by kernel buffer
            now[0] = 10.008
            assert tx.send(0.0, 0.0) is True   # immediate retry succeeds!
        pkts = [decode_control(rx_sock.recv(256), key_bytes) for _ in range(2)]
        assert [(round(p["v"], 2), round(p["w"], 2)) for p in pkts] == [(0.5, 0.0), (0.0, 0.0)]
    finally:
        rx_sock.close()


@pytest.mark.replay
def test_replay_handles_duplicate_timestamps_missing_t_local_and_epoch_reset(monkeypatch, tmp_path):
    """Regression test: duplicate t_local, missing t_local fallback to t_cap, and epoch resets never crash replay."""
    rec_dir = tmp_path / "rec_edge"
    out_dir = tmp_path / "out_edge"
    jb_dir = rec_dir / "jetbot"
    jb_dir.mkdir(parents=True)
    boxes = [[(1, person_box_at_range(2.0))] for _ in range(5)]
    metas = [
        {"seq": 0, "t_cap": 500.00, "t_local": 1_700_000_000.00, "file": "000000.jpg"},
        {"seq": 1, "t_cap": 500.05, "t_local": 1_700_000_000.00, "file": "000001.jpg"},  # duplicate t_local
        {"seq": 2, "t_cap": 500.10, "t_local": None, "file": "000002.jpg"},              # missing t_local -> t_cap fallback
        {"seq": 0, "t_cap": 1.00, "t_local": 1_700_000_000.20, "file": "000003.jpg"},    # publisher restart (epoch -> 1)
        {"seq": 1, "t_cap": 1.05, "t_local": 1_700_000_000.25, "file": "000004.jpg"},
    ]
    for i, m in enumerate(metas):
        ok, jpg = cv2.imencode(".jpg", _encode_seq_frame(i), [cv2.IMWRITE_JPEG_QUALITY, 95])
        assert ok
        (jb_dir / m["file"]).write_bytes(jpg.tobytes())
    (rec_dir / "jetbot_meta.jsonl").write_text("\n".join(json.dumps(m) for m in metas) + "\n", encoding="utf-8")

    class EmptyObs:
        geometry = FakeGeom()

        @classmethod
        def from_config(cls, **kw):
            return cls()

        def __call__(self, frame, t, mode="pursuit"):
            return ObstacleResult(t, (), 0.0, None)

    monkeypatch.setattr(pl, "make_perception", lambda device_cfg=None: (lambda frame: boxes[_decode_seq_frame(frame)]))
    monkeypatch.setattr("sentry.perception.camera.CameraGeometry.from_files", FakeGeom.from_files)
    monkeypatch.setattr("sentry.perception.obstacle.ObstacleDetector.from_config", EmptyObs.from_config)
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "edge", "--camera-pose", "pose.json", "--replay", str(rec_dir), "--evade", "--out", str(out_dir)],
    )
    pl.main()
    rows = list(csv.DictReader((out_dir / "edge_1" / "log.csv").open()))
    assert len(rows) == 5


def test_unresolved_bottom_nan_is_rejected_before_live_start(monkeypatch, tmp_path):
    monkeypatch.setattr("sentry.perception.camera.CameraGeometry.from_files", FakeGeom.from_files)
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "bad", "--camera-pose", "pose.json", "--unresolved-bottom", "nan", "--out", str(tmp_path)],
    )
    with pytest.raises(SystemExit):
        pl.main()


def test_stale_frame_cannot_start_a_strike_and_clears_the_cue_history():
    """HNHL review on #162: a frame older than MAX_PROCESS_S must not wake the sender, and its box must not be the baseline of the next frame."""
    geom = FakeGeom()
    sm = StateMachine(initial_state=State.PURSUE, t0=0.0)
    sm.active_target = "pursuit_target"
    ev = EvasionOverride.from_toml()
    p = pl.Pursuit(InterceptionController(), WheelModel(), geom.ground_point, geom.undistort_points, geom.size,
                   integrate=False, lunge_detector=LungeDetector(), state_machine=sm, evasion=ev)
    woke = []
    p.update(0.00, [(1, person_box_at_range(2.2))], t_cap=10.00, ev_clock=0.00)
    p.update(0.05, [(1, person_box_at_range(1.5))], t_cap=10.05, ev_clock=0.05,
             on_strike_accepted=lambda *a: woke.append(a), fresh=lambda: False)
    assert woke == [] and ev.count == 0 and sm.state == State.PURSUE
    # the stale box was dropped, so the next fresh large box has no small baseline to grow from
    p.update(0.10, [(1, person_box_at_range(1.5))], t_cap=10.10, ev_clock=0.10,
             on_strike_accepted=lambda *a: woke.append(a), fresh=lambda: True)
    assert woke == [] and ev.count == 0


def test_clock_sync_is_bound_to_epoch_zero_and_new_epoch_leaves_capture_fields_null():
    """HNHL review on #162: a +800 s startup offset applied to a rebooted Jetson's 0.4 s timestamp gave a 900023 ms bound."""
    est = ClockEstimate(offset_s=800.0, rtt_s=0.02, samples=5, t_sync=0.0)
    assert pl._clock_for({"epoch": 0}, est) is est and pl._clock_for({"epoch": 1}, est) is None
    rec = {"epoch": 1, "t_cap": 0.4}
    pl._stamp_wire_send(rec, 1.0, 1.0, pl._clock_for(rec, est))
    assert rec.get("capture_to_cmd_ms") is None and rec.get("capture_to_cmd_upper_ms") is None and rec["sent_wire"]


def test_evade_only_keeps_manual_only_trigger_and_suppresses_pursuit_commands(monkeypatch, tmp_path):
    """PR #151 + #162 reconciliation: --evade-only suppresses pursuit/hold driving to (0, 0) and disables automatic LungeDetector so only key e moves the robot."""
    import types

    boxes_live = [
        [(1, person_box_at_range(2.0))],
        [(1, person_box_at_range(2.0))],
        [(1, person_box_at_range(2.0))],
        [(1, person_box_at_range(2.0))],
        [(1, person_box_at_range(2.0))],
        [(1, person_box_at_range(1.75))],
        [(1, person_box_at_range(1.45))],  # would trigger automatic LungeDetector if not disabled by --evade-only
    ]
    state = {"perceive": 0, "frames": 0, "key_sent": False, "urgent_seen": False}

    class LiveRx:
        def __init__(self, ip=None):
            self.seq = 0

        def start(self):
            pass

        def read(self, timeout=0.5):
            time.sleep(0.015)
            now_p = time.perf_counter()
            f = VideoFrame(
                seq=self.seq,
                t_cap=now_p - 0.005,
                t_rx=now_p - 0.001,
                t_decode=now_p,
                frame_bgr=_encode_seq_frame(self.seq),
                jpeg=b"\xff\xd8\xff\xd9",
            )
            self.seq += 1
            state["frames"] += 1
            return f

        def close(self):
            pass

    class SpySender:
        instances = []

        def __init__(self, ip, port, hz):
            self.pre_manual_sent = []
            self.sent = []
            self.urgent = []
            self.stopped = False
            SpySender.instances.append(self)

        def send(self, v, w):
            if not state["key_sent"]:
                self.pre_manual_sent.append((v, w))
            self.sent.append((v, w))
            return True

        def send_urgent(self, v, w):
            self.urgent.append((v, w))
            state["urgent_seen"] = True
            return True

        def close(self, stop=False):
            self.stopped = bool(stop)

    class EmptyObs:
        geometry = FakeGeom()

        @classmethod
        def from_config(cls, **kw):
            return cls()

        def __call__(self, frame, t, mode="pursuit"):
            return ObstacleResult(t, (), 0.0, None)

    fake_msvcrt = types.SimpleNamespace(
        kbhit=lambda: (state["frames"] >= 6 and not state["key_sent"]) or state["urgent_seen"],
        getwch=lambda: ("q" if state["urgent_seen"] else (state.__setitem__("key_sent", True) or "e")),
    )
    monkeypatch.setitem(sys.modules, "msvcrt", fake_msvcrt)

    def make_perception(device_cfg=None):
        def run(frame):
            idx = state["perceive"]
            state["perceive"] += 1
            return boxes_live[idx] if idx < len(boxes_live) else [(1, person_box_at_range(2.0))]
        return run

    monkeypatch.setattr(pl, "make_perception", make_perception)
    monkeypatch.setattr("sentry.perception.camera.CameraGeometry.from_files", FakeGeom.from_files)
    monkeypatch.setattr("sentry.net.zmq_rx.ZMQReceiver", LiveRx)
    monkeypatch.setattr("sentry.perception.obstacle.ObstacleDetector.from_config", EmptyObs.from_config)
    monkeypatch.setattr("sentry.net.udp_tx.UDPSender", SpySender)
    monkeypatch.setattr("sentry.net.discover.resolve", lambda ip: "127.0.0.1")
    monkeypatch.setattr(
        "sentry.net.clock_sync.synchronize",
        lambda ip=None: ClockEstimate(offset_s=0.0, rtt_s=0.005, samples=5, t_sync=time.perf_counter()),
    )
    monkeypatch.setattr("tools.jetbot_ssh.password", lambda p: "x")
    monkeypatch.setattr("tools.jetbot_ssh.connect", lambda *a, **k: object())
    monkeypatch.setattr("tools.jetbot_ssh.sudo", lambda *a, **k: "raw")
    monkeypatch.setattr("tools.calibrate_motion._sh", lambda ssh, cmd: "yes")
    monkeypatch.setattr("tools.jetbot_status.ina219_bus_volts", lambda _raw: 12.1)
    monkeypatch.setattr(
        sys, "argv",
        ["pursue_live", "--label", "ev_only", "--camera-pose", "pose.json", "--seconds", "3.0", "--wait", "5", "--evade", "--evade-only", "--no-audio", "--out", str(tmp_path)],
    )
    pl.main()

    sender = SpySender.instances[0]
    assert sender.pre_manual_sent and all(cmd == (0.0, 0.0) for cmd in sender.pre_manual_sent)
    assert sender.urgent == [(-1.0, 0.8)]
    assert sender.stopped is True

    summary = json.loads((tmp_path / "ev_only_1" / "summary.json").read_text())
    assert summary["evasion"]["auto_strike"] is False
    assert summary["evasion"]["evade_only"] is True
    assert summary["evasion"]["detector_strikes_accepted"] == 0
    assert summary["evasion"]["manual_strikes_accepted"] == 1
