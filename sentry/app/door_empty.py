"""Tower-side 'the intruder left the door' signal (2026-12-19). No motor I/O.

Why not sentry/perception/exit.py: on the low Tower view ByteTrack returned a person in only 11 % of the frames of the 12-19 stranger run
(raw detector at conf 0.25: 47 %), so a re-ID-matched crossing of a gate cannot be observed. What does work on that recording: the door
view is empty for 2.7-4.6 s after every one of KR's 10 exits and never for 2.0 s or more while he is there.

Rule: once ARMED (an intruder was decided at the door), the signal fires once when no person has been detected for `empty_s`.
It is identity-free: a second person who stays in view masks the exit (the run then ends on --lost-end-s). Disappearance is evidence,
not a proven crossing; the log keeps the times for later checking.
"""


class DoorEmptyExit:
    def __init__(self, empty_s=2.5):
        if not empty_s > 0:
            raise ValueError("empty_s must be positive")
        self.empty_s = float(empty_s)
        self.armed_t = None
        self.last_seen_t = None
        self.fired_t = None

    def arm(self, t):
        """An intruder decision was made at time t. The person is there now, so the empty clock starts from t."""
        if self.armed_t is None:
            self.armed_t = float(t)
            self.last_seen_t = float(t)

    def update(self, t, n_persons):
        """Feed every processed frame. Returns True exactly once, on the frame that completes `empty_s` without a person."""
        if self.armed_t is None or self.fired_t is not None:
            return False
        if n_persons > 0:
            self.last_seen_t = float(t)
            return False
        if t - self.last_seen_t >= self.empty_s:
            self.fired_t = float(t)
            return True
        return False
