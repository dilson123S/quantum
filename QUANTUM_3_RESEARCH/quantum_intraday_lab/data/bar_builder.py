from common import *
from data.tick_reader import tape,book
from data.contract_adapter import contracts
from data.data_validator import inspect
import numpy as np,pandas as pd
def bars(sym,q,tf):
 """Precio medio en unidades tick (incluye medio tick). Intervalos UTC [t,t+tf)."""
 t,b,a=q;w=tf*M
 if not len(t):return pd.DataFrame()
 mid=(b+a)/2;sp=a-b
 g=t//w
 start=np.r_[0,1+np.flatnonzero(g[1:]!=g[:-1])]
 stop=np.r_[start[1:],len(t)]
 ot=g[start]*w
 gaps=np.diff(t,prepend=t[0]);gaps[start]=0
 inside=np.maximum.reduceat(gaps,start)
 complete=np.maximum.reduce([t[start]-ot,ot+w-t[stop-1],inside])<=M
 return pd.DataFrame(dict(instrument=sym,timeframe=tf,open_time=ot,close_time=ot+w,open=mid[start],high=np.maximum.reduceat(mid,start),
  low=np.minimum.reduceat(mid,start),close=mid[stop-1],tick_count=stop-start,median_spread=pd.Series(sp).groupby(g,sort=False).median().values,
  maximum_spread=np.maximum.reduceat(sp,start),complete=complete))
def barfile(sym,tf):return CACHE/(sym+'_'+str(tf)+'.csv.gz')
def prepare():
 pd.DataFrame(contracts()).to_csv(OUT/'contracts.csv',index=False)
 qa=[]
 for sym in I:
  collection={tf:[] for tf in S['tf']}
  for d in range(START,END):
   if (d-START)%60==0:room();print('UTC',utc(),sym,date(d),flush=True)
   q=tape(sym,d);x=inspect(sym,d,q);x['sha256']=book(sym)[d]['sha256']
   for tf in S['tf']:
    z=bars(sym,q,tf)
    if len(z):collection[tf].append(z)
    x['observed_'+str(tf)]=len(z);x['complete_'+str(tf)]=int(z.complete.sum()) if len(z) else 0
   qa.append(x)
  for tf,z in collection.items():
   pd.concat(z,ignore_index=True).to_csv(barfile(sym,tf),index=False,compression=dict(method='gzip',compresslevel=1,mtime=0))
  del collection
  pd.DataFrame(qa).to_csv(OUT/'data_quality.csv',index=False)
 print('verificados',len(qa),sum(x['ticks'] for x in qa))
