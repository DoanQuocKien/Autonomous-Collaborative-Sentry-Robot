"""D4 lunge detector methods M1-M4 on recorded pose (offline, CPU only, seeds fixed).

  python lunge_methods.py dev     tune on rounds 1-2 + dev negatives (segments 1,2), write params_dev.json
  python lunge_methods.py final   run the FROZEN params_dev.json once on rounds 3-4 + held-out negatives (segments 3,4,5)

Splits (fixed before looking at held-out results): labels 1-12 in events.csv time order = rounds 1-2 = DEV;
labels 13-24 = rounds 3-4 = HELD OUT. Negatives: segments 1,2 = DEV; 3,4,5 = HELD OUT.
Matching: a hit is an episode (merged <=1.0 s) inside [t_label-0.5, t_label+1.0] s of the key press (agreed a priori),
sensitivity window [-0.5,+1.5] also shown. References: docs/Research References.md (R1..R34).
"""
import csv, json, math, sys
from pathlib import Path
import numpy as np
import cv2

ROOT = Path('D:/CS532/Autonomous Collaborative Sentry Robot')
DATA = ROOT / 'data'
OUT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from tools.d4_eval import parse_segments          # segment windows (laptop t_local)

CAM = json.load(open(ROOT / 'calib/camera.json'))
K = np.array(CAM['K'], np.float64); D = np.array(CAM['D'], np.float64).reshape(4, 1)
KP_CONF = 0.5
BONE_SEL = ('torso', 'body', 'leg')   # yaw-invariant vertical lengths; shoulder/hip widths change with body rotation
L_SHOULDER_M = 0.40          # assumed shoulder width (knob; calibrate per subject from frames beyond ~2.1 m)
L_TORSO_M = 0.50
WIN_S = 0.15                 # slope window for the log-scale rate
MIN_THETA = 0.02            # rad: ignore bones smaller than this (keypoint jitter dominates)
GAP_MAX_S = 0.12             # frame gap that resets the history
MERGE_S = 1.0
HIT = (0.5, 1.0)             # window around the key press (s before, s after)
HIT_WIDE = (0.5, 1.5)
BONES = {'sh': (5, 6), 'hip': (11, 12)}        # + torso (mid shoulders - mid hips)


def rays(pts):
    u = cv2.fisheye.undistortPoints(np.asarray(pts, np.float64).reshape(-1, 1, 2), K, D).reshape(-1, 2)
    v = np.hstack([u, np.ones((len(u), 1))])
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def ang(a, b):
    return float(np.arccos(np.clip(np.dot(a, b), -1, 1)))


def load_frames(pose_dir):
    """Per-frame feature dict list; tolerant of a torn last line (detector still writing)."""
    data = (Path(pose_dir) / 'strikes.jsonl').read_bytes().split(b'\n')
    data.pop()
    fr = []
    for line in data:
        r = json.loads(line)
        f = dict(t=r['t'], tc=r['t_cap'], ep=r['epoch'], n=r['people_count'], strike=bool(r['strike']), ok=False)
        if r['people_count'] == 1 and r['keypoints_xy']:
            xy = np.array(r['keypoints_xy'], np.float64); cf = np.array(r['keypoints_conf'], np.float64)
            inside = (xy[:, 0] > 2) & (xy[:, 0] < 637) & (xy[:, 1] > 2) & (xy[:, 1] < 477)
            good = (cf > KP_CONF) & inside
            R = rays(xy)
            th = {}
            if good[5] and good[6]: th['sh'] = ang(R[5], R[6])
            if good[11] and good[12]: th['hip'] = ang(R[11], R[12])
            if good[[5, 6, 11, 12]].all():
                ms = rays((xy[5] + xy[6]) / 2)[0]; mh = rays((xy[11] + xy[12]) / 2)[0]
                th['torso'] = ang(ms, mh)
                if good[0]: th['body'] = ang(rays(xy[0])[0], mh)
                if good[15] and good[16]: th['leg'] = ang(mh, rays((xy[15] + xy[16]) / 2)[0])
            wr = []
            if 'torso' in th:                         # normalise by torso length: shoulder width collapses when side-on
                for w, s in ((9, 5), (10, 6)):
                    if good[w] and good[s]: wr.append(ang(R[w], R[s]) / th['torso'])
            b = r['bbox']
            f.update(ok=True, R=R, good=good, th=th, e=max(wr) if wr else None, area=(b[2] - b[0]) * (b[3] - b[1]),
                     area_rule=bool(r['strike']))
        fr.append(f)
    return fr


def theil_sen(tt, y):
    sl = [(y[j] - y[i]) / (tt[j] - tt[i]) for i in range(len(tt)) for j in range(i + 1, len(tt)) if tt[j] - tt[i] > 1e-6]
    return float(np.median(sl)) if sl else None


def features(fr, win_s=None):
    """Add r (1/s, robust log-scale expansion rate), v (m/s closing speed), er (1/s wrist-thrust rate) causally.
    Slopes are Theil-Sen over the last win_s seconds (keypoints are noisy; R3, R7)."""
    win_s = WIN_S if win_s is None else win_s
    hist = []
    for f in fr:
        f['r'] = f['v'] = f['er'] = None
        if not f['ok']:
            hist = []
            continue
        if hist and (f['ep'] != hist[-1]['ep'] or f['tc'] - hist[-1]['tc'] > GAP_MAX_S):
            hist = []
        hist.append(f)
        hist = [h for h in hist if f['tc'] - h['tc'] <= win_s + 1e-9]
        if len(hist) < 4:
            continue
        tt = [h['tc'] - f['tc'] for h in hist]
        rates = []
        for b in BONE_SEL:
            if all(b in h['th'] and h['th'][b] > MIN_THETA for h in hist):
                rates.append(theil_sen(tt, [math.log(h['th'][b]) for h in hist]))
        rates = [x for x in rates if x is not None]
        if rates:
            f['r'] = float(np.median(rates))
            tos = [h['th']['torso'] for h in hist if 'torso' in h['th']]
            Z = L_TORSO_M / float(np.median(tos)) if len(tos) == len(hist) else None
            f['v'] = f['r'] * Z if Z else None
        es = [h['e'] for h in hist]
        if all(e is not None for e in es):
            f['er'] = theil_sen(tt, es)
    return fr


def trig_m1(f, p):   # expansion + closing-speed gate
    return f['v'] is not None and f['v'] > p['v_c'] and f['r'] > 1.0 / p['tau_c']


def trig_m3(f, p):   # wrist thrust, torso not retreating
    return f['er'] is not None and f['er'] > p['e_c'] and f['r'] is not None and f['r'] > p['r0']


def run_rule(fr, p, method):
    """Frame-level trigger flags for each method."""
    if method == 'M5':
        return m5_flags(fr, p)
    if method == 'M6':
        return m6_flags(fr, p)
    out = []
    g = 0.0; prev = None
    for f in fr:
        if method == 'area':
            out.append(f['strike'])
        elif method == 'M1':
            out.append(trig_m1(f, p))
        elif method == 'M2':     # EMA-smoothed v, CUSUM
            if f['v'] is None or (prev and (f['ep'] != prev['ep'] or f['tc'] - prev['tc'] > GAP_MAX_S)):
                g = 0.0
            if f['v'] is not None:
                dt = (f['tc'] - prev['tc']) if prev and prev['ep'] == f['ep'] else 0.0
                g = max(0.0, g + (f['v'] - p['k']) * dt)
            out.append(g > p['h'])
        elif method == 'M3':
            out.append(trig_m3(f, p))
        elif method == 'M1|M3':
            out.append(trig_m1(f, p['m1']) or trig_m3(f, p['m3']))
        prev = f
    return out


def episodes(fr, flags):
    first = []; last = None            # an episode is keyed by its FIRST trigger time
    for f, fl in zip(fr, flags):
        if fl:
            if last is None or f['t'] - last > MERGE_S:
                first.append(f['t'])
            last = f['t']
    return first


def score(fr, flags, labels, spans_neg, hit=HIT, excluded=()):
    """recall over labels; false-alarm episodes outside label windows inside spans_neg (and not excluded)."""
    eps = episodes(fr, flags)
    hits = 0
    used = set()
    for lab in labels:
        c = [i for i, e in enumerate(eps) if i not in used and lab - hit[0] <= e <= lab + hit[1]]
        if c:
            hits += 1; used.add(c[0])
    inwin = lambda e: any(lab - hit[0] <= e <= lab + hit[1] for lab in labels)
    inneg = lambda e: any(a <= e < b for a, b in spans_neg)
    exc = lambda e: any(a <= e < b for a, b in excluded)
    fa = [e for i, e in enumerate(eps) if i not in used and not inwin(e) and inneg(e) and not exc(e)]
    return dict(hits=hits, n=len(labels), fa=len(fa), fa_t=[round(e, 1) for e in fa])


def setup():
    ev = [r for r in csv.DictReader(open(DATA / 'D4/events.csv')) if r['label'] == 'lunge']
    valid = [(float(r['t_local']), r['set_id']) for r in ev if r['valid'].strip().lower() == 'true']
    invalid = [float(r['t_local']) for r in ev if r['valid'].strip().lower() != 'true']
    valid.sort()
    segs, aborted = parse_segments(DATA / 'D4/segments.csv')
    return valid, invalid, segs, aborted


def load_all():
    lun = features(load_frames(DATA / 'D4_lunges/pose-final'))
    neg = features(load_frames(DATA / 'D4/pose-neg'))
    return lun, neg


def lunge_spans(valid, invalid, lo, hi):
    """lunge-recording negative time between lunges: [lo,hi) minus +-3 s around labels and invalid labels."""
    return [(lo, hi)], [(t - 3, t + 3) for t in [v[0] for v in valid] + invalid]


# ----------------------------------------------------------------------------- M5: limb-burst from rest
J_ARM = (7, 8, 9, 10)      # elbows, wrists
J_ALL = (0, 7, 8, 9, 10, 13, 14, 15, 16)


def add_burst(fr, med_n=3, base_lo=1.5, base_hi=0.3):
    """Barm / Ball: max angular speed of arm / all limb joints divided by torso angular length (1/s), causal median of
    med_n frames (kills 1-2 frame pose glitches); Bbase: median of Barm_s in [t-base_lo, t-base_hi] (rest level before)."""
    prev = None
    for f in fr:
        f['Barm'] = f['Ball'] = None
        if not f['ok'] or 'torso' not in f['th']:
            prev = None
            continue
        if prev and prev['ep'] == f['ep'] and 0 < f['tc'] - prev['tc'] <= GAP_MAX_S:
            dt = f['tc'] - prev['tc']
            sp = {i: ang(f['R'][i], prev['R'][i]) / dt / f['th']['torso'] for i in J_ALL if f['good'][i] and prev['good'][i]}
            if sp:
                f['Ball'] = max(sp.values()); arm = [v for i, v in sp.items() if i in J_ARM]
                f['Barm'] = max(arm) if arm else None
        prev = f
    for key in ('Barm', 'Ball'):
        for i, f in enumerate(fr):
            w = [g[key] for g in fr[max(0, i - med_n + 1):i + 1] if g[key] is not None and g['ep'] == f['ep']]
            f[key + '_s'] = float(np.median(w)) if len(w) == med_n else None
    j0 = 0
    for i, f in enumerate(fr):
        while fr[j0]['tc'] < f['tc'] - base_lo or fr[j0]['ep'] != f['ep']:
            j0 += 1
        w = [g['Barm_s'] for g in fr[j0:i + 1] if g['Barm_s'] is not None and g['ep'] == f['ep'] and f['tc'] - g['tc'] >= base_hi]
        f['Bbase'] = float(np.median(w)) if len(w) >= 4 else None
    return fr


def m5_flags(fr, p):
    key = 'Barm_s' if p.get('arm', True) else 'Ball_s'
    fl = []; run = 0
    for f in fr:
        x = f.get(key)
        ok = x is not None and p['b_c'] < x < p.get('b_max', 1e9) and (f.get('Bbase') is None or f['Bbase'] < p['b0'])
        run = run + 1 if ok else 0
        fl.append(run >= p['n'])
    return fl


def add_sta_lta(fr, sta_n=3, lta_lo=1.5, lta_hi=0.3):
    """M6 (STA/LTA, R45): STA = mean of Barm^2 over the last sta_n frames, LTA = mean over [t-lta_lo, t-lta_hi]."""
    j0 = 0
    for i, f in enumerate(fr):
        f['sta'] = f['lta'] = None
        w = [g['Barm'] for g in fr[max(0, i - sta_n + 1):i + 1] if g['Barm'] is not None and g['ep'] == f['ep']]
        if len(w) == sta_n:
            f['sta'] = float(np.mean(np.square(w)))
        while fr[j0]['tc'] < f['tc'] - lta_lo or fr[j0]['ep'] != f['ep']:
            j0 += 1
        w = [g['Barm'] ** 2 for g in fr[j0:i + 1] if g['Barm'] is not None and g['ep'] == f['ep'] and f['tc'] - g['tc'] >= lta_hi]
        if len(w) >= 4:
            f['lta'] = float(np.mean(w))
    return fr


def m6_flags(fr, p):
    return [f.get('sta') is not None and f.get('lta') is not None and f['sta'] > p['R'] * f['lta'] and f['sta'] ** 0.5 > p['b_c'] for f in fr]


# ----------------------------------------------------------------------------- experiment driver
R_GRID = [2, 3, 4, 6, 8, 12, 20]
V_GRID = [0.8, 1.0, 1.2, 1.5, 1.8, 2.2, 2.6, 3.0, 4, 6]
TAU_GRID = [3.0, 2.0, 1.5, 1.0, 0.7]          # permissive -> conservative
K_GRID = [0.5, 1, 1.5, 2, 3]
H_GRID = [0.05, 0.1, 0.2, 0.4, 0.8]
E_GRID = [0.5, 1, 1.5, 2, 3, 4, 6, 8]
R0_GRID = [0.0, 0.2, 0.4]
WINS = [0.25, 0.35]
B_GRID = [4, 5, 5.5, 6, 7, 8, 9, 10]
N_GRID = [2, 3, 4, 5]
B0_GRID = [1.5, 2, 2.5, 3, 4]


def spans_of(segs, ids):
    out = []
    for k, v in segs.items():
        if '/' in k:
            continue
        if k.split()[1] in ids:
            out += v
    return out


def evaluate(lun, neg, p, method, labels, lun_span, lun_excl, neg_spans, hit=HIT):
    fl = run_rule(lun, p, method)
    a = score(lun, fl, labels, lun_span, hit, lun_excl)
    fn = run_rule(neg, p, method)
    b = score(neg, fn, [], neg_spans, hit)
    return dict(hits=a['hits'], n=a['n'], fa_lunrec=a['fa'], fa_neg=b['fa'], fa=a['fa'] + b['fa'], fa_t=a['fa_t'] + b['fa_t'])


def grid_for(method):
    if method == 'M1':
        return [dict(v_c=v, tau_c=t, _c=i + (len(TAU_GRID) - j)) for i, v in enumerate(V_GRID) for j, t in enumerate(TAU_GRID)]
    if method == 'M2':
        return [dict(k=k, h=h, _c=i + j) for i, k in enumerate(K_GRID) for j, h in enumerate(H_GRID)]
    if method == 'M5':
        return [dict(b_c=b, n=n, b0=b0, _c=i + j + k) for i, b in enumerate(B_GRID) for j, n in enumerate(N_GRID) for k, b0 in enumerate(B0_GRID)]
    if method == 'M6':
        return [dict(R=r, b_c=b, _c=i + j) for i, r in enumerate(R_GRID) for j, b in enumerate(B_GRID)]
    if method == 'M3':
        return [dict(e_c=e, r0=r, _c=i + j) for i, e in enumerate(E_GRID) for j, r in enumerate(R0_GRID)]


FA_BUDGET = 3     # dev false-alarm episodes allowed (~18 min of dev negatives -> < 1 per 5 min)


def pick(results):
    """max dev recall subject to dev false alarms <= FA_BUDGET; ties -> fewer FA, then most conservative."""
    ok = [r for r in results if r['fa'] <= FA_BUDGET]
    best = max(r['hits'] for r in ok)
    c = [r for r in ok if r['hits'] == best]
    m = min(r['fa'] for r in c)
    return max([r for r in c if r['fa'] == m], key=lambda r: r['p']['_c'])


def sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


def fit_lr(X, y, l2=1.0, iters=400, lr=0.1):
    w = np.zeros(X.shape[1]); b = 0.0
    pw = (len(y) - y.sum()) / max(y.sum(), 1)            # class balance
    sw = np.where(y == 1, pw, 1.0)
    for _ in range(iters):
        p = sigmoid(X @ w + b)
        g = (p - y) * sw
        w -= lr * ((X.T @ g) / len(y) + l2 * w / len(y)); b -= lr * g.mean()
    return w, b


def feat4(fr):
    """M4 features per frame: causal max over last 5 single-person frames of v, r, er (None -> not usable)."""
    out = []
    for i, f in enumerate(fr):
        win = [g for g in fr[max(0, i - 4):i + 1] if g['ok'] and f['ep'] == g['ep'] and f['tc'] - g['tc'] <= 0.3]
        vs = [g['v'] for g in win if g['v'] is not None]; rs = [g['r'] for g in win if g['r'] is not None]
        es = [g['er'] for g in win if g['er'] is not None]
        out.append(None if not (vs and rs and es) else np.array([np.clip(max(vs), -5, 40), np.clip(max(rs), -2, 15), np.clip(max(es), -5, 60)]))
    return out


def m4_flags(fr, F, w, b, mu, sd, thr, need=2):
    fl = []; run = 0
    for x in F:
        if x is None:
            run = 0; fl.append(False); continue
        p = sigmoid(((x - mu) / sd) @ w + b)
        run = run + 1 if p > thr else 0
        fl.append(run >= need)
    return fl
