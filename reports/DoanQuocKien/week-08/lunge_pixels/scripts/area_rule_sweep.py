"""Area-rule threshold sweep: recall vs false triggers per 5 min of PERSON-PRESENT time from cached D4 pose (CPU only, no YOLO re-run).
usage: python area_rule_sweep.py <repo_root> <out.json>
Lunges: data/D4_lunges/pose-final (24 events in data/D4/events.csv, valid lunges). Negatives: data/D4/pose-neg inside segments 1-5 plus
D4_lunges frames farther than GUARD_S from any label. Rule = bbox area growth dA/A > GROW over WIN seconds, bbox >= MINA px^2,
triggers merged within MERGE_S. A hit is a trigger in [t_label-0.5, t_label+1.0] s (same window as lunge_methods.py)."""
import csv, json, sys
from pathlib import Path
import numpy as np
REPO = Path(sys.argv[1]); D = REPO / 'data'
HIT = (0.5, 1.0); MERGE_S = 1.0; GUARD_S = 3.0; GAP_MAX_S = 0.12


def load(p):
    out = []
    for l in open(p, encoding='utf-8'):
        r = json.loads(l); b = r.get('bbox')
        out.append((r['t'], (b[2] - b[0]) * (b[3] - b[1]) if b and r.get('people_count', 0) >= 1 else None))
    return out


def triggers(series, grow, win, mina):
    hist, trig = [], []
    for t, a in series:
        if a is None or (hist and t - hist[-1][0] > GAP_MAX_S):
            hist = []
            if a is None: continue
        hist.append((t, a)); hist = [h for h in hist if t - h[0] <= win + 0.05]
        old = [h for h in hist if t - h[0] >= win * 0.8]
        if old and a >= mina and (a - old[-1][1]) / old[-1][1] > grow and (not trig or t - trig[-1] > MERGE_S): trig.append(t)
    return trig


def segments(path):
    segs, cur = [], None
    for l in open(path, encoding='utf-8'):
        t, k, lab = l.strip().split(',', 2)
        if k == 'start': cur = float(t)
        elif k == 'end' and cur is not None: segs.append((cur, float(t))); cur = None
    return segs


ev = [float(r['refined_t_local'] or r['t_local']) for r in csv.DictReader(open(D / 'D4/events.csv', encoding='utf-8'))
      if r['label'] == 'lunge' and r['valid'].lower() == 'true']
lun = load(D / 'D4_lunges/pose-final/pose.jsonl')
neg_a = load(D / 'D4/pose-neg/pose.jsonl'); sg = segments(D / 'D4/segments.csv')
neg_a = [x for x in neg_a if any(a <= x[0] < b for a, b in sg)]
neg_b = [x for x in lun if all(abs(x[0] - e) > GUARD_S for e in ev)]
parts = [neg_a, neg_b]   # triggers per part (histories must not cross parts); durations from frame timestamps
neg_total_s = sum(len(p) for p in parts) / 20.0
neg_s = sum(1 for p in parts for _, a in p if a is not None) / 20.0   # person-present time only: empty frames cannot trigger


def run(grow, win, mina):
    hits = 0
    tl = triggers(lun, grow, win, mina)
    for e in ev: hits += any(e - HIT[0] <= t <= e + HIT[1] for t in tl)
    fa = sum(len(triggers(p, grow, win, mina)) for p in parts)
    return hits / len(ev), fa / neg_s * 300, hits, fa


rows = []
for win in (0.10, 0.15, 0.20, 0.30):
    for mina in (400.0, 1500.0):
        for grow in np.round(np.arange(0.10, 1.51, 0.05), 2):
            r, fa5, h, fa = run(float(grow), win, mina)
            rows.append(dict(grow=float(grow), win_s=win, min_area=mina, recall=round(r, 3), hits=h, false_per_5min=round(fa5, 2), false_n=fa))
ok = [r for r in rows if r['false_per_5min'] <= 1.0]
best = max(ok, key=lambda r: (r['recall'], -r['false_per_5min'])) if ok else None
front = {}
for r in rows:                                   # Pareto front over (false_per_5min, recall)
    k = round(r['false_per_5min'])
    if k not in front or r['recall'] > front[k]['recall']: front[k] = r
res = dict(n_lunges=len(ev), negative_minutes_total=round(neg_total_s / 60, 1), negative_minutes_person_present=round(neg_s / 60, 1), default=run(0.40, 0.10, 400.0),
           best_at_le_1_false_per_5min=best, front_by_false_rate=[front[k] for k in sorted(front)], rows=rows)
json.dump(res, open(sys.argv[2], 'w'), indent=1)
print('lunges', len(ev), 'negative min total %.1f, person present %.1f' % (neg_total_s / 60, neg_s / 60), 'default (recall, FA/5min, hits, FA)', res['default'])
print('best with <=1 false/5min:', best)
for r in res['front_by_false_rate'][:12]: print(r)
