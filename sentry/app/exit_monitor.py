"""Optional Phase 3 event bridge. No camera, queue or motor ownership here."""


def dispatch_target_exit(event, runner):
    """Only the currently active T1 may cause TARGET_EXITED.

    The caller must use the runner's clock domain for the camera tracker too.
    Phase3Runner retains queue/state ownership. No guessed target or timestamp.
    """
    if event is None or event.target_id != runner.sm.active_target:
        return None
    return runner.notify_target_exited(event.t, target_id=event.target_id)
