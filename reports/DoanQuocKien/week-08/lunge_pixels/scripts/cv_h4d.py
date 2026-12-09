# Leave-one-set-out CV over ALL 24 lunges + all negatives; features include limb burst. Threshold chosen inside each training fold.
import numpy as np, lunge_methods as L
valid,invalid,segs,ab=L.setup(); lt=np.array([v[0] for v in valid]); sets=np.array([v[1] for v in valid])
bl=L.add_burst(L.features(L.load_frames(L.DATA/'D4_lunges/pose-final'))); bn=L.add_burst(L.features(L.load_frames(L.DATA/'D4/pose-neg')))
cov=(bn[0]['t'],bn[-1]['t'])
neg_spans=[(a,min(b,cov[1])) for k in '12345' for a,b in L.spans_of(segs,(k,)) if a<cov[1]]
def feats(fr):
    X=[];ok=[]
    for i,f in enumerate(fr):
        w=[g for g in fr[max(0,i-4):i+1] if g['ep']==f['ep'] and f['tc']-g['tc']<=0.3]
        def mx(k,d=0.0): 
            x=[g[k] for g in w if g.get(k) is not None]; return max(x) if x else None
        v=[mx('Barm_s'),mx('Ball_s'),mx('v'),mx('r'),mx('er'),f.get('Bbase')]
        good=all(x is not None for x in v)
        ok.append(good); X.append(np.clip(np.array(v if good else [0]*6,float),-5,40))
    return np.array(X),np.array(ok)
Xl,okl=feats(bl); Xn,okn=feats(bn)
tl=np.array([f['t'] for f in bl]); tn=np.array([f['t'] for f in bn])
inn=np.array([any(a<=t<b for a,b in neg_spans) for t in tn])
excl=lambda t:any(abs(t-x)<3 for x in list(lt)+invalid)
# negative frames: walking segments (neg recording) + lunge-recording frames far from labels
neg_l=np.array([not excl(t) for t in tl])
# fold id for negatives: by time block
blocks=np.array_split(np.arange(len(tn)),6); fold_n=np.zeros(len(tn),int)
for b,ix in enumerate(blocks): fold_n[ix]=b
sets_u=sorted(set(sets)); fold_l=np.zeros(len(tl),int)
for i,t in enumerate(tl):
    j=np.argmin(abs(lt-t)); fold_l[i]=sets_u.index(sets[j])
pos=np.zeros(len(tl),bool)
for t in lt: pos|=(tl>=t-0.2)&(tl<=t+0.6)
def episodes_t(times,fl): 
    out=[];last=None
    for t,f in zip(times,fl):
        if f:
            if last is None or t-last>L.MERGE_S: out.append(t)
            last=t
    return out

import itertools, json, sys
SYN=sys.argv[1]
def syn_data():
    ev=json.load(open(SYN+'/events.json')); X=[];y=[]
    for name,ts in ev.items():
        fr=L.add_burst(L.features(L.load_frames(SYN+'/'+name))); x,ok=feats(fr); t=np.array([f['t'] for f in fr])
        p=np.zeros(len(t),bool)
        for e in ts: p|=(t>=e-0.2)&(t<=e+0.6)
        X.append(x[ok]); y.append(p[ok])
    return np.vstack(X),np.concatenate(y).astype(float)
Xs,ys=syn_data(); print('synthetic frames',len(ys),'pos',int(ys.sum()))
def fit(X,y):
    mu=X.mean(0); sd=X.std(0)+1e-6; w,b=L.fit_lr((X-mu)/sd,y,l2=1.0,iters=600)
    return lambda A:L.sigmoid(((A-mu)/sd)@w+b)
tot={v:[0,0,0.0] for v in ('D4only','SynOnly','Syn+D4')}
for pair in itertools.combinations(range(6),2):
    te_l=np.isin(fold_l,pair); te_n=np.isin(fold_n,pair)
    trl=(~te_l)&okl&(pos|neg_l); trn=(~te_n)&okn&inn
    Xd=np.vstack([Xl[trl],Xn[trn]]); yd=np.concatenate([pos[trl],np.zeros(trn.sum(),bool)]).astype(float)
    models={'D4only':fit(Xd,yd),'SynOnly':fit(Xs,ys),'Syn+D4':fit(np.vstack([Xd,Xs]),np.concatenate([yd,ys]))}
    trn_idx=np.where((~te_n)&inn)[0]; tt=tn[trn_idx]; secs=sum(min(b,tt.max())-a for a,b in neg_spans)*(4/6)
    out=[]
    for name,sc in models.items():
        sn=sc(Xn); thr=0.999
        for th in np.linspace(0.5,0.999,60):
            if len(episodes_t(tt,(sn[trn_idx]>th)&okn[trn_idx]))/(secs/300)<=1.0: thr=th; break
        hits=0;nl=0;fa=0
        for k in pair:
            m=(fold_l==k); ep=episodes_t(tl[m],(sc(Xl[m])>thr)&okl[m]); labs=[t for t,s in zip(lt,sets) if sets_u.index(s)==k]
            hits+=sum(any(t-0.5<=e<=t+1.0 for e in ep) for t in labs); nl+=len(labs)
            fa+=sum(not any(t-0.5<=e<=t+1.0 for t in lt) and not excl(e) for e in ep)
        mk=te_n&inn; fa+=len(episodes_t(tn[mk],(sc(Xn[mk])>thr)&okn[mk])); ssec=(mk.sum()/len(tn))*sum(b-a for a,b in neg_spans)
        tot[name][0]+=hits; tot[name][1]+=fa; tot[name][2]+=ssec; out.append('%s thr %.3f %d/%d FA %d'%(name,thr,hits,nl,fa))
    print([sets_u[k] for k in pair],' | '.join(out),flush=True)
for n,(h,fa,s) in tot.items(): print('TOTAL',n,'recall %d/120 = %.2f'%(h,h/120),'FA %d over %.0f s = %.2f per 5 min'%(fa,s,fa/(s/300)))
