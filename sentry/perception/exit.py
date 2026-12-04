"""Observed ESP32 door crossing by a re-ID-matched target. No motor I/O.

The gate is calibrated in normalized *raw image* coordinates. It is an image
crossing, not floor ranging. Disappearance, loss of identity and stream gaps
never imply an exit. One instance watches one explicitly selected target.
"""
from collections import deque
from dataclasses import dataclass
import math

import numpy as np

from .reid import normalize


@dataclass(frozen=True)
class DoorGate:
    start: tuple
    end: tuple
    inside: tuple
    endpoint_margin: float = .05

    def __post_init__(self):
        for p in (self.start, self.end, self.inside):
            if len(p) != 2 or not all(math.isfinite(v) and 0 <= v <= 1 for v in p):
                raise ValueError('gate points must be normalized raw-image (x,y)')
        if not math.isfinite(self.endpoint_margin) or not 0 <= self.endpoint_margin <= .25:
            raise ValueError('invalid endpoint margin')
        a, b, c = map(lambda p: np.asarray(p, float), (self.start, self.end, self.inside))
        d = b-a
        cross = d[0]*(c-a)[1]-d[1]*(c-a)[0]
        if np.linalg.norm(d) < 1e-6 or abs(cross) < 1e-6:
            raise ValueError('nonzero gate and an off-line inside point required')

    def locate(self, point):
        a, b, c, p = map(lambda v: np.asarray(v, float), (self.start, self.end, self.inside, point))
        axis = b-a
        length = float(np.linalg.norm(axis))
        normal = np.array([-axis[1], axis[0]])/length
        if (c-a) @ normal < 0:
            normal = -normal
        along = float((p-a) @ axis / length**2)
        return float((p-a) @ normal), -self.endpoint_margin <= along <= 1+self.endpoint_margin


@dataclass(frozen=True)
class ExitSettings:
    similarity: float = .70
    identity_margin: float = .05
    confidence: float = .25
    confirm_frames: int = 3
    window_s: float = 2.0
    max_gap_s: float = .6
    hysteresis: float = .03
    min_displacement: float = .08
    min_speed: float = .03
    anchor: str = 'bbox_center'

    def __post_init__(self):
        if self.anchor not in ('bbox_center', 'top_center'):
            raise ValueError('anchor must be bbox_center or top_center')
        if not -1 <= self.similarity <= 1 or not 0 < self.identity_margin <= 2 or not 0 <= self.confidence <= 1:
            raise ValueError('invalid identity/confidence limits')
        if type(self.confirm_frames) is not int or self.confirm_frames < 2:
            raise ValueError('at least two confirmation frames required')
        if any(not math.isfinite(v) or v <= 0 for v in
               (self.window_s, self.max_gap_s, self.hysteresis, self.min_displacement, self.min_speed)):
            raise ValueError('positive finite motion/time limits required')
        if self.max_gap_s > self.window_s or self.min_displacement < 2*self.hysteresis:
            raise ValueError('gap/window and crossing hysteresis inconsistent')


@dataclass(frozen=True)
class ExitEvent:
    t: float
    target_id: str
    track_id: int
    epoch: int
    similarity: float
    displacement: float
    duration_s: float
    name: str = 'TARGET_EXITED'


def door_anchor(box, frame_size, anchor):
    """Top centre stays usable when the bottom is clipped. Calibrate the gate for that anchor."""
    width, height = frame_size
    x1, y1, x2, y2 = box
    if not (0 < x1 < x2 < width and 0 < y1 < y2 <= height):
        return None
    if anchor == 'top_center':
        return ((x1+x2)/(2*width), y1/height)
    if y2 == height:
        return None
    return ((x1+x2)/(2*width), (y1+y2)/(2*height))


class ExitDetector:
    def __init__(self, gate, settings=None):
        self.gate, self.s = gate, settings or ExitSettings()
        self.target_id = self.reference = self.model_id = None
        self.reset()

    def reset(self):
        self.history = deque(maxlen=256)
        self.key = self.last_t = self.last_seq = self.stream = None
        self.fired = False
        self.reason = 'unconfigured'

    def set_target(self, target_id, vector, model_id):
        if not isinstance(target_id, str) or not target_id or not isinstance(model_id, str) or not model_id:
            raise ValueError('explicit target identity and model/hash required')
        self.reference, self.model_id, self.target_id = normalize(vector).copy(), model_id, target_id
        self.reset()

    def _abstain(self, reason):
        self.history.clear()
        self.key = None
        self.reason = reason
        return None

    def update(self, result, frame_size, seq, reconnects=0):
        """Consume PersonTracker's currently observed tracks, with fresh embeddings.

        ByteTrack IDs and cached lock results are not identity evidence. The
        same model/hash as the Phase 2 target reference is mandatory.
        """
        if self.reference is None:
            raise ValueError('set the active target before processing')
        if not math.isfinite(result.t) or type(seq) is not int or seq < 0:
            raise ValueError('finite timestamp and nonnegative sequence required')
        size = tuple(frame_size)
        if len(size) != 2 or any(type(v) is not int or v < 1 for v in size):
            raise ValueError('integer (width,height) required')
        if result.model_id != self.model_id:
            self._abstain('model_mismatch')
            raise ValueError('reference and observation model/hash differ')
        stream = (result.epoch, reconnects, size)
        discontinuity = (self.last_t is not None and (result.t <= self.last_t or result.t-self.last_t > self.s.max_gap_s)
                         or self.last_seq is not None and seq <= self.last_seq
                         or self.stream is not None and stream != self.stream)
        duplicate = self.last_t == result.t or self.last_seq == seq
        self.last_t, self.last_seq, self.stream = result.t, seq, stream
        if discontinuity:
            self._abstain('stream_discontinuity')
            if duplicate:
                return None
        if self.fired:
            self.reason = 'already_emitted'
            return None
        width, height = size
        scores = []
        for p in result.tracks:
            if (p.epoch != result.epoch or p.embedding is None or not math.isfinite(p.confidence)
                    or not self.s.confidence <= p.confidence <= 1):
                continue
            b = p.xyxy
            if len(b) != 4 or not all(math.isfinite(v) for v in b) or not (0 <= b[0] < b[2] <= width and 0 <= b[1] < b[3] <= height):
                continue
            scores.append((float(np.clip(self.reference @ normalize(p.embedding), -1, 1)), p))
        scores.sort(key=lambda pair: pair[0], reverse=True)
        if not scores or scores[0][0] < self.s.similarity:
            return self._abstain('identity_unconfirmed')
        if len(scores) > 1 and scores[0][0]-scores[1][0] < self.s.identity_margin:
            return self._abstain('identity_ambiguous')
        score, person = scores[0]
        anchor = door_anchor(person.xyxy, size, self.s.anchor)
        if anchor is None:
            return self._abstain('target_box_clipped')
        distance, in_portal = self.gate.locate(anchor)
        if not in_portal:
            return self._abstain('outside_portal')
        if person.key != self.key:
            self.history.clear()
            self.key = person.key
        while self.history and result.t-self.history[0][0] > self.s.window_s:
            self.history.popleft()
        self.history.append((result.t, distance))
        self.reason = 'observing'
        if len(self.history) < self.s.confirm_frames or distance > -self.s.hysteresis:
            return None
        for start_t, start_d in self.history:
            duration, movement = result.t-start_t, start_d-distance
            if (start_d >= self.s.hysteresis and duration > 0 and movement >= self.s.min_displacement
                    and movement/duration >= self.s.min_speed):
                self.fired, self.reason = True, 'observed_outward_crossing'
                return ExitEvent(result.t, self.target_id, person.track_id, person.epoch, score, movement, duration)
        return None
