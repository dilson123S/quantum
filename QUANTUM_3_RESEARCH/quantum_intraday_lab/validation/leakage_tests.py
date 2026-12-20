"""Reconstruye las señales con prefijos. Ninguna etiqueta de salida interviene."""
from common import *
import math
from bisect import bisect_right
from collections import deque
from statistics import median
import numpy as np
def online(frame):
 # Orden estrictamente creciente, sin rolling vectorizado ni bfill.
 clo=deque(maxlen=20);hl=deque(maxlen=12);atrs=deque(maxlen=100);ema=deque(maxlen=6)
 a=m=w=None;cut={}
 for r in frame.itertuples(index=False):
  if not r.complete:continue
  last=clo[-1] if clo else r.open
  tr=max(last,r.high)-min(last,r.low)
  clo.append(r.close);hl.append((r.low,r.high));n=len(cut)+1
  a=tr if a is None else ((min(n,14)-1)*a+tr)/min(n,14)
  m=r.close if m is None else m+2/21*(r.close-m)
  w=r.close if w is None else w+2/51*(r.close-w)
  ema.append(m)
  d=dict(close=r.close)
  if n>=14 and a>0:
   d.update(atr=a,er=abs(clo[-1]-clo[-13])/(sum(abs(clo[-j]-clo[-j-1]) for j in range(1,13)) or 1))
   if n>=25:d['slope']=(m-ema[0])/a
   if n>=50:d['ema50']=w
   if r.timeframe==5:
    d.update(body=abs(r.close-r.open)/a,clv=(r.close-r.low)/(r.high-r.low) if r.high!=r.low else .5)
    for j in (3,6,12):d['mom'+str(j)]=(r.close-clo[-1-j])/a
    if n>=20:
     mu=sum(clo)/20;sd=(sum((x-mu)**2 for x in clo)/20)**.5
     d.update(mu=mu,sd=sd,ema20=m)
     if sd:d['z']=(r.close-mu)/sd
    if len(atrs)==100:d['compression']=a/median(atrs)
    for j in (3,12):
     if r.close_time-(j-1)*5*M in cut and all(r.close_time-i*5*M in cut for i in range(1,j)):
      d['lo'+str(j)]=min(x[0] for x in list(hl)[-j:]);d['hi'+str(j)]=max(x[1] for x in list(hl)[-j:])
    atrs.append(a)
  cut[r.close_time]=d
 return cut
def validate(s,frames,rows,sample):
 from strategies.base_strategy import stream,ready
 ts=[r.close_time for r in rows]
 feeds={k:online(v) for k,v in frames.items()}
 by_id={x['opportunity_id']:x for x in sample};checked=paired=0
 for r in rows:
  if not ready(r):continue
  for tf,q in feeds.items():
   key=r.close_time//(tf*M)*(tf*M)
   for f,y in q[key].items():
    if tf!=5 and f not in ('slope','er','close','ema50'):continue
    val=getattr(r,f if tf==5 else f+str(tf))
    require(math.isclose(val,y,rel_tol=2e-6,abs_tol=2e-6),(s,key,f,val,y))
 for a in sample:
  if a['state']!='ENTRY_REQUESTED':continue
  t=a['timestamp'];end=bisect_right(ts,t)
  require(ts[end-1]==t,'cierre')
  if a['arm'] in ('opposite','random'):
   b=by_id[a['paired']]
   if a['arm']=='opposite':require(a['side']==-b['side'] and t==b['timestamp'],'lado')
   else:
    require(a['day']!=b['day'] and a['session']==b['session'] and a['period']==b['period'] and math.floor(math.log2(a['atr']/a['close']))==math.floor(math.log2(b['atr']/b['close'])),'pareja')
   paired+=1
   continue
  # La señal no puede ver la barra siguiente. Desde el estado IDLE de ese origen.
  sub=rows[bisect_right(ts,a['setup']-1):end]
  test=next(stream(sub,a['strategy'],a['arm']))
  require(test==a,('truncamiento',a['opportunity_id']))
  checked+=1
 return dict(instrument=s,bars=len(rows),truncated=checked,paired_checks=paired,failures=0)
