"""Traslado entre instrumentos. No redefine señales ni cierres. Muestreo A+B usado."""
from run import *
from data.bar_builder import bars
from data.contract_adapter import verified
from common import Q5,INV
from functools import lru_cache
from io import BytesIO
import math
SELECT=['EURUSD','GBPUSD','XAGUSD']
def contract(s):
 b=read(verified(Q5/'Q5_INSTRUMENT_INVENTORY.json'))[s]
 z=read(Q5.parent/'quantum_q7/cost_observations.json')
 assert z['server']=='Deriv-Demo'
 q=z['symbols'][s]; f=Q5/'parity_extra.json'; ref=read(f)[s]
 for k in ('volume_step','volume_min','trade_contract_size','trade_tick_size','trade_stops_level','currency_profit'):
  assert b[k]==q['spec'][k],(s,k)
 assert b['point']==b['trade_tick_size'] and b['currency_profit']==b['account_currency']=='USD'
 u=b['trade_tick_size'];c=b['trade_contract_size']; lev=800 if s=='XAGUSD' else 1000
 assert abs(ref['oracle_margin_readonly']-ref['reference_price']*ref['volume']*c/lev)<=.0051
 assert abs(ref['oracle_profit_readonly']-ref['volume']*u*c*10)<1e-7
 return dict(tick=u,contract=c,min=b['volume_min'],step=b['volume_step'],max=b['volume_max'],level=b['trade_stops_level'],leverage=lev,fee_ticks=2,fee_verified=False,deals=q['deals'])
@lru_cache(None)
def listing(s):
 f=verified(Q5/'market'/s/'used_coverage.csv')
 return pd.read_csv(f).set_index('day')
@lru_cache(3)
def prices(s,d):
 assert s in SELECT and day('2025-10-01')<=d<day('2026-09-01')
 row=listing(s).loc[d]
 raw=(Q5/'market'/s/(str(d)+'.npz')).read_bytes()
 assert hashlib.sha256(raw).hexdigest()==row.sha256
 with np.load(BytesIO(raw),allow_pickle=False) as z:
  assert abs(float(z['p'].item())/I[s]['tick']-1)<1e-7
  t=z['t'].cumsum(dtype='i8');b=z['b'].cumsum(dtype='i8');a=b+z['s'].astype('i8')
 assert len(t)==len(b)==len(a)==row.ticks
 if len(t):assert (np.diff(t)>=0).all() and 0<=t[0]<=t[-1]<DAY and (a>=b).all() and (b>0).all()
 return t+d*DAY,b,a
def one(s):
 table={m:[] for m in (5,15,60)};count=0
 for d in range(day('2025-10-01'),day('2026-09-01')):
  q=prices(s,d);count+=len(q[0])
  for m in table:
   v=bars(s,q,m)
   if len(v):table[m].append(v)
 panel_s=panel({m:pd.concat(v,ignore_index=True) for m,v in table.items()})
 events=list(stream(panel_s.itertuples(index=False),'IMPULSE','base'))
 sig=[v for v in events if v['state']=='ENTRY_REQUESTED']
 for v in sig:
  v['census']=admit(v,prices(s,v['day']))['reason'] or 'eligible';v['paired']=None
 tx,rej,_,_=run_rows(sig,get=prices)
 for t in tx:
  if t['complete']:
   t['net_min_usd']=t['net_ticks']*I[s]['tick']*I[s]['contract']*I[s]['min']
   t['risk_min_usd']=t['denominator']*I[s]['tick']*I[s]['contract']*I[s]['min']
   assert t['entry_time']<=t['expiry'] and t['net_r']==t['net_ticks']/t['denominator']
 assert len(sig)==sum(x['scenario']=='base' for x in tx+rej)
 print(s,count,len(events),len(sig),len(tx),flush=True)
 return events,tx,rej
def summarize(events,tx,rej):
 result=[]
 for s in SELECT:
  for mode in ('base','fixed','full'):
   t=tx[(tx.instrument==s)&(tx.scenario==mode)]
   r=rej[(rej.instrument==s)&(rej.scenario==mode)]
   a=events[events.instrument==s]
   for col,keys in {'all':['AB'],'period':['A','B'],'side':[1,-1],'session':['Asia','Europa','EEUU'],'quarter':[1,2,3]}.items():
    for key in keys:
     def filt(x):
      if col=='all':return x
      if col=='quarter':return x[pd.to_datetime(x.timestamp,unit='ms').dt.quarter==key]
      return x[x[col]==key]
     v=filt(t);w=filt(r);u=filt(a);g=v[v.complete].sort_values('exit_time')
     z=g.net_r;c=np.r_[0,z.cumsum()];n=len(g)
     days=sum((col!='period' or period(d)==key) and (col!='quarter' or (date(d).month-1)//3+1==key) for d in trading('A')+trading('B'))
     row=dict(symbol=s,scenario=mode,group=col,bucket=key,calendar='2026 Jan-Aug, recycled',requests=len(u[u.state=='ENTRY_REQUESTED']),rejected=len(w),incomplete=len(v)-n,trades=n,days=days,frequency=n/days,wins=int((z>0).sum()),losses=int((z<0).sum()))
     if n:
      row.update(net_r=z.sum(),expectancy_r=z.mean(),dd_r=max(np.maximum.accumulate(c)-c),gross_r=g.gross_r.sum(),cost_r=(g.gross_r-z).sum(),spread_r=g.spread_r.sum(),fee_r=g.fee_r.sum(),net_min_usd=g.net_min_usd.sum(),best_win_share=z.max()/z[z>0].sum() if (z>0).any() else None,without_best=z.sum()-max(z.max(),0))
     result.append(row)
 return result
def run():
 assert sha(OLD/'manifest.json')==CFG['parent']
 specs={s:contract(s) for s in SELECT}
 manifest=dict(utc=now(),prereg=lock(),parity=sha(O/'parity.json'),instruments=specs,settings=S,history='2025-10 warmup, 2026-01/08 shared dates. No temporal independence.',cost='2 ticks provision per round trip, analogue of portabilidad_tanda1/cinta.cargo non-gold applied to EUR and silver in tanda2. GBP same provision FX. No verified historical fee. Actual bid ask. Stress V0.',modules={f.name:sha(f) for f in [OLD/'strategies/q_impulse.py',OLD/'strategies/base_strategy.py',OLD/'simulation/execution_engine.py',OLD/'simulation/position_engine.py',W/'transfer.py']},sources={s:sha(verified(Q5/'market'/s/'used_coverage.csv')) for s in SELECT})
 dump(O/'transfer_manifest.json',manifest)
 a=[];b=[];c=[]
 for s in SELECT:
  assert s not in I
  I[s]=specs[s]
  try:
   events,tx,rej=one(s);a.extend(events);b.extend(tx);c.extend(rej)
  finally:del I[s]
 csv(a,'transfer_origins');csv(b,'transfer_trades');csv(c,'transfer_rejections')
 csv(summarize(*map(pd.DataFrame,[a,b,c])),'transfer_results')
