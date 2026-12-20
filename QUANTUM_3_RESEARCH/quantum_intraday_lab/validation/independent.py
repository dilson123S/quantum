"""Segunda lectura directa del archivo. Sin importar el simulador ni el lector principal."""
from common import *
import csv,io,numpy as np,pandas as pd
def check():
 x=pd.read_csv(OUT/'trades.csv')
 z=x[(x.scenario=='base')&(x.arm=='base')].copy()
 n=bad=0;peak=0.
 for (sym,d),v in z.groupby(['instrument','day']):
  require(sym in I and day('2026-01-01')<=d<END,'período')
  f=Q5/'market'/sym/(str(d)+'.npz')
  with np.load(f,allow_pickle=False) as q:
   t=d*DAY+np.add.accumulate(q['t'],dtype='int64')
   b=np.add.accumulate(q['b'],dtype='int64');a=b+q['s']
  for r in v.itertuples():
   j=t.searchsorted(r.timestamp+1000)
   sign=r.side;px=(a if sign>0 else b)[j]
   require(t[j]==r.entry_time and px==r.entry and t[j]<=r.timestamp+5000,'entrada')
   y=b if sign>0 else a
   end=r.entry_time+{'REVERSION':60,'EXPANSION':120,'IMPULSE':90}[r.strategy]*60000
   reason='DATA_FAILURE'
   for k in range(j,len(t)):
    if k>j and t[k]-t[k-1]>60000:break
    price=int(y[k])
    if (price-r.stop_loss)*sign<=0:reason='STOP_LOSS'
    elif (price-r.take_profit)*sign>=0:reason='TAKE_PROFIT';price=r.take_profit
    elif t[k]>=end:reason='TIME_EXIT'
    else:continue
    break
   require(r.exit_reason==reason,'orden')
   if reason=='DATA_FAILURE':bad+=1;continue
   rr=((price-px)*sign-(9 if sym=='XAUUSD' else 2))/abs(px-r.stop_loss)
   require(price==r.exit_price and t[k]==r.exit_time and abs(rr-r.net_r)<1e-10,'pago')
   peak=max(peak,abs(rr-r.net_r));n+=1
 for mode,g in x[x.complete].groupby('scenario'):
  require(((g.gross_r-g.fee_r-g.limit_r-g.spread_r-g.slippage_r-g.net_r).abs()<1e-8).all(),'identidad')
 out=dict(verified=n,unresolvable=bad,max_net_r_error=peak,all_trade_identities=int(x.complete.sum()),at=utc())
 write(OUT/'independent.json',out)
 print(out)
