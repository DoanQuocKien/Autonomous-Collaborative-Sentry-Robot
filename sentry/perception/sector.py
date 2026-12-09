"""Departure sector classification from horizontal bounding-box drift (Spec §4.6, Implementation Plan §4.3).

Owner: kouun-rokku (KR).
Pure CPU logic for logging the horizontal drift of an entrant's bounding box
over up to 2.0 s on the ESP32-CAM stream -> Left ('L') / Center ('C') / Right ('R').
This provides an optional search prior for the room coverage planner (Week 9).
"""
from dataclasses import dataclass
from enum import Enum
import math
from typing import List, Optional, Sequence, Tuple, Union

from sentry.config import load


class DepartureSector(str, Enum):
    """Canonical departure sectors in camera frame coordinates."""
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    UNKNOWN = "unknown"


# Accepted aliases and shorthands
SECTOR_ALIASES = {
    "l": DepartureSector.LEFT.value,
    "left": DepartureSector.LEFT.value,
    "c": DepartureSector.CENTER.value,
    "center": DepartureSector.CENTER.value,
    "centre": DepartureSector.CENTER.value,
    "r": DepartureSector.RIGHT.value,
    "right": DepartureSector.RIGHT.value,
    "u": DepartureSector.UNKNOWN.value,
    "unknown": DepartureSector.UNKNOWN.value,
}

SECTOR_CODES = {
    DepartureSector.LEFT.value: "L",
    DepartureSector.CENTER.value: "C",
    DepartureSector.RIGHT.value: "R",
    DepartureSector.UNKNOWN.value: "U",
}


def normalize_sector(val: Union[str, DepartureSector, None]) -> str:
    """Normalize any sector name or code into 'left', 'center', 'right', or 'unknown'."""
    if val is None:
        return DepartureSector.UNKNOWN.value
    s = str(val).strip().lower()
    return SECTOR_ALIASES.get(s, DepartureSector.UNKNOWN.value)


def sector_code(val: Union[str, DepartureSector, None]) -> str:
    """Return single-letter code ('L', 'C', 'R', or 'U')."""
    norm = normalize_sector(val)
    return SECTOR_CODES.get(norm, "U")


def _is_finite_num(v) -> bool:
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))


@dataclass(frozen=True)
class SectorConfig:
    """Tunables for bounding-box horizontal drift classification."""
    window_s: float = 2.0
    drift_threshold: float = 0.08  # Fraction of frame width separating L/R from C
    min_points: int = 3           # Minimum points needed to evaluate drift

    def __post_init__(self):
        if not (_is_finite_num(self.window_s) and self.window_s > 0.0):
            raise ValueError(f"window_s must be positive and finite, got {self.window_s!r}")
        if not (_is_finite_num(self.drift_threshold) and self.drift_threshold >= 0.0):
            raise ValueError(f"drift_threshold must be >= 0 and finite, got {self.drift_threshold!r}")
        if isinstance(self.min_points, bool) or not isinstance(self.min_points, int) or self.min_points < 2:
            raise ValueError(f"min_points must be an integer >= 2, got {self.min_points!r}")

    @classmethod
    def from_toml(cls, cfg: Optional[dict] = None) -> "SectorConfig":
        """Load from config.toml [sector] section with fallbacks."""
        raw = load() if cfg is None else cfg
        sec = raw.get("sector", {})
        return cls(
            window_s=float(sec.get("window_s", 2.0)),
            drift_threshold=float(sec.get("drift_threshold", 0.08)),
            min_points=int(sec.get("min_points", 3)),
        )


@dataclass(frozen=True)
class TrajectoryPoint:
    """Single observation of an intruder bounding box."""
    t: float
    x: float  # Normalized horizontal center in [0.0, 1.0]
    y: float = 0.5
    bbox: Optional[Tuple[float, float, float, float]] = None


def _extract_raw_obs(obs) -> Tuple[float, float, float, bool]:
    """Extract (timestamp, raw_x_center, max_abs_coord, already_normalized) without per-point scaling."""
    if isinstance(obs, TrajectoryPoint):
        if obs.bbox is not None:
            x1, y1, x2, y2 = obs.bbox
            if not all(_is_finite_num(c) for c in (obs.t, x1, y1, x2, y2)):
                return float("nan"), float("nan"), 0.0, True
            xc = 0.5 * (float(x1) + float(x2))
            m = max(abs(float(x1)), abs(float(y1)), abs(float(x2)), abs(float(y2)))
            return float(obs.t), xc, m, False
        if not (_is_finite_num(obs.t) and _is_finite_num(obs.x)):
            return float("nan"), float("nan"), 0.0, True
        return float(obs.t), float(obs.x), abs(float(obs.x)), True

    if isinstance(obs, dict):
        raw_t = obs.get("t", obs.get("timestamp", 0.0))
        if not _is_finite_num(raw_t):
            return float("nan"), float("nan"), 0.0, False
        t = float(raw_t)
        if "bbox" in obs:
            x1, y1, x2, y2 = obs["bbox"]
            if not all(_is_finite_num(c) for c in (x1, y1, x2, y2)):
                return float("nan"), float("nan"), 0.0, False
            xc = (float(x1) + float(x2)) / 2.0
            m = max(abs(float(x1)), abs(float(y1)), abs(float(x2)), abs(float(y2)))
        elif "x_center" in obs:
            if not _is_finite_num(obs["x_center"]):
                return float("nan"), float("nan"), 0.0, False
            xc = float(obs["x_center"])
            m = abs(xc)
        elif "x" in obs:
            if not _is_finite_num(obs["x"]):
                return float("nan"), float("nan"), 0.0, False
            xc = float(obs["x"])
            m = abs(xc)
        else:
            raise ValueError(f"Dictionary observation missing x or bbox: {obs}")
        return t, xc, m, False

    if isinstance(obs, (tuple, list)):
        if len(obs) == 2:
            raw_t, val = obs
            if not _is_finite_num(raw_t):
                return float("nan"), float("nan"), 0.0, False
            t = float(raw_t)
            if isinstance(val, (tuple, list)) and len(val) == 4:
                x1, y1, x2, y2 = val
                if not all(_is_finite_num(c) for c in (x1, y1, x2, y2)):
                    return float("nan"), float("nan"), 0.0, False
                xc = (float(x1) + float(x2)) / 2.0
                m = max(abs(float(x1)), abs(float(y1)), abs(float(x2)), abs(float(y2)))
            else:
                if not _is_finite_num(val):
                    return float("nan"), float("nan"), 0.0, False
                xc = float(val)
                m = abs(xc)
            return t, xc, m, False
        if len(obs) >= 3:
            raw_t, x_val, y_val = obs[0], obs[1], obs[2]
            if not (_is_finite_num(raw_t) and _is_finite_num(x_val)):
                return float("nan"), float("nan"), 0.0, False
            t = float(raw_t)
            xc = float(x_val)
            m = max(abs(xc), abs(float(y_val)) if _is_finite_num(y_val) else 0.0)
            return t, xc, m, False
        raise ValueError(f"Unrecognized observation tuple shape: {obs}")

    raise TypeError(f"Unsupported observation type: {type(obs)}")


def _extract_x_center(obs, frame_width: Optional[float] = None) -> Tuple[float, float]:
    """Extract (timestamp, normalized_x_center) from various observation shapes."""
    t, xc, m, already_norm = _extract_raw_obs(obs)
    if not already_norm and frame_width is not None and frame_width > 2.0 and m > 2.0:
        xc = xc / float(frame_width)
    return float(t), float(xc)


def classify_sector(
    observations: Sequence,
    config: Optional[SectorConfig] = None,
    frame_width: Optional[float] = 640.0,
) -> Tuple[str, float]:
    """Classify departure sector from horizontal drift over the configured time window.

    Returns:
        (sector_name, drift_value): where sector_name is 'left', 'center', 'right',
        or 'unknown', and drift_value is the normalized horizontal delta (x_end - x_start).
    """
    cfg = SectorConfig.from_toml() if config is None else config

    if not observations:
        return DepartureSector.UNKNOWN.value, 0.0

    effective_fw = float(frame_width) if (frame_width is not None and _is_finite_num(frame_width) and frame_width > 0.0) else 640.0
    raw_items: List[Tuple[float, float, float, bool]] = []
    for obs in observations:
        t, xc, m, already_norm = _extract_raw_obs(obs)
        if math.isfinite(t) and math.isfinite(xc):
            raw_items.append((t, xc, m, already_norm))

    if not raw_items:
        return DepartureSector.UNKNOWN.value, 0.0

    # Decide pixel-vs-normalized coordinate space uniformly across the whole trajectory
    # so left-edge pixel centers (<= 1.0 px) or slight normalized overshoots (e.g. 1.02) never split scales.
    raw_non_norm = [it for it in raw_items if not it[3]]
    is_pixel_space = any(it[2] > 2.0 for it in raw_non_norm)
    if is_pixel_space:
        max_raw_x = max(abs(it[1]) for it in raw_non_norm)
        scale = effective_fw if effective_fw > 2.0 else max(640.0, max_raw_x)
        if max_raw_x > scale:
            scale = max_raw_x
        parsed = [(t, (xc if already_norm else xc / scale)) for t, xc, _, already_norm in raw_items]
    else:
        parsed = [(t, xc) for t, xc, _, _ in raw_items]

    parsed.sort(key=lambda item: item[0])

    t0 = parsed[0][0]
    t_limit = t0 + cfg.window_s

    # Filter observations to the observation window [t0, t0 + window_s]
    windowed = [p for p in parsed if p[0] <= t_limit + 1e-6]
    if len(windowed) < cfg.min_points:
        # If not enough windowed points, take up to min_points from all available if possible
        if len(parsed) >= cfg.min_points:
            windowed = parsed[: cfg.min_points]
        elif len(parsed) >= 2:
            windowed = parsed
        else:
            # Single observation: cannot evaluate drift
            return DepartureSector.UNKNOWN.value, 0.0

    # Robust drift calculation:
    # If we have at least 4 points, compare medians of the first quarter/half vs last quarter/half
    # or use robust linear fit to suppress detection jitter
    k = max(1, len(windowed) // 3)
    start_xs = [p[1] for p in windowed[:k]]
    end_xs = [p[1] for p in windowed[-k:]]

    x_start = sum(start_xs) / len(start_xs)
    x_end = sum(end_xs) / len(end_xs)
    drift = x_end - x_start

    # Also compute linear slope over time as verification
    if len(windowed) >= 3 and (windowed[-1][0] - windowed[0][0]) > 1e-4:
        dt = windowed[-1][0] - windowed[0][0]
        # Sum of least squares slope
        t_mean = sum(p[0] for p in windowed) / len(windowed)
        x_mean = sum(p[1] for p in windowed) / len(windowed)
        denom = sum((p[0] - t_mean) ** 2 for p in windowed)
        if denom > 1e-9:
            slope = sum((p[0] - t_mean) * (p[1] - x_mean) for p in windowed) / denom
            slope_drift = slope * dt
            # Average robust start/end delta and linear projection for smooth drift estimate
            drift = 0.5 * (drift + slope_drift)

    if drift < -cfg.drift_threshold:
        return DepartureSector.LEFT.value, float(drift)
    elif drift > cfg.drift_threshold:
        return DepartureSector.RIGHT.value, float(drift)
    else:
        return DepartureSector.CENTER.value, float(drift)


class SectorTracker:
    """Streaming stateful tracker for logging entrant horizontal drift over time."""

    def __init__(
        self,
        config: Optional[SectorConfig] = None,
        frame_width: Optional[float] = 640.0,
        frame_height: Optional[float] = 480.0,
    ):
        self.cfg = SectorConfig.from_toml() if config is None else config
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.points: List[TrajectoryPoint] = []
        self._finalized: bool = False
        self._cached_sector: str = DepartureSector.UNKNOWN.value
        self._cached_drift: float = 0.0

    def update(
        self,
        bbox: Tuple[float, float, float, float],
        t: float,
    ) -> str:
        """Add bounding box observation (x1, y1, x2, y2) at timestamp t."""
        if not _is_finite_num(t):
            raise ValueError(f"Timestamp must be finite, got {t!r}")

        x1, y1, x2, y2 = bbox
        if not all(_is_finite_num(c) for c in (x1, y1, x2, y2)):
            raise ValueError(f"Bounding box coordinates must be finite numbers, got {bbox!r}")
        x1, y1, x2, y2 = float(x1), float(y1), float(x2), float(y2)
        if x2 < x1 or y2 < y1:
            raise ValueError(f"Invalid bbox dimensions: {bbox}")

        if self._finalized:
            return self._cached_sector

        center_x = (x1 + x2) / 2.0
        center_y = (y1 + y2) / 2.0
        fw = float(self.frame_width) if self.frame_width else 1.0
        fh = float(self.frame_height) if getattr(self, "frame_height", None) else 480.0
        is_px = max(abs(x1), abs(y1), abs(x2), abs(y2)) > 2.0

        xc = (center_x / fw) if (fw > 2.0 and is_px) else center_x
        yc = (center_y / fh) if (fh > 2.0 and is_px) else center_y

        pt = TrajectoryPoint(t=float(t), x=float(xc), y=float(yc), bbox=(x1, y1, x2, y2))
        self.points.append(pt)

        # Re-evaluate sector
        sec, drift = classify_sector(self.points, config=self.cfg, frame_width=self.frame_width)
        self._cached_sector = sec
        self._cached_drift = drift

        if self.elapsed_s >= self.cfg.window_s and len(self.points) >= self.cfg.min_points:
            self._finalized = True

        return self._cached_sector

    @property
    def elapsed_s(self) -> float:
        if not self.points:
            return 0.0
        ts = [p.t for p in self.points]
        return max(0.0, max(ts) - min(ts))

    @property
    def is_finalized(self) -> bool:
        return self._finalized or (self.elapsed_s >= self.cfg.window_s and len(self.points) >= self.cfg.min_points)

    def finalize(self) -> str:
        """Manually finalize tracking and lock sector estimate."""
        sec, drift = classify_sector(self.points, config=self.cfg, frame_width=self.frame_width)
        self._cached_sector = sec
        self._cached_drift = drift
        self._finalized = True
        return self._cached_sector

    @property
    def sector(self) -> str:
        return self._cached_sector

    @property
    def drift(self) -> float:
        return self._cached_drift

    @property
    def code(self) -> str:
        return sector_code(self._cached_sector)

    def reset(self) -> None:
        self.points.clear()
        self._finalized = False
        self._cached_sector = DepartureSector.UNKNOWN.value
        self._cached_drift = 0.0
