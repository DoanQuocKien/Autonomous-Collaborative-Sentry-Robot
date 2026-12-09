# Pooled oracle-threshold report over the 15 leave-two-out folds: recall vs false triggers per 5 min (threshold picked on the held-out data = favourable to the method).
import sys, json, numpy as np
seeds = sys.argv[1:] or ['0']; sys.argv = ['x']; exec(open('cv_all.py').read().split('tot_hit=0')[0])
R = [json.load(open('cnn_res_s%s.json' % s)) for s in seeds]
import os
K=int(os.environ.get('K','1'))
def pers(fl):
    fl=np.asarray(fl,bool); return np.array([i>=K-1 and fl[i-K+1:i+1].all() for i in range(len(fl))],bool)
def run(thr):
    hits = fa = 0; secs = 0.0; nl = 0
    for res in R:
        for f in res:
            pair = f['pair']; li = np.array(f['l_idx'], int); sc = np.array(f['l_sc'])
            for k in pair:
                m = fold_l[li] == k; ep = episodes_t(tl[li][m], pers(sc[m] > thr)); labs = [t for t, s in zip(lt, sets) if sets_u.index(s) == k]
                hits += sum(any(t - 0.5 <= e <= t + 1.0 for e in ep) for t in labs); nl += len(labs)
                fa += sum(not any(t - 0.5 <= e <= t + 1.0 for t in lt) and not excl(e) for e in ep)
            ni = np.array(f['n_idx'], int); ns = np.array(f['n_sc']); fa += len(episodes_t(tn[ni], pers(ns > thr)))
            secs += (np.isin(fold_n, pair) & inn).sum() / len(tn) * sum(b - a for a, b in neg_spans)
    return hits, nl, fa, secs
print('thr  recall   FA/5min')
for thr in [0.5, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999]:
    h, nl, fa, s = run(thr); print('%.3f  %d/%d = %.2f   %.2f' % (thr, h, nl, h / nl, fa / (s / 300)))
