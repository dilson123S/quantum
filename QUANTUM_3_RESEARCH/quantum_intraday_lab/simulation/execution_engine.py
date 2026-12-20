"""Admisión al primer tick. No se consulta ningún desenlace."""
from common import *
from simulation.cost_engine import costs,measures,quote
from data.session_calendar import permitted
import math
def rounded(x):return math.floor(x+.5)
def admit(r,q,stress=False,fixed=None):
 s=r['instrument'];side=r['side'];model=r['strategy'];t=r['timestamp'];at=r['atr']
 lag,slip,fee=costs(s,stress)
 out={'reason':'','status':'REJECTED','latency_ms':lag}
 def skip(reason):
  out['reason']=reason;return out
 if not permitted(t,S[model]['ttl']):return skip('session')
 times,bids,asks=q;j=int(times.searchsorted(t+lag))
 if j==len(times) or times[j]>t+5000:return skip('no_quote')
 b,a=quote(int(bids[j]),int(asks[j]),stress)
 px=a+slip if side==1 else b-slip
 if fixed:
  sl=fixed['stop_loss'];tp=fixed['take_profit']
  lo=times.searchsorted(fixed['entry_time'])
  b0,a0=quote(bids[lo:j+1],asks[lo:j+1],True)
  y=b0 if side==1 else a0
  if ((side*(y-sl)<=0)|(side*(y-tp)>=0)).any():return skip('crossed_before_fill')
 elif r['arm']=='random':
  sl=rounded(px-side*r['unit_sl']*at)
  tp=rounded(px+side*(r['unit_tp']*at if model=='REVERSION' else S[model]['target']*side*(px-sl)))
 else:
  original_side=-side if r['arm']=='opposite' else side
  original_px=a+slip if original_side==1 else b-slip
  dist=original_side*(original_px-rounded(r['stop_ref']))
  rew=original_side*(rounded(r['target_ref'])-original_px) if model=='REVERSION' else S[model]['target']*dist
  sl=px-side*dist;tp=rounded(px+side*rew)
 x=measures(side,px,sl,tp,b,a,slip,fee)
 w=x['stop_distance'];liq=b if side==1 else a
 out.update(x,entry=px,stop_loss=sl,take_profit=tp,bid=b,ask=a,entry_time=int(times[j]),idx=j,fee=fee,slip=slip,delay_ms=int(times[j])-t)
 if w<=0 or side*(tp-px)<=0:return skip('geometry')
 if not fixed:
  if not S['geometry'][0]<=w/at<=S['geometry'][1]:return skip('geometry')
  if x['relative_cost']>S['relative_cost']:return skip('cost')
  if model=='REVERSION' and x['available_rr']<S[model]['rr']:return skip('rr')
 if min(side*(liq-sl),side*(tp-liq))<I[s]['level']:return skip('contract')
 out.update(status='POSITION_OPEN',expiry=fixed['expiry'] if fixed else int(times[j])+S[model]['ttl']*M)
 return out
