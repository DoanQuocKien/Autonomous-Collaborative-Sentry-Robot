import math

import cv2
import numpy as np

from sentry.perception.camera import CameraGeometry
from sentry.perception.person_tilt import PersonTilt, person_pitch

CAM = {"K": [[309.6, 0, 285.8], [0, 306.2, 239.1], [0, 0, 1]], "D": [-0.0329, 0.0005, -0.0064, 0.0017], "image_size": [640, 480]}


def geometry(pitch, roll=0.0):
    return CameraGeometry(CAM, {"H_cam_m": 0.1, "pitch_down_deg": pitch, "camera_roll_deg": roll, "passed": True})


def raw_px(g, fwd, left, up):
    """world point (forward, left, height above the floor) -> raw fisheye pixel; inverse of CameraGeometry.ground_point."""
    cp, sp, cr, sr = math.cos(g.pitch), math.sin(g.pitch), math.cos(g.roll), math.sin(g.roll)
    rt, dn = -left, g.height_m - up
    zc, yc = cp * fwd + sp * dn, -sp * fwd + cp * dn
    a, b = rt / zc * g.K[0, 0], yc / zc * g.K[1, 1]
    du, dv = cr * a - sr * b, sr * a + cr * b
    n = np.array([[[du / g.K[0, 0], dv / g.K[1, 1]]]])
    return cv2.fisheye.distortPoints(n, g.K, g.D)[0, 0]


def person(g, fwd, left, stature=1.70, shoulder=1.40, hip=0.90, offset=3.5):
    """box + keypoints of a person standing upright; the box bottom sits `offset` px below the feet (as the detector's does)."""
    foot, top = raw_px(g, fwd, left, 0.0), raw_px(g, fwd, left, stature)
    kxy = np.zeros((17, 2))
    kxy[[5, 6]] = raw_px(g, fwd, left, shoulder)
    kxy[[11, 12]] = raw_px(g, fwd, left, hip)
    return (foot[0] - 30, top[1], foot[0] + 30, foot[1] + offset), kxy, np.ones(17)


def test_pitch_recovered_and_seated_rejected():
    truth = geometry(-10.0)
    for d in (1.5, 2.0, 3.0):
        e = person_pitch(geometry(-2.0), *person(truth, d, 0.2))         # the start pitch does not matter, only the person
        assert e is not None and abs(e["pitch_deg"] + 10.0) < 0.1 and abs(e["distance_m"] - math.hypot(d, 0.2)) < 0.03
    # seated: head 1.20 m, trunk still 0.50 m -> the two priors disagree by degrees
    assert person_pitch(geometry(-10.0), *person(truth, 2.0, 0.0, stature=1.20, shoulder=1.00, hip=0.50)) is None


def test_filter_fits_roll_from_several_bearings():
    truth = geometry(-10.0, roll=2.0)
    g = geometry(-9.0)                                                   # stale session pitch, roll unknown (0)
    tilt = PersonTilt(g)
    for i in range(30):
        tilt.update(*person(truth, 2.0 + 0.03 * i, (-1.0, 0.0, 1.0)[i % 3]))
    assert abs(tilt.roll_deg - 2.0) < 0.3 and abs(tilt.pitch_deg + 10.0) < 0.15
    assert abs(math.degrees(g.pitch) + 10.0) < 0.15                      # applied to the geometry
