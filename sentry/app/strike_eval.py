"""False-trigger and strike-evaluation harness (`Implementation Plan.md` §4.3, Week 8).

Evaluates strike detection false-trigger rate on normal walking (and optional
onset recall/latency when D4 lunge labels are supplied), gating raw detections
through both the `StateMachine` (`EVADE` + `evade_cooldown_s`) and `EvasionOverride`.

Pure CPU logic: works offline on synthetic trajectories, recorded JSONL
predictions, or any pluggable detector callable (e.g. `sentry.perception.pose`).
"""
from collections import deque
from dataclasses import dataclass, replace
import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from sentry.app.state_machine import State, StateMachine, StateMachineConfig
from sentry.config import load as load_config
from sentry.nav.evasion import EvasionOverride


@dataclass(frozen=True)
class StrikeEvalConfig:
    strike_area_growth: float = 0.40
    strike_window_s: float = 0.10
    min_bbox_area_px2: float = 400.0
    evade_duration_s: float = 0.40
    evade_cooldown_s: float = 1.00
    max_false_triggers_per_5min: float = 1.0
    min_neg_duration_s: float = 600.0
    min_recall: float = 0.90
    max_latency_ms: float = 150.0
    max_sample_gap_s: float = 1.0

    def __post_init__(self):
        values = (self.strike_area_growth, self.strike_window_s, self.min_bbox_area_px2,
                  self.evade_duration_s, self.min_neg_duration_s, self.max_latency_ms, self.max_sample_gap_s)
        if any(isinstance(v, bool) or not math.isfinite(v) or v <= 0 for v in values):
            raise ValueError('positive finite evaluation thresholds required')
        if (isinstance(self.evade_cooldown_s, bool) or not math.isfinite(self.evade_cooldown_s) or self.evade_cooldown_s < 0
                or isinstance(self.max_false_triggers_per_5min, bool) or not math.isfinite(self.max_false_triggers_per_5min) or self.max_false_triggers_per_5min < 0
                or isinstance(self.min_recall, bool) or not 0 <= self.min_recall <= 1):
            raise ValueError('invalid evaluation limits')

    @classmethod
    def from_toml(cls, cfg: Optional[Dict[str, Any]] = None) -> "StrikeEvalConfig":
        raw = load_config() if cfg is None else cfg
        t = raw.get("thresholds", {})
        sm = raw.get("state_machine", {})
        st = raw.get("strike", {})
        return cls(
            strike_area_growth=float(t.get("strike_area_growth", 0.40)),
            strike_window_s=float(t.get("strike_window_s", 0.10)),
            min_bbox_area_px2=float(st.get("min_bbox_area_px2", 400.0)),
            evade_duration_s=float(t.get("evade_duration_s", 0.40)),
            evade_cooldown_s=float(sm.get("evade_cooldown_s", 1.00)),
        )


def bbox_area(bbox: Optional[Sequence[float]]) -> float:
    if bbox is None or len(bbox) != 4:
        return 0.0
    x1, y1, x2, y2 = (float(v) for v in bbox)
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        return 0.0
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


class BboxStrikeBaseline:
    """Reference timestamp-windowed `dA/A > strike_area_growth` detector for T0/baseline checks.

    Uses elapsed timestamps (`strike_window_s`), never frame counts. Replaced or
    wrapped by HNHL's `sentry/perception/pose.py` lunge detector when integrated.
    """

    def __init__(
        self,
        area_growth: float = 0.40,
        window_s: float = 0.10,
        min_area_px2: float = 400.0,
    ):
        if not (math.isfinite(area_growth) and area_growth > 0.0):
            raise ValueError(f"area_growth must be finite and > 0, got {area_growth!r}")
        if not (math.isfinite(window_s) and window_s > 0.0):
            raise ValueError(f"window_s must be finite and > 0, got {window_s!r}")
        self.area_growth = float(area_growth)
        self.window_s = float(window_s)
        self.min_area_px2 = float(min_area_px2)
        self._hist: deque = deque()
        self._last_t: Optional[float] = None
        self._last_key: Optional[Tuple[Any, Any]] = None

    def reset(self) -> None:
        self._hist.clear()
        self._last_t = None
        self._last_key = None

    def __call__(self, t: float, sample: Dict[str, Any]) -> bool:
        raw_cue = sample.get("t_cap", t)
        if isinstance(raw_cue, bool) or not isinstance(raw_cue, (int, float)) or not math.isfinite(raw_cue):
            self.reset()
            raise ValueError("finite numeric timestamp required")
        cue_t = float(raw_cue)
        key = (sample.get("epoch", 0), sample.get("track_id", 0))
        is_dup = self._last_t is not None and cue_t == self._last_t
        if self._last_key is not None and key != self._last_key:
            self._hist.clear()
        if self._last_t is not None and cue_t <= self._last_t:
            self._hist.clear()
        self._last_t = cue_t
        self._last_key = key
        if is_dup:
            return False

        area = bbox_area(sample.get("bbox"))
        if area < self.min_area_px2:
            self._hist.clear()
            return False
        cutoff = cue_t - (self.window_s + 1e-6)
        while self._hist and self._hist[0][0] < cutoff:
            self._hist.popleft()
        triggered = False
        for t_prev, a_prev in self._hist:
            if cue_t > t_prev and a_prev >= self.min_area_px2:
                if (area - a_prev) / a_prev > self.area_growth:
                    triggered = True
                    break
        self._hist.append((cue_t, area))
        return triggered


def _normalize_sample(item: Any) -> Dict[str, Any]:
    if isinstance(item, dict):
        if "t" not in item:
            raise ValueError("sample dict must contain 't'")
        out = dict(item)
        out["t"] = float(out["t"])
        return out
    if isinstance(item, (tuple, list)) and len(item) == 2:
        t, payload = float(item[0]), item[1]
        if isinstance(payload, bool):
            return {"t": t, "strike": payload}
        return {"t": t, "bbox": payload}
    raise TypeError(f"unsupported sample type: {type(item).__name__}")


def _merge_intervals(intervals: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    cleaned = sorted((float(a), float(b)) for a, b in intervals if b > a)
    if not cleaned:
        return []
    merged = [cleaned[0]]
    for a, b in cleaned[1:]:
        pa, pb = merged[-1]
        if a <= pb:
            merged[-1] = (pa, max(pb, b))
        else:
            merged.append((a, b))
    return merged


def _in_intervals(t: float, intervals: Sequence[Tuple[float, float]]) -> bool:
    return any(a <= t <= b for a, b in intervals)


def _subtract_intervals(
    base: Sequence[Tuple[float, float]],
    excluded: Sequence[Tuple[float, float]],
) -> List[Tuple[float, float]]:
    result = list(base)
    for ex_a, ex_b in _merge_intervals(excluded):
        next_res: List[Tuple[float, float]] = []
        for a, b in result:
            if ex_b <= a or ex_a >= b:
                next_res.append((a, b))
            else:
                if ex_a > a:
                    next_res.append((a, ex_a))
                if ex_b < b:
                    next_res.append((ex_b, b))
        result = next_res
    return result


def evaluate_false_triggers(
    samples: Iterable[Any],
    *,
    detector: Optional[Callable[[float, Dict[str, Any]], bool]] = None,
    cfg: Optional[StrikeEvalConfig] = None,
    sm_cfg: Optional[StateMachineConfig] = None,
    negative_intervals: Optional[Sequence[Tuple[float, float]]] = None,
    exclude_onsets: Optional[Sequence[float]] = None,
    exclude_window: Tuple[float, float] = (-0.5, 1.5),
    episode_gap_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluate false triggers per minute and per 5 min on normal walking samples."""
    cfg = StrikeEvalConfig.from_toml() if cfg is None else cfg
    if sm_cfg is None:
        sm_cfg = replace(
            StateMachineConfig.from_toml(),
            evade_duration_s=cfg.evade_duration_s,
            evade_cooldown_s=cfg.evade_cooldown_s,
        )
    det = BboxStrikeBaseline(cfg.strike_area_growth, cfg.strike_window_s, cfg.min_bbox_area_px2) if detector is None else detector
    if hasattr(det, 'reset'):
        det.reset()
    ep_gap = cfg.evade_duration_s if episode_gap_s is None else float(episode_gap_s)
    if not (math.isfinite(ep_gap) and ep_gap >= 0.0):
        raise ValueError(f"episode_gap_s must be finite and >= 0, got {ep_gap!r}")

    norm = [_normalize_sample(s) for s in samples]
    if len(norm) < 2:
        raise ValueError("at least two samples are required to evaluate false-trigger rate")
    prev_t = None
    for s in norm:
        t = s["t"]
        if not math.isfinite(t):
            raise ValueError(f"sample timestamp must be finite, got {t!r}")
        if prev_t is not None and t < prev_t:
            raise ValueError(f"sample timestamps must be non-decreasing: {t} < {prev_t}")
        prev_t = t

    t_start, t_end = norm[0]["t"], norm[-1]["t"]
    active_intervals = _merge_intervals(negative_intervals) if negative_intervals is not None else [(t_start, t_end)]
    if exclude_onsets:
        pre, post = float(exclude_window[0]), float(exclude_window[1])
        ex = [(float(o) + pre, float(o) + post) for o in exclude_onsets]
        active_intervals = _subtract_intervals(active_intervals, ex)

    # Count only adjacent, actually observed samples within one epoch. Wall
    # time between two isolated rows is not ten minutes of observed walking.
    observed = []
    person_present_observed = []
    observed_with_person = []
    cadence_over_window = []
    gaps = 0
    cadence_ok = True
    for previous, current in zip(norm, norm[1:]):
        dt = current['t']-previous['t']
        if dt <= 0:
            continue
        cap_before = previous.get('t_cap')
        cap_after = current.get('t_cap')
        if cap_before is None and cap_after is None:
            capture_dt = dt
        elif (
            cap_before is not None
            and cap_after is not None
            and not isinstance(cap_before, bool)
            and not isinstance(cap_after, bool)
            and isinstance(cap_before, (int, float))
            and isinstance(cap_after, (int, float))
            and math.isfinite(cap_before)
            and math.isfinite(cap_after)
        ):
            capture_dt = float(cap_after) - float(cap_before)
        else:
            capture_dt = math.nan
        if (current.get('epoch', 0) != previous.get('epoch', 0) or dt > cfg.max_sample_gap_s+1e-6
                or not 0 < capture_dt <= cfg.max_sample_gap_s+1e-6):
            gaps += 1
            continue
        both_person_present = (
            ("bbox" not in previous or bbox_area(previous.get("bbox")) > 0.0)
            and ("bbox" not in current or bbox_area(current.get("bbox")) > 0.0)
            and previous.get("people_count", 1) == 1
            and current.get("people_count", 1) == 1
        )
        for a, b in active_intervals:
            left, right = max(a, previous['t']), min(b, current['t'])
            if right > left:
                seg_len = right - left
                observed.append((left, right))
                if both_person_present:
                    person_present_observed.append((left, right))
                if capture_dt > cfg.strike_window_s + 1e-6:
                    cadence_ok = False
                    cadence_over_window.append(seg_len)
                people = (previous.get('people_count'), current.get('people_count'))
                if all(type(n) is int and n > 0 for n in people):
                    observed_with_person.append(seg_len)
    duration_s = sum(b-a for a, b in observed)
    person_present_s = sum(b-a for a, b in person_present_observed)
    person_s = sum(observed_with_person)
    time_above_window_s = sum(cadence_over_window)

    # Shift machine start slightly before t_start to avoid exact-zero boundary issues
    sm = StateMachine(sm_cfg, initial_state=State.PURSUE, t0=t_start)
    sm.active_target = "eval_target"
    evasion = EvasionOverride(sm_cfg.evade_v, sm_cfg.evade_w, sm_cfg.evade_duration_s, sm_cfg.evade_cooldown_s)

    raw_strike_frames = 0
    false_trigger_episodes = 0
    last_raw_trigger_t: Optional[float] = None
    evade_entries = 0
    cooldown_suppressed = 0
    evade_timestamps: List[float] = []
    evaluated_samples = 0
    gating_disagreements = 0
    cur_epoch = norm[0].get("epoch", 0)
    person_triggers = 0

    for s in norm:
        t = s["t"]
        s_epoch = s.get("epoch", 0)
        if s_epoch != cur_epoch:
            cur_epoch = s_epoch
            sm = StateMachine(sm_cfg, initial_state=State.PURSUE, t0=t)
            sm.active_target = "eval_target"
            evasion = EvasionOverride(sm_cfg.evade_v, sm_cfg.evade_w, sm_cfg.evade_duration_s, sm_cfg.evade_cooldown_s)
            last_raw_trigger_t = None
        if sm.state == State.EVADE and t + 1e-9 >= sm.state_entered_t + sm_cfg.evade_duration_s:
            sm.tick(sm.state_entered_t + sm_cfg.evade_duration_s)
        sm.tick(t)
        if detector is not None:
            is_strike = bool(det(t, s))
        elif "strike" in s:
            is_strike = bool(s["strike"])
        else:
            is_strike = bool(det(t, s))

        if not _in_intervals(t, active_intervals):
            continue
        evaluated_samples += 1

        if not is_strike:
            continue

        raw_strike_frames += 1
        if last_raw_trigger_t is None or (t - last_raw_trigger_t) > ep_gap:
            false_trigger_episodes += 1
        last_raw_trigger_t = t

        ev_data = {}
        if "obstacle_side" in s and s["obstacle_side"] is not None:
            ev_data["obstacle_side"] = s["obstacle_side"]
        res = sm.handle_event("STRIKE", data=ev_data or None, t=t)
        ov_accepted = evasion.trigger(t, s.get("obstacle_bearing_rad"))
        sm_accepted = not res.ignored and res.transitioned and res.state == State.EVADE
        gating_disagreements += int(sm_accepted != ov_accepted)
        if ov_accepted:
            evade_entries += 1
            person_triggers += int(type(s.get('people_count')) is int and s['people_count'] > 0)
            evade_timestamps.append(round(t, 6))
        else:
            cooldown_suppressed += 1

    duration_min = duration_s / 60.0
    person_present_min = person_present_s / 60.0
    rate_per_min = evade_entries / duration_min if duration_min > 0 else None
    rate_per_5min = rate_per_min * 5.0 if rate_per_min is not None else None
    rate_per_5min_present = (evade_entries / person_present_min * 5.0) if person_present_min > 0 else None
    raw_ep_per_min = false_trigger_episodes / duration_min if duration_min > 0 else None
    limit_met = rate_per_5min is not None and rate_per_5min <= cfg.max_false_triggers_per_5min
    protocol_complete = duration_s+1e-6 >= cfg.min_neg_duration_s and cadence_ok and not gating_disagreements

    return {
        "samples_total": len(norm),
        "samples_evaluated": evaluated_samples,
        "duration_s": round(duration_s, 3),
        "duration_min": round(duration_min, 4),
        "person_present_duration_s": round(person_present_s, 3),
        "raw_strike_frames": raw_strike_frames,
        "false_trigger_episodes": false_trigger_episodes,
        "evade_entries": evade_entries,
        "cooldown_suppressed": cooldown_suppressed,
        "raw_episodes_per_min": round(raw_ep_per_min, 4) if raw_ep_per_min is not None else None,
        "false_triggers_per_min": round(rate_per_min, 4) if rate_per_min is not None else None,
        "false_triggers_per_5min": round(rate_per_5min, 4) if rate_per_5min is not None else None,
        "false_triggers_per_5min_person_present": (
            round(rate_per_5min_present, 4) if rate_per_5min_present is not None else None
        ),
        "unobserved_gap_count": gaps,
        "time_above_strike_window_s": round(time_above_window_s, 3),
        "cadence_supports_strike_window": bool(cadence_ok and duration_s > 0),
        "negative_s_over_capture_window": round(sum(cadence_over_window), 6),
        "person_detected_negative_s": person_s,
        "person_detected_false_triggers": person_triggers,
        "max_sample_gap_s": cfg.max_sample_gap_s,
        "gating_disagreements": gating_disagreements,
        "max_allowed_per_5min": cfg.max_false_triggers_per_5min,
        "limit_met": bool(limit_met),
        "protocol_complete": bool(protocol_complete),
        "t1_passed": bool(protocol_complete and limit_met),
        "trigger_timestamps": evade_timestamps,
    }


def evaluate_onsets(
    samples: Iterable[Any],
    onset_times: Sequence[float],
    *,
    detector: Optional[Callable[[float, Dict[str, Any]], bool]] = None,
    cfg: Optional[StrikeEvalConfig] = None,
    pre_tol_s: float = 0.15,
    post_tol_s: float = 0.60,
) -> Dict[str, Any]:
    """Match detected strike timestamps against labeled lunge onset timestamps for recall & delay."""
    cfg = StrikeEvalConfig.from_toml() if cfg is None else cfg
    det = BboxStrikeBaseline(cfg.strike_area_growth, cfg.strike_window_s, cfg.min_bbox_area_px2) if detector is None else detector
    if hasattr(det, 'reset'):
        det.reset()
    if any(not math.isfinite(v) or v < 0 for v in (pre_tol_s, post_tol_s)):
        raise ValueError('finite nonnegative onset matching tolerances required')

    triggers: List[float] = []
    last_hit = last_t = None
    last_epoch = None
    for item in samples:
        s = _normalize_sample(item)
        t = s["t"]
        if not math.isfinite(t) or last_t is not None and t < last_t:
            raise ValueError('finite nondecreasing sample timestamps required')
        if s.get('epoch', 0) != last_epoch:
            last_hit = None
        last_epoch, last_t = s.get('epoch', 0), t
        if detector is not None:
            hit = bool(det(t, s))
        elif "strike" in s:
            hit = bool(s["strike"])
        else:
            hit = bool(det(t, s))
        if hit:
            if last_hit is None or t - last_hit > cfg.evade_duration_s:
                triggers.append(t)
            last_hit = t

    onsets = sorted(float(o) for o in onset_times)
    if any(not math.isfinite(t) for t in onsets) or len(set(onsets)) != len(onsets):
        raise ValueError('unique finite onset times required')
    if not onsets:
        return {
            "total_onsets": 0,
            "matched_onsets": 0,
            "missed_onsets": 0,
            "recall": None,
            "recall_met": False,
            "delays_ms": [],
            "median_delay_ms": None,
            "p95_delay_ms": None,
        }

    delays_ms: List[float] = []
    matched_times = []
    matched = 0
    used = set()
    for onset in onsets:
        lo, hi = onset - pre_tol_s, onset + post_tol_s
        hits = [(i, tr) for i, tr in enumerate(triggers) if i not in used and lo <= tr <= hi]
        if hits:
            index, hit = hits[0]
            used.add(index)
            matched += 1
            matched_times.append(hit)
            delays_ms.append(round((hit - onset) * 1000.0, 2))

    recall = matched / len(onsets)
    return {
        "total_onsets": len(onsets),
        "matched_onsets": matched,
        "missed_onsets": len(onsets) - matched,
        "recall": round(recall, 4),
        "recall_met": recall >= cfg.min_recall,
        "delays_ms": delays_ms,
        "median_delay_ms": round(float(np.median(delays_ms)), 2) if delays_ms else None,
        "p95_delay_ms": round(float(np.percentile(delays_ms, 95)), 2) if delays_ms else None,
        "trigger_events": len(triggers),
        "matched_trigger_times": matched_times,
        "latency_scope": "annotated onset to offline detection; NOT capture-to-command latency",
    }


def _bbox_for_person(range_m: float, x_norm: float, width_px: int = 640, height_px: int = 480) -> Tuple[float, float, float, float]:
    """Simple pinhole projection of a 1.7 m x 0.45 m person at `range_m` and normalized x in [0, 1]."""
    fy = 360.0
    box_h = min(float(height_px), fy * 1.70 / max(0.5, range_m))
    box_w = fy * 0.45 / max(0.5, range_m)
    cx = x_norm * width_px
    cy = height_px * 0.52
    x1 = max(0.0, cx - box_w / 2.0)
    x2 = min(float(width_px), cx + box_w / 2.0)
    y1 = max(0.0, cy - box_h / 2.0)
    y2 = min(float(height_px), cy + box_h / 2.0)
    return (x1, y1, x2, y2)


def generate_synthetic_walking_stream(
    duration_s: float = 600.0,
    fps: float = 20.0,
    seed: int = 532,
    jitter_frac: float = 0.02,
) -> List[Dict[str, Any]]:
    """Generate a deterministic 10-min synthetic walking + hard-negative stream (D4 section 6 profile).

    Covers:
      - cross-view walking at 1.8..3.0 m
      - walking directly toward the robot at 1.25 m/s stopping at 1.2 m
      - standing/waving/bending width/height perturbations
      - realistic detector bbox jitter (`jitter_frac`)
    """
    rng = np.random.RandomState(seed)
    n = int(round(duration_s * fps)) + 1
    dt = 1.0 / fps
    samples: List[Dict[str, Any]] = []

    for i in range(n):
        t = round(i * dt, 4)
        phase = t % 60.0
        if phase < 20.0:
            # Walking across the room at 2.4 m
            r = 2.4
            x_norm = 0.5 + 0.30 * math.sin(2.0 * math.pi * phase / 20.0)
        elif phase < 36.0:
            # Hard negative: walk toward robot at 1.2 m/s (2.4 m -> 1.2 m), pause, walk back to 2.4 m
            sub = (phase - 20.0) % 8.0
            if sub < 1.0:
                r = 2.4 - 1.2 * sub
            elif sub < 3.0:
                r = 1.2
            elif sub < 4.5:
                r = 1.2 + 0.8 * (sub - 3.0)
            else:
                r = 2.4
            x_norm = 0.5
        elif phase < 50.0:
            # Standing / bending / waving between 2.4 m and 1.8 m (continuous at boundaries)
            u = (phase - 36.0) / 14.0
            r = 2.4 - 0.6 * (0.5 - 0.5 * math.cos(2.0 * math.pi * u))
            x_norm = 0.5 + 0.04 * math.sin(2.0 * math.pi * u)
        else:
            # Crossing paths at 2.4 m
            u = (phase - 50.0) / 10.0
            r = 2.4
            x_norm = 0.5 + 0.25 * math.sin(2.0 * math.pi * u)

        x1, y1, x2, y2 = _bbox_for_person(r, x_norm)
        w, h = x2 - x1, y2 - y1
        dw = float(rng.normal(0.0, jitter_frac)) * w
        dh = float(rng.normal(0.0, jitter_frac)) * h
        bbox = (
            max(0.0, x1 - dw / 2.0),
            max(0.0, y1 - dh / 2.0),
            min(640.0, x2 + dw / 2.0),
            min(480.0, y2 + dh / 2.0),
        )
        samples.append({"t": t, "bbox": bbox, "scenario": "synthetic_normal_walking"})
    return samples


def generate_synthetic_lunge_burst_stream(
    duration_s: float = 30.0,
    fps: float = 20.0,
    onset_times: Sequence[float] = (5.0, 15.0, 25.0),
) -> List[Dict[str, Any]]:
    """Generate a short stream containing fast lunge area-growth bursts at `onset_times`."""
    n = int(round(duration_s * fps)) + 1
    dt = 1.0 / fps
    samples: List[Dict[str, Any]] = []
    for i in range(n):
        t = round(i * dt, 4)
        r = 2.4
        for onset in onset_times:
            if onset <= t <= onset + 0.35:
                # Rapid forward commit from 2.4 m toward 1.1 m in 0.25 s
                prog = min(1.0, (t - onset) / 0.25)
                r = 2.4 - 1.3 * prog
                break
        samples.append({"t": t, "bbox": _bbox_for_person(r, 0.5)})
    return samples
