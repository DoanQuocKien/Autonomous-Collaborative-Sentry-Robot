"""Target FIFO queue for managing intruder records across Phases 2 and 3.

Author: kouun-rokku (KR). Phase 2 live integration owner: HuynhNguyenHoaiLoc (HNHL, #114).
Spec §4.4: "A full-body crop is passed to OSNet to generate an appearance feature
vector (a_target). The intruder is pushed to a First-In, First-Out (FIFO) queue Q.
The JetBot is signaled to engage."
Spec §4.6: "If the path ends without a match, T2 is removed from Q (the event is
logged with timestamp and snapshot) and the JetBot continues with the next target in Q,
or returns to standby if Q is empty."
Implementation Plan §4.3 & §5 (Week 4):
"app/target_queue.py: FIFO of intruder records (id, face embedding, appearance vector,
sector, snapshot path, timestamps)."
"""
from collections import deque
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Sequence, Union

import numpy as np

from sentry.app.state_machine import Event
from sentry.perception.sector import DepartureSector, normalize_sector


def _coerce_finite_ts(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {val!r}")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be finite, got {val!r}")
    return f


def _normalize_vector_512(vec: Any, name: str) -> Optional[np.ndarray]:
    """Validate and normalize a 512-dimensional feature embedding."""
    if vec is None:
        return None
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    if arr.size != 512:
        raise ValueError(f"{name} must have 512 dimensions, got {arr.size}")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} contains non-finite values (NaN/inf)")
    norm = float(np.linalg.norm(arr))
    if norm < 1e-12:
        raise ValueError(f"{name} norm is near-zero (< 1e-12)")
    return arr / norm


@dataclass
class IntruderRecord:
    """Structured record of an unauthorized individual detected at the entrance doorway.

    Timestamp None means omitted until push fills it from the enqueue clock.
    Numeric zero, including values read from saved records, is a real timestamp.
    """
    id: str
    face_embedding: Optional[np.ndarray] = None
    appearance_vector: Optional[np.ndarray] = None
    sector: str = DepartureSector.UNKNOWN.value
    snapshot_path: Optional[str] = None
    timestamp: Optional[float] = None
    enqueued_at: Optional[float] = None
    dequeued_at: Optional[float] = None
    status: str = "queued"  # "queued", "active", "completed", "dropped"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError(f"Intruder id must be a non-empty string, got {self.id!r}")
        self.sector = normalize_sector(self.sector)
        if self.face_embedding is not None:
            self.face_embedding = _normalize_vector_512(self.face_embedding, "face_embedding")
        if self.appearance_vector is not None:
            self.appearance_vector = _normalize_vector_512(self.appearance_vector, "appearance_vector")
        if self.timestamp is not None:
            self.timestamp = _coerce_finite_ts(self.timestamp, "timestamp")
        if self.enqueued_at is not None:
            self.enqueued_at = _coerce_finite_ts(self.enqueued_at, "enqueued_at")
        if self.dequeued_at is not None:
            self.dequeued_at = _coerce_finite_ts(self.dequeued_at, "dequeued_at")

    def to_dict(self) -> Dict[str, Any]:
        """Convert record to a JSON-serializable dictionary."""
        return {
            "id": self.id,
            "face_embedding": self.face_embedding.tolist() if self.face_embedding is not None else None,
            "appearance_vector": self.appearance_vector.tolist() if self.appearance_vector is not None else None,
            "sector": self.sector,
            "snapshot_path": str(self.snapshot_path) if self.snapshot_path is not None else None,
            "timestamp": None if self.timestamp is None else float(self.timestamp),
            "enqueued_at": None if self.enqueued_at is None else float(self.enqueued_at),
            "dequeued_at": float(self.dequeued_at) if self.dequeued_at is not None else None,
            "status": self.status,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "IntruderRecord":
        """Reconstruct IntruderRecord from a dictionary."""
        raw_id = d.get("id")
        if raw_id is None or isinstance(raw_id, bool):
            raise ValueError(f"Intruder id must be a non-empty string, got {raw_id!r}")
        face_emb = np.asarray(d["face_embedding"], dtype=np.float32) if d.get("face_embedding") is not None else None
        app_vec = np.asarray(d["appearance_vector"], dtype=np.float32) if d.get("appearance_vector") is not None else None
        return cls(
            id=str(raw_id),
            face_embedding=face_emb,
            appearance_vector=app_vec,
            sector=d.get("sector", DepartureSector.UNKNOWN.value),
            snapshot_path=d.get("snapshot_path"),
            timestamp=None if d.get("timestamp") is None else _coerce_finite_ts(d["timestamp"], "timestamp"),
            enqueued_at=None if d.get("enqueued_at") is None else _coerce_finite_ts(d["enqueued_at"], "enqueued_at"),
            dequeued_at=None if d.get("dequeued_at") is None else _coerce_finite_ts(d["dequeued_at"], "dequeued_at"),
            status=str(d.get("status", "queued")),
            metadata=dict(d.get("metadata", {})),
        )


class TargetQueue:
    """Thread-safe First-In, First-Out (FIFO) queue for Phase 2/3 target management."""

    def __init__(self, initial_records: Sequence[Union[IntruderRecord, Dict[str, Any]]] = ()):
        self._lock = threading.RLock()
        self._queue: Deque[IntruderRecord] = deque()
        self._active_target: Optional[IntruderRecord] = None
        self._history: List[IntruderRecord] = []
        self._completed: List[IntruderRecord] = []
        self._dropped: List[IntruderRecord] = []
        self._sync_sm_id: Optional[int] = None
        self._sync_drop_idx: int = 0

        for item in initial_records:
            self.push(item)

    def push(
        self,
        record: Union[IntruderRecord, Dict[str, Any]],
        t: Optional[float] = None,
    ) -> IntruderRecord:
        """Push a new intruder to the back of the FIFO queue."""
        with self._lock:
            now = _coerce_finite_ts(time.time() if t is None else t, "queue timestamp")
            if isinstance(record, dict):
                rec = IntruderRecord.from_dict(record)
            elif isinstance(record, IntruderRecord):
                rec = record
            else:
                raise TypeError(f"Expected IntruderRecord or dict, got {type(record)}")

            # Zero is a genuine replay timestamp. Only omitted values use now.
            if rec.timestamp is None:
                rec.timestamp = now
            if rec.enqueued_at is None:
                rec.enqueued_at = now

            rec.status = "queued"
            self._queue.append(rec)
            self._history.append(rec)
            return rec

    def pop(self, t: Optional[float] = None) -> Optional[IntruderRecord]:
        """Pop the oldest intruder from the front of the FIFO queue and mark as active."""
        with self._lock:
            now = _coerce_finite_ts(time.time() if t is None else t, "queue timestamp")
            if not self._queue:
                return None
            if self._active_target is not None:     # never lose a target silently: record that it ended without an outcome
                self.drop_active(reason="superseded_without_outcome", t=now)
            rec = self._queue.popleft()
            rec.dequeued_at = now
            rec.status = "active"
            self._active_target = rec
            return rec

    def discard(self, target: Union[IntruderRecord, str]) -> bool:
        """Roll back a submission the state machine refused (nothing will ever serve it). -> True if removed.

        Pass the exact IntruderRecord that was pushed: it is removed by identity from the queue AND the history, so an earlier
        record with the same id stays. A bare id removes the newest queued match."""
        with self._lock:
            if isinstance(target, IntruderRecord):
                if not any(r is target for r in self._queue):
                    return False
                keep = [r for r in self._queue if r is not target]    # identity, not ==: a dataclass compares fields
                self._queue.clear()
                self._queue.extend(keep)
                self._history[:] = [r for r in self._history if r is not target]
                return True
            for r in reversed(self._queue):
                if r.id == target:
                    self._queue.remove(r)
                    return True
            return False

    def peek(self) -> Optional[IntruderRecord]:
        """View the next intruder in the queue without removing it."""
        with self._lock:
            return self._queue[0] if self._queue else None

    @property
    def active_target(self) -> Optional[IntruderRecord]:
        """Currently active intruder being pursued or searched."""
        with self._lock:
            return self._active_target

    @property
    def active(self) -> Optional[IntruderRecord]:
        """Convenient alias for active_target."""
        return self.active_target

    def complete_active(
        self,
        reason: str = "intercept_complete",
        t: Optional[float] = None,
    ) -> Optional[IntruderRecord]:
        """Mark active target as successfully intercepted or handled."""
        with self._lock:
            now = _coerce_finite_ts(time.time() if t is None else t, "queue timestamp")
            if self._active_target is None:
                return None
            target = self._active_target
            target.status = "completed"
            target.metadata["completion_reason"] = reason
            target.metadata["completed_at"] = now
            self._completed.append(target)
            self._active_target = None
            return target

    def drop_active(
        self,
        reason: str = "search_exhausted",
        t: Optional[float] = None,
    ) -> Optional[IntruderRecord]:
        """Drop active target (e.g. coverage search exhausted without re-acquisition, Spec §4.6)."""
        with self._lock:
            now = _coerce_finite_ts(time.time() if t is None else t, "queue timestamp")
            if self._active_target is None:
                return None
            target = self._active_target
            target.status = "dropped"
            target.metadata["drop_reason"] = reason
            target.metadata["dropped_at"] = now
            self._dropped.append(target)
            self._active_target = None
            return target

    def sync_with(self, sm, t: Optional[float] = None) -> None:
        """Follow the state machine, which owns the order of service (its own FIFO `sm.queue` of ids): finish the active
        record when the machine moved on (dropped if the machine dropped it, else completed) and pop until the active record
        is the machine's active target. Call after every StateMachine event or tick that may have changed `sm.active_target`."""
        with self._lock:
            if self._sync_sm_id != id(sm) or len(sm.dropped_targets) < self._sync_drop_idx:
                self._sync_sm_id = id(sm)
                self._sync_drop_idx = 0
            new_drops = [tid for _, tid in sm.dropped_targets[self._sync_drop_idx:]]
            self._sync_drop_idx = len(sm.dropped_targets)

            want = sm.active_target
            act = self._active_target
            if act is not None and act.id != want:
                if act.id in new_drops:
                    new_drops.remove(act.id)
                    self.drop_active(t=t)
                else:
                    self.complete_active(t=t)
            while self._active_target is None and any(r.id == want for r in self._queue):   # an id with no record (e.g. a has_next placeholder) pops nothing
                while self._queue[0].id != want and self._queue[0].id not in sm.queue:
                    self.pop(t=t)               # the machine dropped it (e.g. an unfound search target): keep the record's outcome
                    self.drop_active(reason="skipped_by_state_machine", t=t)
                rec = next(r for r in self._queue if r.id == want)
                self._queue.remove(rec)         # explicit next_target: the ones it jumped keep their place, as in sm.queue
                self._queue.appendleft(rec)
                self.pop(t=t)

    def get_by_id(self, target_id: str) -> Optional[IntruderRecord]:
        """Find intruder record by ID across active, queued, and historical targets."""
        with self._lock:
            if self._active_target and self._active_target.id == target_id:
                return self._active_target
            for r in self._queue:
                if r.id == target_id:
                    return r
            for r in self._history:
                if r.id == target_id:
                    return r
            return None

    def __len__(self) -> int:
        with self._lock:
            return len(self._queue)

    def __bool__(self) -> bool:
        return len(self) > 0

    def is_empty(self) -> bool:
        return len(self) == 0

    def clear(self) -> None:
        """Clear queued targets."""
        with self._lock:
            self._queue.clear()
            self._active_target = None

    def all_queued(self) -> List[IntruderRecord]:
        with self._lock:
            return list(self._queue)

    def all_completed(self) -> List[IntruderRecord]:
        with self._lock:
            return list(self._completed)

    def all_dropped(self) -> List[IntruderRecord]:
        with self._lock:
            return list(self._dropped)

    def all_history(self) -> List[IntruderRecord]:
        with self._lock:
            return list(self._history)

    def to_state_machine_event(
        self,
        record: Optional[IntruderRecord] = None,
        t: Optional[float] = None,
    ) -> Event:
        """Construct an INTRUDER_QUEUED event ready for the state machine."""
        with self._lock:
            target = record or (self._queue[-1] if self._queue else self._active_target)
            if target is None:
                raise ValueError("No record provided and queue is empty")
            ev_t = target.timestamp if t is None else _coerce_finite_ts(t, "timestamp")
            return Event(
                name="INTRUDER_QUEUED",
                data=target.to_dict(),
                t=ev_t,
            )

    def save(self, path: Union[str, Path]) -> None:
        """Save queue state and history to a JSON file."""
        with self._lock:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "active_target": self._active_target.to_dict() if self._active_target else None,
                "queued": [r.to_dict() for r in self._queue],
                "completed": [r.to_dict() for r in self._completed],
                "dropped": [r.to_dict() for r in self._dropped],
                "history": [r.to_dict() for r in self._history],
            }
            with open(p, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, allow_nan=False)

    @classmethod
    def load(cls, path: Union[str, Path]) -> "TargetQueue":
        """Load queue state from a JSON file."""
        p = Path(path)
        with open(p, "r", encoding="utf-8") as f:
            payload = json.load(f)

        tq = cls()
        by_key = {}                             # deduplicate per record instance so reused IDs do not collide on reload

        def rec(item):
            r = IntruderRecord.from_dict(item)
            key = (r.id, r.timestamp, r.enqueued_at, r.dequeued_at, r.status)
            return by_key.setdefault(key, r)
        if payload.get("active_target"):
            tq._active_target = rec(payload["active_target"])
        for item in payload.get("queued", []):
            tq._queue.append(rec(item))
        for item in payload.get("completed", []):
            tq._completed.append(rec(item))
        for item in payload.get("dropped", []):
            tq._dropped.append(rec(item))
        for item in payload.get("history", []):
            tq._history.append(rec(item))
        return tq
