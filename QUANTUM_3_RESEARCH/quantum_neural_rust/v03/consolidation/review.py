"""Only completed UTC sessions. Do not infer before the preregistered review."""
from base03 import *
from consolidation.books import ARMS
def stats(rows,n,paths):
 daily=np.zeros(n);counts=np.zeros(n)
 for i,net,r in rows:daily[i]+=net;counts[i]+=1
 p=np.array([net for i,net,r in rows]);cur=np.r_[0.,np.cumsum(p)]
 peak=dd=bal=0
 for lo,hi,dip,final in paths:
  dd=max(dd,dip,peak-bal-lo);peak=max(peak,bal+hi);bal+=final
 return dict(entries=len(p),net=float(p.sum()),avg_per_day=float(counts.mean()),median=float(np.median(counts)),frequency=dict(zip(*[a.tolist() for a in np.unique(counts.astype(int),return_counts=True)])),
             expectancy_R=float(np.mean([r for i,x,r in rows])) if rows else None,
             PF=float(p[p>0].sum()/-p[p<0].sum()) if (p<0).any() else None,
             realized_DD=float((np.maximum.accumulate(cur)-cur).max()),floating_DD=dd,complete_equity=abs(bal-p.sum())<1e-6,
             daily_net=daily.tolist(),daily_counts=counts.tolist())
def primary(all_stats,days,coverage):
 refs=[('Hybrid','Core'),('Hybrid','V1'),('P3','V1')]
 n=len(days);weeks,ids=np.unique((np.asarray(days,dtype='i8')+3)//7,return_inverse=True)
 ready=n==120 and coverage>=.9 and len(weeks)>=24
 rng=np.random.default_rng(4711)
 if ready:ix=rng.integers(len(weeks),size=(10000,len(weeks)))
 out=[]
 for a,b in refs:
  x,y=all_stats[a],all_stats[b]
  z=np.array(x['daily_net'])-y['daily_net']
  item=dict(compare=a+'-'+b,increment=float(z.sum()),sessions=n,weeks=len(weeks),conclusion='insufficient')
  out.append(item)
  if not ready or min(x['entries'],y['entries'])<100 or not x['complete_equity'] or not y['complete_equity']:continue
  sums=np.bincount(ids,weights=z);counts=np.bincount(ids)
  boot=sums[ix].sum(1)/counts[ix].sum(1)
  lower,upper=np.quantile(boot,[.025,.975])
  p=(1+np.count_nonzero(boot-z.mean()>=z.mean()))/10001
  econ=x['net']>0 and x['expectancy_R']>0 and 2<=x['avg_per_day']<=5 and x['floating_DD']<=1.25*y['floating_DD'] and min(z[:60].sum(),z[60:].sum(),z.sum()-sums.max())>0
  item.update(p=float(p),low=float(lower),high=float(upper),mean=float(z.mean()),economics=bool(econ),halves=[float(z[:60].sum()),float(z[60:].sum())],without_best_week=float(z.sum()-sums.max()))
 prev=0
 for i,r in enumerate(sorted(out,key=lambda v:v.get('p',1))):
  if 'p' not in r:continue
  r['holm']=prev=max(prev,min(1.,r['p']*(3-i)))
  r['conclusion']='reject economics' if not r['economics'] else 'supports comparison only' if prev<.05 and r['low']>0 else 'insufficient'
 return out
def review(c,start,end):
 status=[]
 for k in range(start//DAY,end//DAY):
  if not schedule(k)[0]:continue
  lo=k*DAY;hi=lo+DAY
  reasons=[]
  n=lambda sql:c.execute(sql,(lo,hi)).fetchone()[0]
  if lo<start:reasons.append('initial partial')
  if n('select count(*) from evaluations where t>=? and t<?')!=288*4:reasons.append('missing grid')
  if n("select count(*) from evaluations where t>=? and t<? and status in ('warmup','late')"):reasons.append('late or cold')
  if n("select count(*) from issues where t>=? and t<?"):reasons.append('audit flags')
  if n("select count(*) from forecasts where t>=? and t<?")==0:reasons.append('zero forecasts')
  if n("select count(distinct t) from forecasts where t>=? and t<?")!=n("select count(*) from timing where t>=? and t<?"):
   reasons.append('missing seal receipt')
  if n("select count(*) from forecasts a where t>=? and t<? and (select count(*) from scores where id=a.id)<2"):reasons.append('unresolved sides')
  if n("select count(*) from evaluations where t>=? and t<? and t%86400000>=300000 and t+5405000<"+str(schedule(k)[2])+" and status<>'sealed'"):reasons.append('partial forecast coverage')
  if n("select count(*) from core where t>=? and t<? and k='Impulse'")!=576:reasons.append('QI coverage')
  if n("select count(*) from core where t>=? and t<? and k='K0_scan'")!=192:reasons.append('K0 coverage')
  if n("select count(*) from choices a where request>=? and request<? and action='propose' and not exists(select 1 from resolved r where r.ref=a.ref)"):reasons.append('unresolved')
  if n("select count(*) from core x where t>=? and t<? and k='K0_scan' and action='slot' and not exists(select 1 from core y where y.k='K0' and y.t=x.t and y.s=x.s)"):reasons.append('unresolved K0')
  status.append((k,reasons))
 def panel(days):
  if not days:return {}
  ii={x:i for i,x in enumerate(days)}
  out={}
  for book in ARMS:
   rows=[(ii[t//DAY],net,r) for t,net,r in c.execute('select request,net,r from results join choices using(book,ref) where book=? order by closed',(book,)) if t//DAY in ii]
   paths=[x[1:] for x in c.execute('select ts,lo,hi,dd,final from equity where book=? order by ts',(book,)) if x[0]//DAY in ii]
   out[book]=stats(rows,len(days),paths)
  return out
 full=[k for k,r in status if not r][:120];cut=full[-1] if len(full)==120 else end//DAY
 coverage=len(full)/max(1,sum(start//DAY<k<=cut for k,r in status))
 complete=panel(full)
 return dict(last_complete=end//DAY-1,days=status,coverage=coverage,valid_days=full,common=complete,
  all_descriptive=panel([k for k,r in status]),comparison=primary(complete,full,coverage) if full else [],promote=False)
