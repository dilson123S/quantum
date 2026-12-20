import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
from scipy.signal import lfilter
from book03 import *
def ewma(t,mature,err):
 order=np.lexsort((t,mature))
 order=order[np.isfinite(err[order])&np.isfinite(mature[order])]
 i=mature[order].searchsorted(t,side='left')
 val=lfilter([.05],[1.,-.95],err[order]) if len(order) else np.empty(0)
 return np.r_[0,val][i],np.r_[0,mature[order]][i]
def disjoint(t):
 q=np.sort(t);n=0;i=0
 while i<len(q):
  n+=1;i=int(q.searchsorted(q[i]+60*M))
 return n
def summary(ids,t,pay,actions):
 if not len(ids):return np.zeros(3),0,np.zeros(3)
 _,inv=np.unique(t[ids]//DAY,return_inverse=True)
 weights=1/np.bincount(inv)[inv]
 mean=weights@pay[ids]/weights.sum()
 return mean,disjoint(t[ids]),np.array([disjoint(t[ids][a!=0]) for a in actions[ids].T])
def pick(t,days,clean,maturity,pay,actions):
 # Outcome missing => never affects the selection until the day has actually ended.
 ok=np.flatnonzero(np.isfinite(maturity));order=ok[np.lexsort((t[ok],maturity[ok]))]
 at=maturity[order].searchsorted(t,side='left')
 recent=np.zeros((len(t),3));long=recent.copy();expert=np.zeros(len(t),int)
 status=np.full(len(t),'unknown',dtype='<U14')
 counts=np.zeros((len(t),6));limit=np.zeros(len(t));end=np.zeros(len(t))
 for day in np.unique(t//DAY):
  idx=np.flatnonzero(t//DAY==day)
  eligible=[i for i in days if i<day and i in clean][-20:]
  pool=ok[np.isin(t[ok]//DAY,eligible)]
  if len(pool):assert maturity[pool].max()<t[idx[0]]
  s,n,act=summary(pool,t,pay,actions)
  long[idx]=s
  if len(pool):end[idx]=maturity[pool].max()
  best=s.argmax()
  for i in idx:
   v=order[max(0,at[i]-50):at[i]]
   if len(v):limit[i]=maturity[v[-1]]
   counts[i,:4]=[len(v),len(eligible),n,act[best]]
   if not len(v):continue
   # Payoff is conditional on common paired episode. Abstention contributes zero.
   u=t[v]//DAY;unique,c=np.unique(u,return_counts=True)
   if len(unique)==1:r=pay[v].mean(axis=0)
   else:r=np.mean([pay[v[u==b]].mean(0) for b in unique],0)
   recent[i]=r;ne=disjoint(t[v]);counts[i,4:]=[ne,len(unique)]
   if len(eligible)<5 or n<5 or len(v)<50 or ne<5 or act[best]<5:continue
   status[i]='reference'
   if best and s[best]>max(0,s[0]) and r[best]>r[0] and (s==s[best]).sum()==1:
    expert[i]=best;status[i]='switch'
 assert (limit<t).all() and (end<t).all()
 return pd.DataFrame(dict(expert=np.array(models)[expert],status=status,pair_last=limit,session_last=end,
   **dict(zip(['n50','days20','blocks20','best_active','blocks50','days50'],counts.T)),
   **{f'{m}_R{a}':r[:,k] for a,r in [('20',long),('50',recent)] for k,m in enumerate(models)}))
def history(f,j,m,s,t,mat,ret,ev,act,fee,bias,days,clean,hist,drift):
 order=np.lexsort((t,mat));order=order[np.isfinite(mat[order])]
 for day in days:
  ix=(t//DAY==day);v=np.flatnonzero(ix&np.isfinite(mat))
  if not len(v):continue
  def row(a):
   obs=ret[a];err=obs-ev[a]
   uu,c=np.unique(t[a]//DAY,return_inverse=True)
   mass=np.bincount(c,weights=np.abs(obs))
   return dict(n=len(a),days=len(uu),blocks60=disjoint(t[a]),last=int(mat[a].max()),mean=obs.mean(),mean_ev=ev[a].mean(),bias=err.mean(),mae=abs(err).mean(),sd=obs.std(),cost=fee[a].mean(),frequency=act[a].mean(),abs_day_share=mass.max()/mass.sum() if mass.sum() else np.nan,day_se=np.std([obs[c==l].mean() for l in np.unique(c)],ddof=1)/np.sqrt(len(uu)) if len(uu)>1 else np.nan)
  z=dict(fold=f,sym=j,model=m,side=s,day_i=day)
  drift.append(dict(**z,**row(v),previous_bias=bias[v[0]],mae_after=np.mean(abs(ret[v]-ev[v]-bias[v])),mae_before=abs(ret[v]-ev[v]).mean()))
  known=order[mat[order]<(day+1)*DAY]
  good_days=[i for i in days if i<=day and i in clean][-20:]
  for k,h in [('last50',known[-50:]),('sessions20',known[np.isin(t[known]//DAY,good_days)])]:
   if not len(h):continue
   stat=row(h)
   hist.append(dict(**z,asof=(day+1)*DAY,window=k,**stat,state='unknown' if (stat['blocks60']<5 or (len(h)<50 if k=='last50' else stat['days']<5)) else 'descriptive'))
def run():
 room()
 z=scores(); y=pd.read_parquet(A/'economic_experiences.parquet',filters=[('request','>=',int(z.request.min())),('action','>',0)],columns=[oid,'why','entry_ms','exit_ms','net_r','execution_cost','side','distance','expiry'])
 hist=[];drift=[];choices=[];preds=[];labels=[]
 for (f,j),g in z.groupby(['fold','sym']):
  print(f,j,d.utc(),flush=True);room()
  days=sorted(set(z.day_i[z.fold==f]))
  t=g.request.to_numpy();key=g[[oid,'fold','sym','symbol','request','day_i']].reset_index(drop=True)
  ys=[y[y.side==b].set_index(oid).loc[g[oid]] for b in [1,-1]]
  clean={i for i in days if (t//DAY==i).any() and not any((a.why.to_numpy()[t//DAY==i]==-2).any() for a in ys)}
  mat=np.stack([a.exit_ms.where(a.why>0).to_numpy() for a in ys],1)
  ret=np.stack([a.net_r.where(a.why>0).to_numpy() for a in ys],1)
  np.testing.assert_allclose(ret,g[['buy_net_r','sell_net_r']].where(np.isfinite(mat)).values,atol=2e-6)
  assert np.all((mat>t[:,None])|np.isnan(mat))
  common=mat.max(1)
  val=np.stack([g[[m+'_'+s for s in sides]].values for m in models],1)
  assert np.isfinite(val).all()
  actions=np.stack([decide(x) for x in val.transpose(1,0,2)],1)
  pay=np.where(actions==0,0,np.where(actions==1,ret[:,0,None],ret[:,1,None]))
  picklog=pick(t,days,clean,common,pay,actions);bias=np.zeros_like(ret)
  for h,m in enumerate(models):
   for b,s in enumerate(sides):
    a=ys[b];ev=val[:,h,b];real=ret[:,b];ex=mat[:,b]
    act=actions[:,h]==1-2*b
    err=real-ev
    adj,seal=ewma(t,ex,err);assert (seal<t).all()
    if h==0:bias[:,b]=adj
    fee=a.execution_cost.values
    history(f,j,m,s,t,ex,real,ev,act,fee,adj,days,clean,hist,drift)
    preds.append(key.assign(model=m,side=s,prediction=ev,selected=act,prior_bias=adj,last_used_ms=seal,uncertainty_sd=g[m+'_sd_'+s].values if m+'_sd_'+s in g else np.nan))
    labels.append(key.assign(model=m,side=s,realized=real,execution_cost=fee,why=a.why.values,mature_ms=ex,paired_ms=common,error=err).loc[np.isfinite(ex)])
  p=pd.concat([key,picklog],axis=1)
  p[['pair_last','session_last']]=p[['pair_last','session_last']].astype('i8')
  p['P0']=actions[:,0]
  for k,r in [('P1',val[:,0]+bias),('P2',(val[:,0]+val[:,2])*.5),('P3',val[np.arange(len(g)),pd.Categorical(p.expert,categories=models).codes])]:
   p[k]=decide(r);p[k+'_buy']=r[:,0];p[k+'_sell']=r[:,1]
  choices.append(p)
 c=pd.read_parquet(A/'core_requests.parquet');c=c[c.request>=int(min(z.request))]
 k=c[["symbol","request","sym"]].copy();k['model']='Core';k['core_id']=c.id;k['side']=np.where(c.side==1,'buy','sell');k['day_i']=c.request//DAY;k['fold']=(c.request>=pd.Timestamp('2026-07-01').value//1000000).astype(int)
 preds.append(k.assign(selected=True));labels.append(k.assign(realized=c.net_r,mature_ms=c.exit_ms,why=c.why,execution_cost=c.gross_ticks/c.distance-c.net_r).loc[c.why>0])
 for items,name in [(preds,'expert_predictions'),(labels,'matured_experiences')]:
  for u in items:
   if oid in u:u[oid]=u[oid].astype('Int64')
  pd.concat(items,ignore_index=True).to_parquet(R/(name+'.parquet'),compression='zstd',index=False)
 csv('expert_selection',pd.concat(choices).sort_values(['request','sym']));csv('calibration_drift',drift);csv('window_stats',hist)
 print('competence ready')
if __name__=='__main__':run()
