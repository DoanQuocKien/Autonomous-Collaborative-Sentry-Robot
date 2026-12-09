"""D4 strike evaluation from tools.detect_lunges output (read-only, stdlib only).

  python d4_eval.py --out PREFIX [--neg POSE_DIR --segments segments.csv]
                    [--lunge POSE_DIR --events events.csv]

Writes PREFIX.md, PREFIX.csv (one row per interval/window) and PREFIX_episodes.csv.
Clocks: segment/label membership uses t (laptop t_local, same clock as the CSVs);
clustering, gating and durations use t_cap (JetBot clock the detector used).
"""
import argparse, csv, hashlib, json, math
from pathlib import Path

GAP_S = 0.4        # strike frames <= 0.4 s apart = one episode (strike_eval default: evade_duration_s)
REFRACTORY_S = 1.4  # evade_duration_s 0.4 + evade_cooldown_s 1.0: later episodes cause no command
ARMED = {'below_threshold', 'bbox_area_growth', 'ankle_rise'}  # had a <=100 ms baseline: could fire
WINDOWS = [(0.15, 0.6), (0.3, 0.6), (0.5, 0.6), (0.5, 1.0), (0.5, 1.5), (1.0, 1.5), (1.0, 2.0), (2.0, 3.0)]
PRIMARY = 3        # index into WINDOWS: -0.5 .. +1.0 s, fixed a priori
NEAR_S = 3.0       # unmatched episode within +-3 s of a label = "label-adjacent"


def load(pose_dir):
    """Rows of strikes.jsonl; tolerates a detector still writing (drops a torn last line)."""
    pose_dir = Path(pose_dir)
    data = (pose_dir/'strikes.jsonl').read_bytes()
    lines = data.split(b'\n')
    torn = lines.pop() != b''          # last element is b'' only if the file ends with a newline
    rows = []
    for line in lines:
        r = json.loads(line)
        rows.append(dict(t=r['t'], tc=r['t_cap'], ep=r['epoch'], n=r['people_count'],
                         strike=bool(r['strike']), why=r['lunge']['reason']))
    s = pose_dir/'summary.json'
    status = 'PARTIAL (no summary.json; detector still running?)'
    if s.exists():
        summ = json.loads(s.read_text(encoding='utf-8'))
        ok = (summ.get('complete') and summ['frames'] == len(rows) and not torn
              and hashlib.sha256(data).hexdigest() == summ['outputs']['strikes.jsonl']
              and summ['strikes'] == sum(r['strike'] for r in rows))
        status = 'complete, sha256 verified' if ok else 'MISMATCH with summary.json'
    for a, b in zip(rows, rows[1:]):
        if b['t'] <= a['t'] or (b['ep'] == a['ep'] and b['tc'] <= a['tc']):
            raise ValueError('rows out of order')
    prev = None
    for r in rows:   # frame duration on the detector clock; 0 at epoch starts
        r['dt'] = r['tc'] - prev['tc'] if prev and prev['ep'] == r['ep'] else 0.0
        prev = r
    return rows, status + ('; torn last line dropped' if torn else '')


def category(r):
    if r['n'] == 0: return 'none'
    if r['n'] > 1: return 'multi'
    if r['why'] == 'edge_cut': return 'edge'
    if r['why'] in ARMED: return 'armed'
    return 'nobase'    # warmup after a reset, frame gap > 100 ms, small bbox, clock reset


def episodes(rows):
    eps = []
    for r in (r for r in rows if r['strike']):
        e = eps[-1] if eps else None
        if e and e['ep'] == r['ep'] and r['tc'] - e['tc_last'] <= GAP_S:
            e['tc_last'], e['frames'] = r['tc'], e['frames'] + 1
        else:
            eps.append(dict(t=r['t'], tc=r['tc'], tc_last=r['tc'], ep=r['ep'], frames=1))
    last = None
    for e in eps:    # gate like StateMachine EVADE + cooldown
        e['cmd'] = last is None or e['ep'] != last['ep'] or e['tc'] - last['tc'] >= REFRACTORY_S
        if e['cmd']:
            last = e
    return eps


def pois_upper(k, conf=.95):
    """Exact one-sided upper bound on a Poisson mean given k observed events."""
    cdf = lambda lam: sum(math.exp(-lam + i*math.log(lam) - math.lgamma(i+1)) for i in range(k+1))
    lo, hi = 0.0, 10.0 + 10*k
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if cdf(mid) > 1 - conf else (lo, mid)
    return hi


def stats(name, rows, eps, spans):
    inside = lambda t: any(a <= t < b for a, b in spans)
    fr = [r for r in rows if inside(r['t'])]
    ev = [e for e in eps if inside(e['t'])]
    cats = {c: 0 for c in ('armed', 'nobase', 'edge', 'multi', 'none')}
    for r in fr:
        cats[category(r)] += 1
    nominal = sum(b - a for a, b in spans)
    armed = sum(r['dt'] for r in fr if category(r) == 'armed')
    cmds = sum(e['cmd'] for e in ev)
    per5 = lambda k, s: round(300*k/s, 2) if s > 0 else None
    n = max(len(fr), 1)
    return dict(interval=name, nominal_s=round(nominal, 1), frames=len(fr),
        gaps_gt_100ms=sum(r['dt'] > .1 for r in fr),
        **{'pct_' + c: round(100*v/n, 1) for c, v in cats.items()},
        armed_s=round(armed, 1), strike_frames=sum(r['strike'] for r in fr), episodes=len(ev),
        commands=cmds, ft5_nominal=per5(cmds, nominal), ft5_armed=per5(cmds, armed),
        ft5_nominal_ub95=per5(pois_upper(cmds), nominal), ft5_armed_ub95=per5(pois_upper(cmds), armed),
        strike_t=' '.join(f"{e['t']:.2f}" for e in ev))


def parse_segments(path):
    """{name: [(a, b)]}; start..end/abort pairs per id, start/mark/end split into items."""
    rows = []
    with open(path, newline='', encoding='utf-8-sig') as f:
        for row in csv.reader(f):           # no header; text column has unquoted commas
            if row and row[0].strip():
                rows.append((float(row[0]), row[1].strip(), ','.join(row[2:]).strip()))
    rows.sort()
    out, open_, aborted = {}, {}, []
    for t, ev, text in rows:
        sid = text.split()[0] if text else ''
        if ev == 'start':
            open_[sid] = [(t, text)]
        elif ev == 'mark' and sid in open_:
            open_[sid].append((t, text))
        elif ev in ('end', 'abort') and sid in open_:
            pts = open_.pop(sid) + [(t, ev)]
            if ev == 'abort':
                aborted.append((pts[0][0], t))
                continue
            out.setdefault(f'seg {sid}', []).append((pts[0][0], t))
            if len(pts) > 2:
                for k, ((a, txt), (b, _)) in enumerate(zip(pts, pts[1:])):
                    label = 'item 1 (start to first mark)' if k == 0 else txt.split(' ', 1)[1]
                    out[f'seg {sid} / {label}'] = [(a, b)]
    if open_:
        raise ValueError(f'unterminated segments: {list(open_)}')
    return out, aborted


def idle(spans_all, t0, t1):
    gaps, cur = [], t0
    for a, b in sorted(spans_all):
        if a > cur: gaps.append((cur, a))
        cur = max(cur, b)
    return gaps + ([(cur, t1)] if t1 > cur else [])


def negatives(pose_dir, seg_path):
    rows, status = load(pose_dir)
    eps = episodes(rows)
    segs, aborted = parse_segments(seg_path)
    t0, t1 = rows[0]['t'], rows[-1]['t'] + 1e-9
    clip = lambda sp: [(max(a, t0), min(b, t1)) for a, b in sp if min(b, t1) > max(a, t0)]
    # ponytail: "walking" = segments 1 and 2 by id; edit here if the protocol numbering changes
    tops = [s for k, v in segs.items() if '/' not in k for s in v]
    walk = segs.get('seg 1', []) + segs.get('seg 2', [])
    pools = {'POOL walking (seg 1+2)': walk,
             'POOL walking + fast walk (1+2+5 item 1)': walk + segs.get('seg 5 / item 1 (start to first mark)', []),
             'POOL all scripted negatives': tops,
             'aborted attempts (excluded)': aborted,
             'idle / unscripted (excluded)': idle(tops + aborted, t0, t1)}
    out = [stats(k, rows, eps, clip(v)) for k, v in list(segs.items()) + list(pools.items())]
    if clip(tops) != tops:
        status += '; WARNING: frames do not cover all segments yet'
    return out, eps, status


def lunges(pose_dir, events_path):
    rows, status = load(pose_dir)
    eps = episodes(rows)
    with open(events_path, newline='', encoding='utf-8-sig') as f:
        ev = list(csv.DictReader(f))
    is_valid = lambda e: e['valid'].strip().lower() == 'true'
    valid = sorted(float(e['refined_t_local'] or e['t_local']) for e in ev if is_valid(e))
    invalid = [float(e['t_local']) for e in ev if not is_valid(e)]
    excluded = lambda t: t < valid[0] - NEAR_S or any(abs(t - x) <= NEAR_S for x in invalid)
    table = []
    for pre, post in WINDOWS:
        used, hits = set(), []
        for lab in valid:   # greedy, time-ordered, one episode per label
            cand = [i for i, e in enumerate(eps) if i not in used and lab - pre <= e['t'] <= lab + post]
            hits.append(cand[0] if cand else None)
            if cand: used.add(cand[0])
        table.append((pre, post, hits, used))
    pre, post, hits, used = table[PRIMARY]
    for i, e in enumerate(eps):
        d = min((e['t'] - lab for lab in valid), key=abs)
        e['nearest_label_dt'] = round(d, 3)
        if i in used: e['cls'] = 'matched'
        elif any(lab - pre <= e['t'] <= lab + post for lab in valid): e['cls'] = 'duplicate in matched window'
        elif e['t'] < valid[0] - NEAR_S: e['cls'] = 'practice before first label (excluded)'
        elif any(abs(e['t'] - x) <= NEAR_S for x in invalid): e['cls'] = 'invalidated label (excluded)'
        elif abs(d) <= NEAR_S: e['cls'] = 'label-adjacent, outside window (FALSE)'
        else: e['cls'] = 'between lunges (FALSE)'
    win_rows = []
    for p, q, h, u in table:
        fp = sum(1 for i, e in enumerate(eps) if i not in u and not excluded(e['t'])
                 and not any(lab - p <= e['t'] <= lab + q for lab in valid))
        dts = sorted(eps[i]['t'] - lab for i, lab in zip(h, valid) if i is not None)
        k = sum(i is not None for i in h)
        win_rows.append(dict(interval=f'window -{p}..+{q} s', matched=k, labels=len(valid),
            recall_pct=round(100*k/len(valid), 1), unmatched_false=fp,
            median_dt_s=round(dts[len(dts)//2], 3) if dts else None))
    per_label = [None if i is None else round(eps[i]['t'] - lab, 2) for lab, i in zip(valid, hits)]
    return win_rows, eps, per_label, status


def md_table(rows, cols):
    lines = ['| ' + ' | '.join(cols) + ' |', '|' + '---|'*len(cols)]
    return '\n'.join(lines + ['| ' + ' | '.join('' if r.get(c) is None else str(r.get(c)) for c in cols) + ' |' for r in rows])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--neg'); ap.add_argument('--segments')
    ap.add_argument('--lunge'); ap.add_argument('--events')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    md = [f'# D4 strike evaluation\n\nepisode gap {GAP_S} s, command refractory {REFRACTORY_S} s; '
          'ft5 = commands per 5 min; ub95 = exact one-sided Poisson 95% upper bound.\n']
    csv_rows, ep_rows = [], []
    if a.neg:
        out, eps, status = negatives(a.neg, a.segments)
        cols = ['interval', 'nominal_s', 'frames', 'pct_armed', 'pct_nobase', 'pct_edge', 'pct_multi', 'pct_none',
                'gaps_gt_100ms', 'armed_s', 'strike_frames', 'episodes', 'commands', 'ft5_nominal', 'ft5_armed',
                'ft5_nominal_ub95', 'ft5_armed_ub95', 'strike_t']
        md += [f'## Negatives: {a.neg}\n\nstatus: {status}\n', md_table(out, cols), '']
        csv_rows += [dict(r, recording='negatives') for r in out]
        ep_rows += [dict(e, recording='negatives') for e in eps]
    if a.lunge:
        win, eps, per_label, status = lunges(a.lunge, a.events)
        counts = {}
        for e in eps: counts[e['cls']] = counts.get(e['cls'], 0) + 1
        md += [f'## Lunges: {a.lunge}\n\nstatus: {status}\n', md_table(win, list(win[0])), '',
               f'Primary window: {WINDOWS[PRIMARY]}. First-episode offset per label (s): {per_label}\n',
               md_table([dict(cls=k, episodes=v) for k, v in counts.items()], ['cls', 'episodes']), '',
               md_table([dict(e, t=f"{e['t']:.2f}") for e in eps], ['t', 'frames', 'cmd', 'nearest_label_dt', 'cls']), '']
        csv_rows += [dict(r, recording='lunges') for r in win]
        ep_rows += [dict(e, recording='lunges') for e in eps]
    Path(a.out + '.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    for path, rows in ((a.out + '.csv', csv_rows), (a.out + '_episodes.csv', ep_rows)):
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, keys); w.writeheader(); w.writerows(rows)
    print('\n'.join(md))


if __name__ == '__main__':
    assert abs(pois_upper(0) - 2.9957) < 1e-3 and abs(pois_upper(1) - 4.7439) < 1e-3
    main()