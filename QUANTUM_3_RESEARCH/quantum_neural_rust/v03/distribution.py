import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
from nanojev.temporal_validation import folds
from nanojev.datasets import load as dataset
def run():
 room()
 v,x,y,ok=dataset()
 del x
 stats=[];reference=[];bins=[];checks=[]
 for f,(train,val,cal,test) in folds(v.request.values,d.CFG):
  tr=train[ok[train]];w=load(f)
  assert len(tr)==[28342,63751][f]
  for j,s in enumerate(d.SY):
   room();print(f,j,d.utc(),flush=True)
   cols=['ctx_lr5','ctx_atr_rel5','ctx_spread_rel5','ctx_er5']
   iq=(v.sym.values==j)
   a=tr[iq[tr]];h=test[iq[test]]
   fp=S/f'shift{f}_{j}.parquet'
   if not fp.exists():
    frames={k:pd.read_parquet(A/f'features_{j}_{k}.parquet',columns=orig.F) for k in orig.TF}
    z=predict(v.loc[np.r_[a,h]],frames,w)
    z.to_parquet(fp)
   z=pd.read_parquet(fp);assert np.array_equal(z.index,np.r_[a,h])
   z[cols]=v[cols].loc[z.index]
   for field in ['ctx_cost','ctx_vol5']:
    p,q=np.quantile(v.loc[a,field],[1/3,2/3]);bins.append(dict(fold=f,sym=j,field=field,q1=p,q2=q))
   for m in models:
    raw=z[[m+'_raw_'+u for u in sides]]
    r=z[cols].copy()
    if m!='Logit':r['embedding']=z.embedding
    r['buy']=raw.iloc[:,0];r['sell']=raw.iloc[:,1];r['proposal']=(raw.max(axis=1)>=.1).astype(float)
    for b,side in enumerate(sides):reference.append(dict(fold=f,sym=j,model=m,side=side,n=len(a),baseline=y[a,b,1].mean(),raw_prediction=raw.loc[a].iloc[:,b].mean()))
    for field in r:
     ref=r.loc[a,field].to_numpy('f8');mu=ref.mean();sd=ref.std()
     edges=np.unique(np.quantile(ref,np.arange(1,10)/10)) if field!='proposal' else np.array([.5])
     def freq(x):
      b=np.bincount(np.searchsorted(edges,x),minlength=len(edges)+1)+.5
      return b/b.sum()
     p=freq(ref);cp=cn=0.
     for t,u in r.loc[h,field].groupby(v.day_i.loc[h]):
      q=freq(u.values);psi=np.dot(q-p,np.log(q/p))
      ds=(u.mean()-mu)/sd if sd>1e-9 else np.nan
      cp=max(0,cp+ds-.5);cn=max(0,cn-ds-.5)
      stats.append(dict(fold=f,sym=j,model=m,day_i=t,field=field,ref_mean=mu,ref_sd=sd,mean=u.mean(),z_abs=abs(ds),psi=psi,cusum=max(cp,cn),n=len(u)))
   checks.append(dict(fold=f,sym=j,train=len(a),test=len(h),train_max=v.request.loc[a].max(),test_min=v.request.loc[h].min()))
 csv('reference',reference);csv('terciles',bins);csv('distribution_shift',stats);csv('training_reference_audit',checks)
if __name__=='__main__':run()
