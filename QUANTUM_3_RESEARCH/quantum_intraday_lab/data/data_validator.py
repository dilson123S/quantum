from common import *
from data.session_calendar import schedule,HOL,period
import numpy as np
def inspect(s,d,q):
 t,b,a=q;valid,_,cut,halt=schedule(d)
 day_ms=d*DAY;gap=np.diff(t)
 active=t[(t<cut)&(t>=day_ms)]
 pause=t[(t>=halt-M)&(t<halt+61*M)]
 return dict(instrument=s,day=str(date(d)),period=period(d),weekday=date(d).weekday(),holiday=str(date(d)) in HOL,eligible_day=valid,
   ticks=len(t),invalid=int(((b<=0)|(b>a)).sum()),duplicates=int(((gap==0)&(b[1:]==b[:-1])&(a[1:]==a[:-1])).sum()),same_ms=int((gap==0).sum()),
   first=iso(t[0]) if len(t) else None,last=iso(t[-1]) if len(t) else None,max_gap_s=gap.max(initial=0)/1000,
   gaps_over_60s=int((gap>60000).sum()),gaps_active=int((np.diff(active)>60000).sum()),ticks_eligible=len(active) if valid else 0,
   halt_ny=iso(halt),ticks_in_nominal_pause=len(pause),median_spread=np.median(a-b) if len(b) else None,hash_ok=True)
