import sys, glob, numpy as np
R='D:/CS532/Autonomous Collaborative Sentry Robot/data/public/harmony4d_sword2_test/extracted/05_sword2/'
for seq in ('009_sword2',):
    fs=sorted(glob.glob(R+seq+'/processed_data/poses3d/*.npy'))
    P=[np.load(f,allow_pickle=True).item() for f in fs]
    print(seq,len(P),sorted(P[0].keys()), [ (k,v.shape) for k,v in P[0].items()][:3])
    A=np.stack([p['aria01'][:,:3] for p in P if 'aria01' in p and 'aria02' in p]); B=np.stack([p['aria02'][:,:3] for p in P if 'aria01' in p and 'aria02' in p])
    print(A.shape, 'z range', A[...,2].min(), A[...,2].max())
    hipA=A[:,[11,12]].mean(1); hipB=B[:,[11,12]].mean(1)
    d=np.linalg.norm(hipA[:,:2]-hipB[:,:2],axis=1); print('dist m', np.percentile(d,[0,10,50,90,100]))
    v=np.linalg.norm(np.diff(hipA[:,:2],axis=0),axis=1); print('hip step/frame', np.percentile(v,[50,90,99,100]))
    # wrist speeds
    w=np.linalg.norm(np.diff(A[:,[9,10],:],axis=0),axis=2).max(1); print('wrist step', np.percentile(w,[50,90,99,100]))
