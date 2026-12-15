"""Append the reviewer's verdict for a session task to the session log (the UI picks it up within 2 s).

  python -m tools.session_verdict --task 4 --outcome pass|fail|skipped --note "8/8 accepts, jacket entry 6 rejected" [--log data/session_1215/session_log.jsonl]
"""
import argparse
import json
import time

from tools.session_ui import LOG, TASK


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--outcome", required=True, choices=["pass", "fail", "skipped"])
    ap.add_argument("--note", default="")
    ap.add_argument("--log", default=LOG)
    a = ap.parse_args()
    assert a.task in TASK, "unknown task id"
    t = time.time()
    rec = dict(event="result", task=a.task, outcome=a.outcome, note="[judged by Claude] " + a.note, by="claude", t=round(t, 3), ts=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)))
    with open(a.log, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print("recorded", a.task, a.outcome)


if __name__ == "__main__":
    main()
