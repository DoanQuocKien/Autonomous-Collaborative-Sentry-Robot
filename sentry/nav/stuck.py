"""Stuck detection from the camera image alone (no encoders, the gyro is faulty): while a drive command is sent the picture must change.

  gauge = MotionGauge(); score = gauge.push(t, frame_bgr)      # None until a frame at least span_s old exists
  score = mean absolute grey difference (0-255) between the newest frame and the one about span_s earlier, on a 1/8 size picture.

A robot pressed into a wall or corner spins its wheels and the picture stays still: score near the sensor noise. A person walking in view
raises the score (the robot is then judged NOT stuck: the safe error). A blank wall seen from close gives a low score too: backing off is right.
"""
from collections import deque

import numpy as np


class MotionGauge:
    def __init__(self, span_s=0.5, step=8):
        self.span_s, self.step = span_s, step
        self._frames = deque()                       # (t, small grey float32)

    def push(self, t, frame_bgr):
        g = frame_bgr[::self.step, ::self.step].astype(np.float32).mean(axis=2)
        score = None
        for t0, g0 in self._frames:                  # newest frame that is at least span_s old
            if t - t0 >= self.span_s:
                score = float(np.abs(g - g0).mean())
            else:
                break
        self._frames.append((t, g))
        while len(self._frames) > 1 and t - self._frames[1][0] >= self.span_s:   # drop frames older than the baseline in use
            self._frames.popleft()
        return score


class StuckDetector:
    """stuck = a drive command has been sent for span_s + hold_s AND the image score stayed below noise + margin for hold_s.
    noise: the score of a still scene on THIS robot's camera (measure it at the start with set_noise; the new robot reads about 1.9, the old one 1.1)."""

    def __init__(self, margin=0.8, hold_s=1.0, span_s=0.5, v_min=0.3):
        self.margin, self.hold_s, self.span_s, self.v_min = margin, hold_s, span_s, v_min
        self.noise = None
        self._drive_since = self._low_since = None

    def set_noise(self, scores):
        s = sorted(scores)
        self.noise = s[len(s) // 2]                       # median of a still scene
        return self.noise

    def update(self, t, score, v_cmd):
        """-> True once, when stuck is declared (state resets, so the caller backs off instead of being told again every frame)."""
        if self.noise is None or v_cmd < self.v_min:
            self._drive_since = self._low_since = None
            return False
        if self._drive_since is None:
            self._drive_since = t
        if score is None or score >= self.noise + self.margin:
            self._low_since = None
            return False
        if self._low_since is None:
            self._low_since = t
        if t - self._low_since >= self.hold_s and t - self._drive_since >= self.span_s + self.hold_s:
            self._drive_since = self._low_since = None
            return True
        return False
