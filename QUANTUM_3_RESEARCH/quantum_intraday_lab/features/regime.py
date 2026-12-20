from common import *
import pandas as pd,numpy as np
from features.volatility import tr,wilder
from features.momentum import momentum,body
from features.efficiency import efficiency
from features.price_location import deviation,clv
from features.compression import compression
from data.bar_builder import barfile
def values(b):
 z=b.loc[b.complete].sort_values('close_time').reset_index(drop=True).copy()
 z['atr']=wilder(tr(z));z['er']=efficiency(z.close)
 for m in (20,50):z['ema'+str(m)]=z.close.ewm(span=m,adjust=False,min_periods=m).mean()
 z['slope']=z.ema20.diff(5)/z.atr.where(z.atr>0)
 if int(z.timeframe.iloc[0])!=5:return z
 z['mean'],z['sd'],z['z']=deviation(z.close)
 for n in [3,6,12]:z['mom'+str(n)]=momentum(z.close,n,z.atr)
 z['clv']=clv(z);z['body']=body(z);z['compression']=compression(z.atr)
 for n in [3,12]:
  ok=z.close_time.diff(n-1)==(n-1)*5*M
  z['hi'+str(n)]=z.high.rolling(n).max().where(ok)
  z['lo'+str(n)]=z.low.rolling(n).min().where(ok)
 return z.rename(columns={'mean':'mu'})
def panel(frames):
 x=values(frames[5])
 for tf in [15,60]:
  v=values(frames[tf]).set_index('close_time')
  key=x.close_time//(tf*M)*(tf*M)
  for name in ['slope','er','ema50','close']:
   x[name+str(tf)]=key.map(v[name])
 return x
def load_frames(sym):
 return {tf:pd.read_csv(barfile(sym,tf)) for tf in [5,15,60]}
