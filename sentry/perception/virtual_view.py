"""Render the robot's fisheye frame as the flat, narrow-lens view the ESP32 tower has of the same door.

WHY (2026-12-12): the ESP32 handshake needs reference frames of the door as the tower sees it. Hand-captured references break whenever the tower is re-attached at another angle,
but the robot already stands centred on the door at the stand-off. Sweeping the virtual field of view and up-tilt of one robot frame against the ESP32's frontal references gave
144 inliers at 40 deg / +20 deg (122 at 50 deg / +20 deg) against 16 for other views of the room (threshold 27); wide views (80-90 deg) and no tilt gave 17-45.
The ESP32's real field of view is not calibrated: 45 deg and +20 deg are matched values, so they stay knobs (see tools.deploy_live --hs-hfov / --hs-pitch).
Pitch > 0 looks up (the tower sits low and aims up at the door).
"""
import json
import math

import cv2
import numpy as np


def load_fisheye(path="calib/camera.json"):
    cam = json.load(open(path))
    return np.array(cam["K"], dtype=np.float64), np.array(cam["D"], dtype=np.float64).reshape(4, 1), tuple(cam["image_size"])


def render_esp_view(frame_bgr, K, D, hfov_deg=45.0, pitch_deg=20.0, yaw_deg=0.0, size=(640, 480)):
    """Pinhole view (width, height = size) of an equidistant-fisheye frame, rotated up by pitch_deg and right by yaw_deg. Rays outside the fisheye image come out black."""
    w, h = size
    f = (w / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
    u, v = np.meshgrid(np.arange(w), np.arange(h))
    rays = np.stack([(u - w / 2.0) / f, (v - h / 2.0) / f, np.ones((h, w))], -1).reshape(-1, 3)
    a, b = math.radians(pitch_deg), math.radians(yaw_deg)
    rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    rays = rays @ (ry @ rx).T
    pix, _ = cv2.fisheye.projectPoints(rays.reshape(-1, 1, 3), np.zeros(3), np.zeros(3), K, D)
    pix = pix.reshape(h, w, 2).astype(np.float32)
    return cv2.remap(frame_bgr, pix[..., 0], pix[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
