"""Robot localization: dead reckoning and ArUco marker pose correction.

Tracks 2D planar robot pose (x, y, theta) by integrating commanded (v, w)
normalized velocity commands via the per-wheel motion model (WheelModel,
calib/motion.json), and correcting drift when known ArUco fiducial markers
(DICT_4X4_50) are detected in camera frames.
"""
from __future__ import annotations

from collections import deque
import csv
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from sentry.config import DEFAULT_PATH, load
from sentry.nav.wheel_model import K_WHEEL, M0, TRACK, WheelModel

logger = logging.getLogger(__name__)
REPO = DEFAULT_PATH.parent
HEADING_GATE_RAD = math.radians(25.0)   # once tracking is established, a marker heading this far from the pose is an outlier...
RECOVER_FRAMES = 5                       # ...unless this many rejected views in a row agree with each other (within RECOVER_AGREE_RAD):
RECOVER_AGREE_RAD = math.radians(10.0)   # then dead reckoning drifted, not the marker, and the heading is re-anchored,
RECOVER_MOVE_M = 0.05                    # provided the views come from 2+ markers or the robot moved this far / turned this much
RECOVER_TURN_RAD = math.radians(5.0)     # between them: one marker seen from a standing robot can repeat the same flipped pose


def _require_finite_num(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {val!r}")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {val!r}")
    return f


def wrap_angle(rad: float) -> float:
    """Wraps an angle in radians to [-pi, pi)."""
    return (rad + math.pi) % (2.0 * math.pi) - math.pi


def angle_diff(target: float, source: float) -> float:
    """Computes shortest signed angular difference (target - source) in [-pi, pi)."""
    return wrap_angle(target - source)


@dataclass
class RobotPose:
    """2D planar robot pose in the world frame.

    Compatible with both standard robotics naming (x, y, theta) and HNHL's
    Pose2D naming (x_m, y_m, yaw_rad) for seamless gridmap/prescan integration.
    """
    x: float = 0.0      # meters (forward / East)
    y: float = 0.0      # meters (lateral / North, left positive)
    theta: float = 0.0  # radians (counter-clockwise / yaw, left positive)
    t: float = 0.0      # timestamp in seconds

    def __init__(
        self,
        x: float = 0.0,
        y: float = 0.0,
        theta: float = 0.0,
        t: float = 0.0,
        *,
        x_m: float | None = None,
        y_m: float | None = None,
        yaw_rad: float | None = None,
    ) -> None:
        raw_x = x_m if x_m is not None else x
        raw_y = y_m if y_m is not None else y
        raw_th = yaw_rad if yaw_rad is not None else theta
        self.x = _require_finite_num(raw_x, "x")
        self.y = _require_finite_num(raw_y, "y")
        self.theta = _require_finite_num(raw_th, "theta")
        self.t = _require_finite_num(t, "t")

    @property
    def theta_deg(self) -> float:
        return math.degrees(self.theta)

    # Aliases for compatibility with sentry.nav.gridmap.Pose2D / PreScanner
    @property
    def x_m(self) -> float:
        return self.x

    @property
    def y_m(self) -> float:
        return self.y

    @property
    def yaw_rad(self) -> float:
        return self.theta

    def as_tuple(self) -> Tuple[float, float, float]:
        return (self.x, self.y, self.theta)

    def calculate_door_world_xy(self, bearing_rad: float, distance_m: float) -> Tuple[float, float]:
        """Calculates world-frame (x, y) coordinates of the entrance given relative bearing and distance.

        Parameters:
            bearing_rad: horizontal angle in radians relative to robot heading (positive left).
            distance_m: measured ground range from this pose origin to the door.
        """
        bearing_rad = _require_finite_num(bearing_rad, "bearing_rad")
        distance_m = _require_finite_num(distance_m, "distance_m")
        if (not all(math.isfinite(v) for v in (self.x, self.y, self.theta))
                or distance_m <= 0):
            raise ValueError("finite pose/bearing and positive measured door range required")
        target_yaw = self.theta + bearing_rad
        door_x = self.x + distance_m * math.cos(target_yaw)
        door_y = self.y + distance_m * math.sin(target_yaw)
        return (door_x, door_y)


@dataclass(frozen=True)
class MarkerAnchor:
    """Known 3D/2D location of an ArUco marker anchor in the room coordinate frame."""
    marker_id: int
    x: float                 # meters in world frame
    y: float                 # meters in world frame
    z: float = 0.15          # height above floor in meters
    yaw_rad: float = 0.0     # marker normal heading in world frame (facing into room)


@dataclass(frozen=True)
class MarkerDetection:
    """Detection information for a visible ArUco marker."""
    marker_id: int
    corners: np.ndarray      # (4, 2) pixel coordinates
    tvec: np.ndarray         # (3, 1) translation vector in camera optical frame
    rvec: np.ndarray         # (3, 1) rotation vector in camera optical frame
    distance_m: float        # Euclidean distance to marker
    bearing_rad: float       # horizontal bearing angle in camera frame (left positive)


class LocalizationTracker:
    """Tracks robot pose using dead reckoning on WheelModel with ArUco marker pose fusion.

    Dead-reckoning model from sentry/nav/wheel_model.py (fitted 2026-10-15):
        wheel speed [m/s] = scale * k * (|motor| - m0)   for |motor| >= min_pwm, else 0
        motor = (command mixed into left / right) * max_speed after per-wheel dead zone
        forward speed [m/s] = (vL + vR) / 2
        turn rate [rad/s] = (vR - vL) / track            (left positive, like w)
    """

    def __init__(
        self,
        motion_calib: dict[str, Any] | str | Path | None = REPO / "calib" / "motion.json",
        camera_calib: dict[str, Any] | str | Path | None = REPO / "calib" / "camera.json",
        aruco_dict_name: str | None = None,
        marker_size_m: float | None = None,
        initial_pose: RobotPose | None = None,
        config_path: str | Path | None = DEFAULT_PATH,
        max_marker_distance_m: float = 1.5,
        wheel_model: WheelModel | None = None,
    ) -> None:
        self.wheel_model: WheelModel = wheel_model if wheel_model is not None else WheelModel()
        self.drift_rad_per_m: float = 0.0
        self.apply_drift_compensation: bool = False

        if motion_calib is not None and wheel_model is None:
            self._load_motion_calib(motion_calib)

        # Camera calibration
        self.K = np.array([
            [309.604, 0.0, 285.773],
            [0.0, 306.170, 239.149],
            [0.0, 0.0, 1.0],
        ], dtype=np.float64)
        self.D = np.array([-0.03288, 0.000466, -0.00643, 0.001745], dtype=np.float64)
        self.is_fisheye: bool = True

        if camera_calib is not None:
            self._load_camera_calib(camera_calib)

        # Load config tunables if available
        config_marker_m = 0.15
        config_dict = "DICT_4X4_50"
        self.camera_offset = (0.0, 0.0)   # lens forward / left of the robot's pose origin ([gridmap] camera_forward_m / camera_left_m)
        if config_path is not None:
            cp = Path(config_path)
            if cp.is_file():
                cfg = load(cp)                # a broken config.toml must fail loudly, not fall back to defaults
                calib_cfg = cfg.get("calibration", {})
                config_marker_m = float(calib_cfg.get("aruco_marker_m", config_marker_m))
                config_dict = str(calib_cfg.get("aruco_dict", config_dict))
                g = cfg.get("gridmap", {})
                self.camera_offset = (float(g.get("camera_forward_m", 0.0)), float(g.get("camera_left_m", 0.0)))
            else:
                logger.warning("config %s not found: ArUco marker size %.3f m and dictionary %s are defaults", cp, config_marker_m, config_dict)

        # ArUco detector setup
        self.marker_size_m = float(marker_size_m if marker_size_m is not None else config_marker_m)
        self.max_marker_distance_m = float(max_marker_distance_m)
        dict_name = aruco_dict_name if aruco_dict_name is not None else config_dict
        dict_id = getattr(cv2.aruco, dict_name, cv2.aruco.DICT_4X4_50)
        self.dictionary = cv2.aruco.getPredefinedDictionary(dict_id)
        if hasattr(cv2.aruco, "ArucoDetector"):
            params = cv2.aruco.DetectorParameters()
            self.detector = cv2.aruco.ArucoDetector(self.dictionary, params)
        else:
            self.detector = None

        # State
        self.pose = initial_pose if initial_pose is not None else RobotPose()
        self.anchors: Dict[int, MarkerAnchor] = {}
        self.corrections_count: int = 0
        self._rejected_yaws = deque(maxlen=RECOVER_FRAMES)   # (yaw, marker id, pose x, y, theta) of views rejected by the heading gate since the last accepted correction

    @property
    def min_pwm(self) -> float:
        return self.wheel_model.min_pwm

    @min_pwm.setter
    def min_pwm(self, value: float) -> None:
        self.wheel_model.min_pwm = float(value)

    @property
    def max_speed(self) -> float:
        return self.wheel_model.max_speed

    @max_speed.setter
    def max_speed(self, value: float) -> None:
        self.wheel_model.max_speed = float(value)

    @property
    def scale(self) -> float:
        return self.wheel_model.scale

    @scale.setter
    def scale(self, value: float) -> None:
        self.wheel_model.scale = float(value)

    def _load_motion_calib(self, calib_source: dict[str, Any] | str | Path) -> None:
        data: dict[str, Any] | None = None
        if isinstance(calib_source, (str, Path)):
            p = Path(calib_source)
            if p.is_file():
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
            else:
                logger.warning("motion calibration %s not found: dead reckoning uses the default wheel model", p)
        elif isinstance(calib_source, dict):
            data = calib_source

        if not data:
            return
        if data.get("usable") is False:
            raise ValueError(f"withdrawn motion calibration: {calib_source}")

        wm = data.get("wheel_model") if isinstance(data.get("wheel_model"), dict) else None
        src = wm if wm is not None else data  # keys in the wheel_model block win, top-level keys are the fallback
        d = self.wheel_model

        def get(name, default, *aliases):
            for key in (name,) + aliases:
                if key in src:
                    return _require_finite_num(src[key], key)
            return _require_finite_num(data.get(name, default), name) if src is not data else float(default)

        self.wheel_model = WheelModel(
            k=get("k_m_per_s_per_motor", d.k, *(("k",) if wm is not None else ())),
            m0=get("motor_offset", d.m0, "m0"),
            track=get("track_m", d.track, "track"),
            max_speed=get("max_speed", d.max_speed),
            min_pwm=get("min_pwm", d.min_pwm),
            scale=get("scale", d.scale),
            k_mix=get("k_mix", data.get("k", d.k_mix)),
            w_scale_left=get("w_scale_left", d.w_scale_left),
            w_scale_right=get("w_scale_right", d.w_scale_right),
        )
        if "drift_rad_per_m" in src:
            self.drift_rad_per_m = _require_finite_num(src["drift_rad_per_m"], "drift_rad_per_m")
            self.apply_drift_compensation = self.drift_rad_per_m != 0.0

    def _load_camera_calib(self, calib_source: dict[str, Any] | str | Path) -> None:
        data: dict[str, Any] | None = None
        if isinstance(calib_source, (str, Path)):
            p = Path(calib_source)
            if p.is_file():
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
            else:
                logger.warning("camera calibration %s not found: using the built-in fisheye K/D of 2026-10, marker poses may be off", p)
        elif isinstance(calib_source, dict):
            data = calib_source

        if data:
            if "K" in data:
                self.K = np.array(data["K"], dtype=np.float64)
            if "D" in data:
                self.D = np.array(data["D"], dtype=np.float64)
            model = data.get("model", "")
            self.is_fisheye = "fisheye" in model

    def set_pose(self, x: float, y: float, theta: float, t: float = 0.0) -> None:
        """Explicitly sets current robot pose."""
        x_f = _require_finite_num(x, "x")
        y_f = _require_finite_num(y, "y")
        th_f = _require_finite_num(theta, "theta")
        t_f = _require_finite_num(t, "t")
        self.pose = RobotPose(x=x_f, y=y_f, theta=wrap_angle(th_f), t=t_f)

    def add_anchor(self, anchor: MarkerAnchor) -> None:
        """Registers a known ArUco marker location."""
        self.anchors[anchor.marker_id] = anchor

    def load_anchors_csv(self, csv_path: str | Path) -> None:
        """Loads marker anchors from a CSV file (e.g. marker_positions_template.csv)."""
        p = Path(csv_path)
        if not p.is_file():
            logger.warning("marker anchors %s not found: no ArUco corrections from it", p)
            return
        with open(p, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                mid_raw = (row.get("marker_id") or "").strip()
                if not mid_raw:
                    continue
                mid = int(mid_raw)
                x = float(row["x_m"])
                y = float(row["y_m"])
                z_raw = (row.get("z_m") or "").strip()
                z = float(z_raw) if z_raw else 0.15
                yaw_raw = (row.get("yaw_deg") or "").strip()
                if not yaw_raw:
                    yaw_raw = (row.get("heading_deg") or "").strip()
                yaw = math.radians(float(yaw_raw)) if yaw_raw else 0.0
                self.add_anchor(MarkerAnchor(marker_id=mid, x=x, y=y, z=z, yaw_rad=yaw))

    def update_odometry(self, v: float, w: float, dt: float, t: float | None = None) -> RobotPose:
        """Updates robot pose via dead reckoning from commanded normalized (v, w) over duration dt."""
        v = _require_finite_num(v, "v")
        w = _require_finite_num(w, "w")
        dt = _require_finite_num(dt, "dt")
        t_val = None if t is None else _require_finite_num(t, "t")
        if dt < 0.0:
            raise ValueError(f"dt must be nonnegative, got {dt}")
        if dt == 0.0:
            if t_val is not None:
                self.pose.t = t_val
            return self.pose

        # Normalize command values
        v = float(np.clip(v, -1.0, 1.0))
        w = float(np.clip(w, -1.0, 1.0))

        # Per-wheel speed and turn rate from WheelModel (mix -> speed cap -> per-wheel deadzone -> wheel law)
        v_mps, w_radps = self.wheel_model.body_speeds(v, w)
        delta_s = v_mps * dt

        delta_theta = w_radps * dt
        if self.apply_drift_compensation and self.drift_rad_per_m != 0.0 and getattr(self.wheel_model, "drift_rad_per_m", 0.0) == 0.0:
            delta_theta += self.drift_rad_per_m * delta_s

        theta = self.pose.theta

        # Exact circular arc integration
        if abs(delta_theta) < 1e-6:
            dx = delta_s * math.cos(theta + delta_theta * 0.5)
            dy = delta_s * math.sin(theta + delta_theta * 0.5)
        else:
            radius = delta_s / delta_theta
            dx = radius * (math.sin(theta + delta_theta) - math.sin(theta))
            dy = -radius * (math.cos(theta + delta_theta) - math.cos(theta))

        new_x = self.pose.x + dx
        new_y = self.pose.y + dy
        new_theta = wrap_angle(theta + delta_theta)
        new_t = self.pose.t + dt if t_val is None else t_val

        self.pose = RobotPose(x=new_x, y=new_y, theta=new_theta, t=new_t)
        return self.pose

    def detect_markers(self, frame_bgr: np.ndarray) -> List[MarkerDetection]:
        """Detects ArUco markers in the frame and computes pose relative to camera."""
        if frame_bgr is None or frame_bgr.size == 0:
            return []

        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY) if frame_bgr.ndim == 3 else frame_bgr

        if self.detector is not None:
            corners, ids, _ = self.detector.detectMarkers(gray)
        else:
            corners, ids, _ = cv2.aruco.detectMarkers(gray, self.dictionary)

        if ids is None or len(ids) == 0:
            return []

        # 3D coordinates of marker corners in marker coordinate system
        s = self.marker_size_m / 2.0
        # Order: top-left, top-right, bottom-right, bottom-left
        obj_pts = np.array([
            [-s, s, 0.0],
            [s, s, 0.0],
            [s, -s, 0.0],
            [-s, -s, 0.0],
        ], dtype=np.float64)

        detections: List[MarkerDetection] = []
        for i, mid in enumerate(ids.ravel()):
            corner_pts = corners[i].reshape(4, 2).astype(np.float64)

            if self.is_fisheye:
                pts_undist = cv2.fisheye.undistortPoints(
                    corner_pts.reshape(-1, 1, 2),
                    self.K,
                    self.D,
                    R=np.eye(3),
                    P=self.K,
                ).reshape(-1, 2)
                img_pts = pts_undist
                dist_coeffs = None
            else:
                img_pts = corner_pts
                dist_coeffs = self.D

            res = cv2.solvePnPGeneric(
                obj_pts,
                img_pts,
                self.K,
                dist_coeffs,
                flags=cv2.SOLVEPNP_IPPE_SQUARE,
            )
            n_sol = res[0]
            rvecs = res[1] if n_sol else ()
            tvecs = res[2] if n_sol else ()
            errs = res[3] if len(res) > 3 and n_sol else ()

            cands = []
            for j in range(len(rvecs)):
                rv = rvecs[j]
                tv = tvecs[j]
                err = float(np.asarray(errs[j]).ravel()[0]) if len(errs) > j else 0.0
                if np.isfinite(err) and np.all(np.isfinite(rv)) and np.all(np.isfinite(tv)):
                    cands.append((err, rv, tv))

            # OpenCV 5.0's IPPE can return NaN on exact noise-free views: fall back to iterative solver
            if not cands:
                ok, rv_iter, tv_iter = cv2.solvePnP(
                    obj_pts,
                    img_pts,
                    self.K,
                    dist_coeffs,
                    flags=cv2.SOLVEPNP_ITERATIVE,
                )
                if ok and np.all(np.isfinite(rv_iter)) and np.all(np.isfinite(tv_iter)):
                    cands = [(0.0, rv_iter, tv_iter)]

            best = None
            for err, rv, tv in cands:
                R, _ = cv2.Rodrigues(rv)
                tv_flat = tv.reshape(3)
                P_cam = -R.T @ tv_flat
                # Camera must be in front of marker wall (Z > 0 in marker frame)
                if P_cam[2] <= 0:
                    continue
                if best is None or err < best[0]:
                    best = (err, rv.reshape(3, 1), tv.reshape(3, 1))

            if best is None:
                continue

            _, best_rvec, best_tvec = best
            dist = float(np.linalg.norm(best_tvec))
            # Camera optical frame: X is right, Z is forward
            # Bearing is angle to the optical axis (positive left -> -X)
            bearing = math.atan2(-float(best_tvec[0][0]), float(best_tvec[2][0]))

            detections.append(
                MarkerDetection(
                    marker_id=int(mid),
                    corners=corner_pts,
                    tvec=best_tvec,
                    rvec=best_rvec,
                    distance_m=dist,
                    bearing_rad=bearing,
                )
            )

        return detections

    def update_with_markers(
        self,
        frame_bgr: np.ndarray,
        alpha: float = 0.4,
        t: float | None = None,
    ) -> Tuple[RobotPose, List[MarkerDetection]]:
        """Detects visible markers, estimates robot pose against known anchors, and fuses with current pose.

        Parameters:
            frame_bgr: current camera frame
            alpha: filter gain for correction (0.0 = no update, 1.0 = instant snap)
            t: optional frame timestamp
        """
        alpha = _require_finite_num(alpha, "alpha")
        t_val = None if t is None else _require_finite_num(t, "t")
        detections = self.detect_markers(frame_bgr)
        if t_val is not None:
            self.pose.t = t_val

        if not detections or not self.anchors:
            return self.pose, detections

        # Prefer nearest valid anchor when multiple markers are simultaneously visible
        for det in sorted(detections, key=lambda d: d.distance_m):
            if det.marker_id in self.anchors:
                # Reject markers beyond maximum reliable range (noisy beyond 1.5 m)
                if det.distance_m > self.max_marker_distance_m:
                    continue

                anchor = self.anchors[det.marker_id]

                # R_cm: rotation from marker to camera
                R_cm, _ = cv2.Rodrigues(det.rvec)
                # t_cm: translation of marker in camera frame
                t_cm = det.tvec

                # Camera position in marker coordinates: P_marker = -R_cm^T * t_cm
                P_cam_in_marker = -R_cm.T @ t_cm

                # In 2D floor projection:
                # Marker coordinate frame has Z normal pointing outwards.
                # Transform camera position in marker frame to room coordinates:
                theta_m = anchor.yaw_rad
                x_rel = float(P_cam_in_marker[0][0])
                z_rel = float(P_cam_in_marker[2][0])

                # Position of camera in world
                x_cam_world = anchor.x + z_rel * math.cos(theta_m) - x_rel * math.sin(theta_m)
                y_cam_world = anchor.y + z_rel * math.sin(theta_m) + x_rel * math.cos(theta_m)

                # Camera heading:
                # Normal of marker seen in camera frame is R_cm[:, 2].
                yaw_cam = wrap_angle(anchor.yaw_rad + math.atan2(R_cm[0, 2], R_cm[2, 2]))

                # Robot pose origin = lens position minus the lens offset rotated by the heading (offset 0 until measured)
                fwd, left = self.camera_offset
                x_cam_world -= fwd * math.cos(yaw_cam) - left * math.sin(yaw_cam)
                y_cam_world -= fwd * math.sin(yaw_cam) + left * math.cos(yaw_cam)

                # Filter update (alpha blend with range falloff beyond 0.8 m)
                base_alpha = float(np.clip(alpha, 0.0, 1.0))
                near_range_m = 0.8
                if det.distance_m > near_range_m:
                    range_decay = max(
                        0.0,
                        (self.max_marker_distance_m - det.distance_m) / (self.max_marker_distance_m - near_range_m),
                    )
                else:
                    range_decay = 1.0
                effective_alpha = base_alpha * range_decay

                if effective_alpha <= 0.0:
                    continue

                d_theta = angle_diff(yaw_cam, self.pose.theta)
                # Outlier jump rejection: once tracking is established, reject erratic heading jumps > 25 deg.
                # Without a way back a heading drift past the gate would lock every later correction out, so
                # RECOVER_FRAMES rejected views that agree with each other re-anchor the heading (snap, not blend),
                # but only from 2+ markers or a moving robot: a planar marker's pose ambiguity repeats for a static view.
                recover = False
                if self.corrections_count >= 3 and abs(d_theta) > HEADING_GATE_RAD:
                    self._rejected_yaws.append((yaw_cam, det.marker_id, self.pose.x, self.pose.y, self.pose.theta))
                    views = list(self._rejected_yaws)
                    moved = max(math.hypot(a[2] - b[2], a[3] - b[3]) for a in views for b in views) >= RECOVER_MOVE_M
                    turned = max(abs(angle_diff(a[4], b[4])) for a in views for b in views) >= RECOVER_TURN_RAD
                    if (len(views) < RECOVER_FRAMES
                            or any(abs(angle_diff(v[0], yaw_cam)) > RECOVER_AGREE_RAD for v in views)
                            or not (len({v[1] for v in views}) >= 2 or moved or turned)):
                        continue
                    recover = True
                    logger.warning("heading re-anchored by %d agreeing marker views: dead reckoning was %.0f deg off",
                                   RECOVER_FRAMES, math.degrees(d_theta))
                self._rejected_yaws.clear()

                new_x = (1.0 - effective_alpha) * self.pose.x + effective_alpha * x_cam_world
                new_y = (1.0 - effective_alpha) * self.pose.y + effective_alpha * y_cam_world
                new_theta = yaw_cam if recover else wrap_angle(self.pose.theta + effective_alpha * d_theta)

                self.pose = RobotPose(x=new_x, y=new_y, theta=new_theta, t=self.pose.t)
                self.corrections_count += 1
                break

        return self.pose, detections
