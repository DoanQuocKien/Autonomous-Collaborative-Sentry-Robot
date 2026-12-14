"""Lock-change and pitch summaries of pursue_live replay logs (week-10, 2026-12-12). usage: python track_eval_1212.py log.csv [...]"""
import csv
import statistics
import sys


def locks(rows):
    """-> [(t, track_id, event)] at every change of the locked id (None excluded), plus event counts."""
    out, prev = [], None
    for r in rows:
        tid = r["track_id"] or None
        if tid and tid != prev:
            out.append((float(r["t"]), tid, r["event"]))
        if tid:
            prev = tid
    return out


def main(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    ev = {}
    for r in rows:
        if r["event"]:
            ev[r["event"]] = ev.get(r["event"], 0) + 1
    locked = sum(1 for r in rows if r["track_id"]) / len(rows)
    print("%s: frames %d, locked %.3f, id changes %d, events %s" % (path, len(rows), locked, len(locks(rows)) - 1, ev))
    print("  lock changes:", [(round(t, 2), i, e) for t, i, e in locks(rows)])
    est = [float(r["pitch_est_deg"]) for r in rows if r.get("pitch_est_deg")]
    if est:
        used = [float(r["pitch_used_deg"]) for r in rows if r.get("pitch_used_deg")]
        conf = sum(1 for r in rows if r.get("pitch_conf") == "1")
        q = statistics.quantiles(est, n=10)
        print("  pitch_est: n %d, median %.2f, p10 %.2f, p90 %.2f, min %.2f, max %.2f; registered %s; confident frames %d; used %.2f..%.2f"
              % (len(est), statistics.median(est), q[0], q[-1], min(est), max(est), rows[0].get("pitch_reg_deg"), conf, min(used), max(used)))
        dd = [(float(r["dist_m"]), float(r["dist_reg_m"])) for r in rows if r["dist_m"] and r.get("dist_reg_m")]
        if dd:
            diff = [a - b for a, b in dd]
            print("  range live - registered (m): n %d, median %.3f, p10 %.3f, p90 %.3f, max |d| %.3f; median ratio %.3f"
                  % (len(dd), statistics.median(diff), statistics.quantiles(diff, n=10)[0], statistics.quantiles(diff, n=10)[-1], max(abs(x) for x in diff),
                     statistics.median(a / b for a, b in dd)))


if __name__ == "__main__":
    for p in sys.argv[1:]:
        main(p)
