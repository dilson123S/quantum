import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *

import csv,collections as co,statistics as st
import numpy as np
def rows(p):
 with p.open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def dump(k,data):
 with (R/(k+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader()
  for d in data:w.writerow({k:round(v,9) if isinstance(v,float) else v for k,v in d.items()})
def group(q,k):
 z=co.defaultdict(list)
 for x in q:z[k(x)].append(x)
 return z
def day(d):return dt.date(1970,1,1)+dt.timedelta(days=int(d))
def ratio(a,b):return a/b if b else None
def net(x):return sum(y['net'] for y in x)
def agg(v):
 w=sum(r['net']>0 for r in v);l=sum(r['net']<0 for r in v);pos=sum(max(r['net'],0) for r in v)
 loss=-sum(min(r['net'],0) for r in v)
 risk=sum(r['risk'] for r in v)
 return dict(n=len(v),wins=w,losses=l,net=net(v),cost=sum(r['cost'] for r in v),risk=risk,net_per_risk=ratio(net(v),risk),pf=ratio(pos,loss),expectancy=ratio(net(v),len(v)),avg_R=ratio(sum(r['net']/r['risk'] for r in v),len(v)))
meta={(x['model'],x['uid']):x for x in rows(C/'proposals.csv')}
models=names; policies=['A','Flexible','B','C','D']
summary=[];monthly=[];symbols=[];comparisons=[];paired=[];timing=[];clockaudit=[]; distributions=[];displaced=[]
by=lambda r:(r['model'],r['policy'])
week=lambda d:day(d).isocalendar()[:2]
def explain(k1,k2,title,pop,policy,dates,pairrisk):
 ident=lambda l:{i['uid']:i for i in l}
 b=ident(k2);a=ident(k1)
 common=b.keys()&a.keys()
 new=[b[k] for k in b if k not in a];lost=[a[k] for k in a if k not in b]
 resizing=sum(b[k]['net']-a[k]['net'] for k in common)
 change=net(k2)-net(k1)
 assert abs(net(new)-net(lost)+resizing-change)<1e-5
 h=dict(sample=pop,policy=policy,pair=title)
 comparisons.append(dict(**h,common=len(common),added=len(new),added_win=sum(i['net']>0 for i in new),added_loss=sum(i['net']<0 for i in new),added_net=net(new),displaced=len(lost),missed_win=sum(i['net']>0 for i in lost),avoided_loss=sum(i['net']<0 for i in lost),displaced_net=net(lost),lot_effect=resizing,increment=change))
 if pop in ['all','weights1_reset']:
  for case,subset in [('added',new),('displaced',lost)]:
   for i in subset:
    displaced.append(dict(**h,change=case,uid=i['uid'],strategy=i['strategy'],expert=i['expert'],symbol=i['symbol'],net=i['net'],risk=i['risk']))
 if title!='HybridP3-HybridV1' or not k1 or not k2:return
 ids=sorted(set(map(week,dates)))
 mat=np.zeros((len(ids),4))
 for j,s in enumerate((k1,k2)):
  for x in s:
   ix=ids.index(week(x['day_i']))
   mat[ix,j]+=x['net'];mat[ix,j+2]+=x['risk']
 a0,a1,r0,r1=mat.sum(axis=0)
 weights=np.random.default_rng(4711).integers(0,len(ids),(10000,len(ids)))
 n,m,x,y=mat[weights].sum(axis=1).T
 ii=(x>0)&(y>0)
 lo,hi=np.quantile(m-n,[.025,.975]);le,he=np.quantile((m[ii]/y[ii]-n[ii]/x[ii])*min(r0,r1),[.025,.975])
 diff=mat[:,1]-mat[:,0]
 paired.append(dict(**h,weeks=len(ids),positive=int((diff>1e-7).sum()),negative=int((diff< -1e-7).sum()),delta=change,lo=lo,hi=hi,without_best=change-max(diff),risk_target=min(r0,r1),equal_delta=(a1/r1-a0/r0)*min(r0,r1),equal_lo=le,equal_hi=he))
def analyze(pop,t,dd):
 sub={}
 for p in policies:
  for k in models:
   a=t[k,p];d=dd[k,p]
   z=sorted([i for i in a if i['lots']>0 and i['outcome']>0],key=lambda v:(v['closed_ms'],v['uid']))
   sub[k,p]=z
   byday=group(z,lambda i:i['day_i']);dates=[r['day_i'] for r in d]
   for r in d:assert abs(float(r['cash'])-float(r['opening'])-net(byday[r['day_i']]))<1e-5
   lengths=[len(byday[x]) for x in dates];mx=lambda field:max(float(u[field]) for u in d)
   h=dict(sample=pop,model=k,policy=p);ddm=mx('dd_usd')
   row=dict(**h,**agg(z),sessions=len(d),freq=len(z)/len(d),median=st.median(lengths),inactive=lengths.count(0),max_day=max(lengths),dd=ddm,dd_pct=100*mx('dd_pct'),net_dd=ratio(net(z),ddm),peak_risk=mx('nominal'),peak_index=mx('us'),margin=mx('margin'),positions=mx('positions'),concurrent_loss=mx('negative_count'),day_loss_pct=100*mx('worst_day'),unknown=sum(int(r['unresolved']) for r in d),reserved=sum(float(r['unpriced_reserve']) for r in d),proposals=len(a),clock=sum(i['reason']=='pending_clock' for i in a),no_price=sum(i['outcome']==0 for i in a),normalised_1000=ratio(net(z)*1000,sum(i['risk'] for i in z)))
   summary.append(row)
   if pop in ('all','weights1_reset','all_cap'):
    for m in sorted(set(day(x).month for x in dates)):
     ds=[x for x in dates if day(x).month==m];u=[i for x in ds for i in byday[x]]
     monthly.append(dict(**h,month=m,**agg(u),sessions=len(ds),freq=len(u)/len(ds)))
    for label,field in [('symbol','symbol'),('expert','expert'),('strategy','strategy')]:
     for s,g in group(z,lambda i:i[field]).items():symbols.append(dict(**h,kind=label,name=s,**agg(g)))
    for dayid in dates:
     allx=byday[dayid];distributions.append(dict(**h,date=day(dayid),n=len(allx),net=net(allx)))
  for m0,m1 in [('HybridV1','HybridP3'),('V1','P3'),('Core','HybridP3'),('Core','HybridV1'),('V1','HybridV1'),('P3','HybridP3')]:
   explain(sub[m0,p],sub[m1,p],m1+'-'+m0,pop,p,dates,None)
 for k in models:
  for p in policies[1:]:explain(sub[k,'A'],sub[k,p],k+' vs A',pop,p,dates,None)

legacy={};prior={};rank={}
for test,label in [('legacy','legacy'),('timeline','all'),('current','weights1_reset'),('cap','all_cap'),('five','deadline5s'),('mix','stress'),('current_cap','weights1_cap'),('current_mix','weights1_stress')]:
 a=co.defaultdict(list)
 d=group(rows(C/(test+'_days.csv')),by)
 for r in rows(C/(test+'_audit.csv')):
  m=meta[r['model'],r['uid']]
  r.update({k:m[k] for k in ['id','strategy','expert','symbol','request','side','score','expiry','fold','sl','tp']})
  for col in ['risk','cost','lots','net']:r[col]=float(r[col])
  for col in ['outcome','fill_ms','closed_ms','request']:r[col]=int(r[col])
  if test!='legacy':assert r['reason']!='pending_clock'
  if test=='legacy':
   legacy[(*by(r),r['uid'])]=r['reason'];rank[(*by(r),r['uid'])]=len(legacy)
  if test=='timeline':
   key=(*by(r),r['uid'])
   h=dict(model=r['model'],policy=r['policy'],uid=r['uid'],id=r['id'],instrument=r['symbol'],side=r['side'],expert=r['expert'],decision_grid_ms=r['request'],decision_seal_ms=None,request_sim_ms=r['request'],price_from_ms=r['request']+1000,available_ms=r['fill_ms'] or None,requested_to_server_ms=None,execution_sim_ms=r['fill_ms'] if r['lots'] else None,delay_ms=r['fill_ms']-r['request'] if r['fill_ms'] else None,old=legacy[key],now=r['reason'],net=r['net'] if math.isfinite(r['net']) else None)
   timing.append(h)
   if r['model']=='HybridV1' and r['policy']=='Flexible' and legacy[key]=='pending_clock':clockaudit.append(h.copy())
  a[by(r)].append(r)
 if test=='timeline':
  new=[]
  for i in sorted((r for g in a.values() for r in g),key=lambda i:rank[(*by(i),i['uid'])]):
   if not(i['policy']=='Flexible' and i['model']=='HybridV1'):continue
   old=legacy[(*by(i),i['uid'])]
   if old=='pending_clock':
    new.append((i['uid'],z['uid'],z['request'],z['fill_ms'],z['fill_ms']-i['fill_ms'],z['request']==i['request'],legacy[(*by(z),z['uid'])]=='accepted'))
   elif i['fill_ms']:z=i
  assert len(new)==187
  lookup={k:w for k,*w in new}
  for rec in clockaudit:
   rec['preceding_id'],rec['preceding_ms'],rec['preceding_tick'],rec['backstep_ms'],rec['same_request'],rec['preceding_accepted']=lookup[rec['uid']]
   assert rec['backstep_ms']>0
  assert len(clockaudit)==187
  view=[]
  for g in a.values():
   for r in g:
    b=r.copy()
    if not math.isfinite(b['net']):b['net']=None
    if b['outcome']<=0:
     for s in ('close_ticks','closed_ms','cost','alt_cost'):b[s]=None
    if not b['fill_ms']:
     for s in ('fill_ticks','sl','tp','mfe_r','mae_r'):b[s]=None
    view.append(b)
  dump('ledger',view);del view
 analyze(label,a,d)
 if test=='timeline':
  for name,fold in [('weights0',0),('weights1_carry',1)]:
   aa={k:[v for v in g if int(v['fold'])==fold] for k,g in a.items()}
   dd={k:[v for v in g if int(day(v['day_i']).month>=7)==fold] for k,g in d.items()}
   analyze(name,aa,dd)
 if test in ('cap','current_cap'):
  for g in a.values():assert sum(r['risk'] for r in g)<=5000.00001
 print(label,len(summary))
for name,items in [('portfolios',summary),('contributions',symbols),('periods',monthly),('displacement',comparisons),('changes',displaced),('weekly',paired),('timeline',timing),('clock187',clockaudit),('daily',distributions)]:dump(name,items)

