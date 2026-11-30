"""Build the four independent D4 sessions that HNHL's tools.tune_d4 (PR #150) expects, from the existing D4 + D4_lunges recordings.
usage: python build_w9_d4_sessions.py <repo_root>      writes <repo_root>/data/D4/w9/{manifest.json, <session>/...} (private, gitignored; frames are hard links)
Split (fixed before any held-out look, same as lunge_methods.py): calibration = lunge labels 1-12 (rounds 1-2) + negative segments 1,2;
evaluation = lunge labels 13-24 (rounds 3-4) + segments 3,4 (negative) and 5 (hard negative). In the lunge recording, negatives are all
frames farther than GUARD_S from any lunge label. Labels are the raw key presses (no refined onsets). Nothing in the source recordings is changed."""
import csv, hashlib, json, os, sys
from pathlib import Path
REPO = Path(sys.argv[1]); D = REPO / 'data'; OUT = D / 'D4' / 'w9'
GUARD_S = 3.0
COLS = ['event_id', 'label', 'set_id', 't_local', 't_local_iso', 't_perf', 'refined_t_local', 'valid', 'notes']


def digest(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


def segments(path):
    segs, cur = {}, None
    for l in open(path, encoding='utf-8'):
        t, k, lab = l.strip().split(',', 2)
        if k == 'start': cur = (float(t), lab)
        elif k == 'end' and cur: segs[lab.split()[0]] = (cur[0], float(t)); cur = None
    return segs


def load(rec, pose):
    meta = [json.loads(l) for l in open(rec / 'jetbot_meta.jsonl', encoding='utf-8') if l.strip()]
    rows = [l for l in open(pose, encoding='utf-8').read().splitlines() if l]
    assert len(meta) == len(rows)
    return meta, rows


def build(sid, split, src, meta, rows, t0, t1, labels, neg, hard_neg, summary_src):
    keep = [i for i, m in enumerate(meta) if t0 <= m['t_local'] < t1]
    rec = OUT / sid / 'recording'; (rec / 'jetbot').mkdir(parents=True, exist_ok=True); pdir = OUT / sid / 'pose'; pdir.mkdir(parents=True, exist_ok=True)
    with open(rec / 'jetbot_meta.jsonl', 'w', encoding='utf-8', newline='\n') as f:
        for i in keep: f.write(json.dumps(meta[i]) + '\n')
    with open(pdir / 'pose.jsonl', 'w', encoding='utf-8', newline='\n') as f:
        for i in keep: f.write(rows[i] + '\n')
    for i in keep:
        dst = rec / 'jetbot' / meta[i]['file']
        if not dst.exists(): os.link(src / 'jetbot' / meta[i]['file'], dst)
    s = json.load(open(summary_src, encoding='utf-8'))
    s.update(frames=len(keep), complete=True, metadata_sha256=digest(rec / 'jetbot_meta.jsonl'),
             outputs={'pose.jsonl': digest(pdir / 'pose.jsonl')}); s.pop('strikes', None)
    json.dump(s, open(pdir / 'summary.json', 'w', encoding='utf-8'), indent=1)
    lo, hi = meta[keep[0]]['t_local'], meta[keep[-1]]['t_local']   # tune_d4 requires every event inside the frame timeline
    clip = lambda ivs: [(max(a, lo), min(b, hi)) for a, b in ivs if min(b, hi) - max(a, lo) > 1.0]
    neg, hard_neg = clip(neg), clip(hard_neg)
    ev, n = [], 0
    def add(label, t, note=''):
        nonlocal n; n += 1; ev.append(dict(event_id=n, label=label, set_id='', t_local='%.6f' % t, t_local_iso='', t_perf='', refined_t_local='', valid='true', notes=note))
    for t in labels: add('lunge', t)
    for a, b in neg: add('neg_start', a); add('neg_end', b)
    for a, b in hard_neg: add('hard_neg_start', a); add('hard_neg_end', b)
    with open(OUT / sid / 'events.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=COLS); w.writeheader(); w.writerows(ev)
    t_first, t_last = meta[keep[0]]['t_local'], meta[keep[-1]]['t_local']
    print(sid, 'frames', len(keep), 'span %.1f s' % (t_last - t_first), 'lunges', len(labels), 'neg intervals', len(neg), 'hard', len(hard_neg))
    return dict(id=sid, split=split, source='jetbot', labels_reviewed=True, recording=sid + '/recording', predictions=sid + '/pose/pose.jsonl', events=sid + '/events.csv')


ev = sorted(float(r['refined_t_local'] or r['t_local']) for r in csv.DictReader(open(D / 'D4/events.csv', encoding='utf-8'))
            if r['label'] == 'lunge' and r['valid'].lower() == 'true')
assert len(ev) == 24, len(ev)
split_t = (ev[11] + ev[12]) / 2
L, N = D / 'D4_lunges', D / 'D4'
ml, rl = load(L, L / 'pose-final/pose.jsonl'); mn, rn = load(N, N / 'pose-neg/pose.jsonl')
sg = segments(N / 'segments.csv')


def away(a, b, labels):        # [a,b) minus guard windows around the labels, as intervals
    cuts = sorted((e - GUARD_S, e + GUARD_S) for e in labels if e + GUARD_S > a and e - GUARD_S < b)
    out, t = [], a
    for c0, c1 in cuts:
        if c0 > t: out.append((t, c0))
        t = max(t, c1)
    if t < b: out.append((t, b))
    return [(x, y) for x, y in out if y - x > 1.0]


tl0, tl1 = ml[0]['t_local'], ml[-1]['t_local'] + 1e-3
sess = [
    build('cal-lunge', 'calibration', L, ml, rl, tl0, split_t, ev[:12], away(tl0, split_t, ev[:12]), [], L / 'pose-final/summary.json'),
    build('cal-neg', 'calibration', N, mn, rn, sg['1'][0], sg['2'][1], [], [sg['1'], sg['2']], [], N / 'pose-neg/summary.json'),
    build('test-lunge', 'evaluation', L, ml, rl, split_t, tl1, ev[12:], away(split_t, tl1, ev[12:]), [], L / 'pose-final/summary.json'),
    build('test-neg', 'evaluation', N, mn, rn, sg['3'][0], sg['5'][1], [], [sg['3'], sg['4']], [sg['5']], N / 'pose-neg/summary.json'),
]
json.dump(dict(kind='D4', reviewed=True, sessions=sess, notes='built by build_w9_d4_sessions.py from data/D4 + data/D4_lunges; raw key-press labels; negatives derived from segments.csv and a 3 s guard around lunge labels'),
          open(OUT / 'manifest.json', 'w', encoding='utf-8'), indent=1)
print('manifest written', OUT / 'manifest.json')
