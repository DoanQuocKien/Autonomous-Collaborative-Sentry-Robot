"""Time-weighted C7 range-source audit of existing pursuit logs, no accuracy claim."""
import argparse
import csv
import json
import math
from pathlib import Path

import numpy as np

from tools.exit_replay import digest, dump


def audit(path):
    path = Path(path)
    summary_path = path.parent/'summary.json'
    metadata = json.loads(summary_path.read_text())
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) < 2:
        raise ValueError('at least two pursuit observations required')
    times = [float(r['t']) for r in rows]
    if any(not math.isfinite(t) for t in times) or any(b < a for a, b in zip(times, times[1:])):
        raise ValueError('invalid pursuit timeline')
    source_time, range_time, band_time, missing, gap, cut = {}, {}, {}, 0., 0., 0.
    paired = []
    for i, row in enumerate(rows[:-1]):
        dt = times[i+1]-times[i]
        if dt > .25:
            gap += dt
            continue
        value = float(row['dist_m']) if row.get('dist_m') else None
        if value is None or not math.isfinite(value) or value <= 0:
            missing += dt
            continue
        source = row.get('range_src') or metadata.get('range_source', 'unknown')
        source_time[source] = source_time.get(source, 0)+dt
        forward = float(row['forward_m']) if row.get('forward_m') else None
        if forward is not None and math.isfinite(forward):
            range_time.setdefault(source, []).append(forward)
        band_time[source] = band_time.get(source, 0)+(dt if 1.0 <= value <= 1.4 else 0)
        cut += dt if row.get('feet_cut') == '1' else 0
        if source == 'trunk' and row.get('foot_forward_m') and forward is not None:
            foot = float(row['foot_forward_m'])
            if math.isfinite(foot):
                paired.append(abs(foot-forward))
    span, tracked = times[-1]-times[0], sum(source_time.values())
    return dict(log=path.as_posix(), log_sha256=digest(path), summary_sha256=digest(summary_path),
        run_span_s=span, observed_range_s=tracked, no_range_s=missing, unobserved_s=gap,
        range_time_by_source_s=source_time, in_band_time_by_source_s=band_time,
        in_band_fraction_of_run=sum(band_time.values())/span if span else None,
        in_band_fraction_of_observed_range=sum(band_time.values())/tracked if tracked else None,
        forward_median_by_source={k: float(np.median(v)) for k, v in range_time.items()},
        valid_range_with_feet_cut_s=cut, paired_foot_trunk_rows=len(paired),
        foot_trunk_median_abs_difference_m=float(np.median(paired)) if paired else None,
        requested_range_source=metadata.get('range_source'), pitch_down_deg=metadata.get('pitch_down_deg'),
        dry_run=metadata.get('dry_run'), range_accuracy_measured=False,
        limitation='no independent per-frame target range truth; controller in-band is not range accuracy')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--logs', nargs='+', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    report = dict(kind='C7_RANGE_SOURCE_AUDIT', runs=[audit(p) for p in args.logs],
                  source_changed=False, t1_passed=None, motor_commands_sent=0)
    dump(args.out, report)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
