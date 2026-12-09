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
tot_hit=0; tot_fa=0; tot_s=0; res=[]
for k in range(6):
    trl=(fold_l!=k)&okl&(pos|neg_l); trn=(fold_n!=k)&okn&inn
    X=np.vstack([Xl[trl],Xn[trn]]); y=np.concatenate([pos[trl],np.zeros(trn.sum(),bool)]).astype(float)
    mu=X.mean(0); sd=X.std(0)+1e-6; w,b=L.fit_lr((X-mu)/sd,y,l2=1.0,iters=600)
    sc=lambda A:L.sigmoid(((A-mu)/sd)@w+b)
    # threshold: smallest thr s.t. training-negative episodes <= 1 per 5 min
    sn=sc(Xn); trn_idx=np.where((fold_n!=k)&inn)[0]; dur=len(trn_idx)*0.0  # seconds from timestamps
    tt=tn[trn_idx]; secs=sum(min(b,tt.max())-a for a,b in neg_spans)*(5/6)
    best=None
    for thr in np.linspace(0.5,0.999,60):
        fl=(sn[trn_idx]>thr)&okn[trn_idx]; fl=np.convolve(fl,[1,1],'same')>=2 if False else fl
        e=len(episodes_t(tt,fl)); 
        if e/(secs/300)<=1.0: best=thr; break
    thr=best if best is not None else 0.999
    # test: lunges of fold k
    m=(fold_l==k); tlk=tl[m]; flk=(sc(Xl[m])>thr)&okl[m]; ep=episodes_t(tlk,flk)
    labs=[t for t,s in zip(lt,sets) if sets_u.index(s)==k]
    hits=sum(any(t-0.5<=e<=t+1.0 for e in ep) for t in labs)
    mk=(fold_n==k)&inn; tnk=tn[mk]; fln=(sc(Xn[mk])>thr)&okn[mk]; fa=len(episodes_t(tnk,fln))
    # lunge-recording false alarms outside windows
    fa+=sum(not any(t-0.5<=e<=t+1.0 for t in lt) and not excl(e) for e in ep)
    ssec=(mk.sum()/max(len(tn),1))*sum(b-a for a,b in neg_spans)
    print('fold',sets_u[k],'thr %.3f'%thr,'hits',hits,'/',len(labs),'FA',fa,'neg s %.0f'%ssec); tot_hit+=hits; tot_fa+=fa; tot_s+=ssec
print('TOTAL hits',tot_hit,'/24  FA',tot_fa,'over %.0f s = %.2f per 5 min'%(tot_s,tot_fa/(tot_s/300)))
