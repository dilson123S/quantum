"""Outcome dependence diagnostic. No signal or model selection. Same masked training labels."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from episodes import *
def corr(h):
 n,x,y,xx,yy,xy=h.T
 return (xy-x*y/n)/np.sqrt((xx-x*x/n)*(yy-y*y/n))
def pairs():
 out=[];weights=[]
 for f in (0,1):
  a=extract(f)
  q=pq.read_table(R/f'episodes_train_{f}.parquet',use_threads=False)
  z={k:q[k].to_numpy() for k in q.column_names}
  assert np.array_equal(z['id'],a['observation_id']) and np.array_equal(z['side'],a['side'])
  v=a['net_r'];t=z['decision_ms'];day=t//86400000;w=z['weight'];w=w/w.sum()
  for col in ['episode','block60','sym','session','side']:
   _,ix=np.unique(z[col],return_inverse=True)
   for how,ws in [('original',np.ones_like(v)/len(v)),('block',w)]:
    m=np.bincount(ix,weights=ws)
    weights.append(dict(fold=f,group=col,mode=how,largest=m.max(),mass_top10=np.sort(m)[-10:].sum(),kish_concentration=1/(m@m)))
  for i,j,k in [(s,s,k) for s in range(4) for k in (5,60)]+[(1,2,0),(1,3,0),(2,3,0)]:
   for sign in [1,-1]:
    x=np.flatnonzero((z['sym']==i)&(z['side']==sign))
    y=np.flatnonzero((z['sym']==j)&(z['side']==sign))
    tx=t[x]+k*60000
    _,l,r=np.intersect1d(tx,t[y],return_indices=True)
    l=x[l];r=y[r];same=day[l]==day[r];l=l[same];r=r[same]
    assert (t[l]+k*60000==t[r]).all()
    a1=v[l];a2=v[r]
    binary=(z['entry_ms'][l]<z['end_excl_ms'][r])&(z['entry_ms'][r]<z['end_excl_ms'][l])
    matrix=np.stack([np.ones_like(a1),a1,a2,a1*a1,a2*a2,a1*a2],1)
    unique,lab=np.unique(day[l],return_inverse=True)
    h=np.zeros((len(unique),6));np.add.at(h,lab,matrix)
    rng=np.random.default_rng(4711)
    samples=corr(h[rng.integers(len(h),size=(2000,len(h)))].sum(axis=1))
    rho=corr(h.sum(0));assert abs(rho-np.corrcoef(a1,a2)[0,1])<1e-7
    lo,hi=np.quantile(samples,[.025,.975])
    out.append(dict(fold=f,a=i,b=j,side=sign,lag_min=k,pairs=len(l),sessions=len(h),overlap=binary.mean(),rho=rho,lo_day=lo,hi_day=hi))
  del a,z,q
 write('paired_dependence',out);write('mass_comparison',weights)
 print('PASS',len(out),'fixed contrasts, exact timestamps, training only, 2000 resamples of UTC days per descriptive interval')
if __name__=='__main__':pairs()
