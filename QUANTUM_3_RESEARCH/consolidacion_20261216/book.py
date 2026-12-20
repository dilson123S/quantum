from run import *
import math
IDS=['K0_GOLD','K0_NASDAQ','QI_NASDAQ','QI_SP500']
DAYS=[str(date(i)) for i in trading('A')+trading('B')]
def cached(f):return pd.read_csv(W/'cache'/(f+'.csv'),float_precision='round_trip')
def ms(x):return pd.Timestamp(x).value//1000000
def px(x):return int(round(100*x))
def qi(s):return IDS[2 if s=='US Tech 100' else 3]
def keys(i,s,k,t,r):
 return dict(id=k,strategy=i,symbol=s,day=str(date(t//DAY)),origin=int(t),request=int(r) if pd.notna(r) else None)
def recheck(x,d):
 t,b,a=tape(x['symbol'],x['entry_ms']//DAY);j=t.searchsorted(x['request']+1000)
 end=t.searchsorted(x['expiry'])
 assert j<=end<len(t) and t[j]==x['entry_ms'] and a[j]==x['ask'] and b[j]==x['bid']
 p=x['entry'];side=x['side'];stop=x['sl'];tp=x['tp']
 assert p==(a[j] if side==1 else b[j]) and side*(p-stop)>0
 y=b if side>0 else a
 sl=(y[j:end+1]-stop)*side<=0;take=(y[j:end+1]-tp)*side>=0
 hit=np.flatnonzero(sl|take)
 i=j+int(hit[0]) if len(hit) else end
 typ='TP' if side*(tp-y[i])<=0 else 'SL' if side*(stop-y[i])>=0 else 'TIME'
 assert (typ,t[i],a[i],b[i])==(x['reason'],x['exit_ms'],x['exit_ask'],x['exit_bid']),x
 assert (tp if typ=='TP' else y[i])==x['exit']
 gross=side*int(a[i]+b[i]-a[j]-b[j])/2
 sp=int(a[i]-b[i]+a[j]-b[j])/2; cap=side*int(y[i]-x['exit'])
 net=side*(x['exit']-p)-x['fee']
 assert cap>=0 and gross-sp-cap-x['fee']==net and abs(net/abs(p-stop)-x['net_r'])<1e-9
 x.update(gross_ticks=gross,spread_ticks=sp,cap_ticks=cap,net_ticks=net)
 d[x['id']]=(t[j:i+1].copy(),(side*(y[j:i+1]-p)-x['fee']).astype(float))
 d[x['id']][1][-1]=net
def population():
 a=[];no=[];path={}
 for v in ledger().itertuples():
  t=ms(v.origen);s=v.symbol
  r=keys(IDS[int(s!='XAUUSD')],s,s+'|K0|'+str(t),t,ms(v.propuesta) if v.toma else None)
  if not v.toma:no.append(dict(**r,stage='original',reason='K0_'+v.estado));continue
  a.append(dict(**r,arm=v.rama,thesis=int(v.tesis),side=int(v.lado),entry_ms=ms(v.entrada),exit_ms=ms(v.salida),expiry=t+240*M,
   entry=px(v.px),exit=px(v.sale),bid=px(v.bid_0),ask=px(v.ask_0),exit_bid=px(v.bid_1),exit_ask=px(v.ask_1),
   sl=px(v.sl),tp=px(v.tp),fee=I[s]['fee_ticks'],reason=v.fin,net_r=v.neto_R))
 for v in cached('trades').itertuples():
  assert v.complete
  r=keys(qi(v.instrument),v.instrument,v.opportunity_id,v.setup,v.timestamp)
  a.append(dict(**r,arm='IMPULSE',thesis=int(v.side),side=int(v.side),entry_ms=int(v.entry_time),exit_ms=int(v.exit_time),expiry=int(v.expiry),
   entry=int(v.entry),exit=int(v.exit_price),bid=int(v.bid),ask=int(v.ask),exit_bid=int(v.exit_bid),exit_ask=int(v.exit_ask),
   sl=int(v.stop_loss),tp=int(v.take_profit),fee=int(v.fee),reason={'STOP_LOSS':'SL','TIME_EXIT':'TIME','TAKE_PROFIT':'TP'}[v.exit_reason],net_r=v.net_r))
 opp=cached('opportunities')
 for v in [*opp[opp.state=='CANCELLED'].itertuples(),*cached('rejected').itertuples()]:
  r=keys(qi(v.instrument),v.instrument,v.opportunity_id,v.setup,None if getattr(v,'state','')=='CANCELLED' else v.timestamp)
  no.append(dict(**r,reason=v.reason,stage='cancelled' if not r['request'] else 'original',resolved=int(v.timestamp)))
 a.sort(key=lambda v:(v['request'],v['strategy'],v['id']))
 assert len(set(x['id'] for x in a+no))==len(a)+len(no)==len(ledger())+len(opp)
 assert len(a)==134 and all(x['day'] in DAYS for x in a)
 for x in a:recheck(x,path)
 return a,no,path
def ticks(x):return abs(x['entry']-x['sl'])+x['fee']
def size(x,base,positions,free):
 s=x['symbol'];i=I[s]
 if any(r['symbol']==s for r in positions):return 0,'same_symbol'
 if len(positions)>=2:return 0,'max_positions'
 risk=sum(r['risk'] for r in positions);us=sum(r['risk'] for r in positions if r['symbol']!='XAUUSD')
 caps={'.25%':base*.0025,'aggregate':base*.005-risk}
 if s!='XAUUSD':caps['indices']=base*.0025-us
 one=monetary(s,ticks(x),1);m=margin(s,x['entry'],1)
 low=min(caps,key=caps.get);budget=caps[low]
 if budget+1e-9<i['min']*one:return 0,'min_lot_'+low
 if free+1e-9<i['min']*m:return 0,'margin'
 v=min(i['max'],budget/one,free/m)
 n=math.floor((v+1e-10)/i['step'])
 return round(n*i['step'],8),''
def simulate(a,path):
 cash=10000.;active=[];tx=[];lost=[]
 for x in a:
  t=x['request'];fill=x['entry_ms'];s=x['symbol']
  due=[r for r in active if r['exit_ms']<=t]
  cash+=sum(r['net'] for r in due)
  active=[r for r in active if r['exit_ms']>t]
  # una inversión del orden de fills exige reservar sin anticipar su precio
  pending=[r for r in active if r['entry_ms']>fill]
  if pending:
   assert all(r['request']==t and r['symbol']!='XAUUSD' for r in pending) and s!='XAUUSD'
   lost.append(dict(**x,stage='portfolio',restriction='indices_pending',other=';'.join(r['id'] for r in pending)))
   continue
  assert all(fill<r['exit_ms'] for r in active)
  def mark(v):
   times,y=path[v['id']];j=times.searchsorted(fill,side='right')-1
   assert j>=0
   return v['value_tick']*float(y[j])
  eq=cash+sum(mark(v) for v in active);base=min(eq,cash)
  m=sum(v['margin'] for v in active)
  q,why=size(x,base,active,eq-m)
  y=dict(**x,cash_before=cash,equity_before=eq,budget=base*.0025,other=';'.join(r['id'] for r in active),min_risk=monetary(s,ticks(x),I[s]['min']))
  if why:
   y.update(stage='portfolio',restriction=why);lost.append(y);continue
  unit=monetary(s,1,q)
  y.update(lots=q,value_tick=unit,risk=ticks(x)*unit,margin=margin(s,x['entry'],q))
  for name in ('gross','spread','cap','net','fee'):
   y[name if name!='fee' else 'fee_usd']=x[name+'_ticks' if name!='fee' else name]*unit
  active.append(y)
  tot=sum(v['risk'] for v in active);u=sum(v['risk'] for v in active if v['symbol']!='XAUUSD')
  y.update(active=len(active),total_risk=tot,us_risk=u,risk_pct=100*tot/base,us_pct=100*u/base,margin_total=m+y['margin'])
  assert y['risk_pct']<=.5000001 and y['us_pct']<=.2500001
  tx.append(y)
 return pd.DataFrame(tx),pd.DataFrame(lost)
def risk_series(tx,paths):
 balance=10000.;peak=high=balance;dd=mtm=0;records=[]
 for date0 in DAYS:
  h=tx[tx.day==date0]
  delta=[];worst=0;under=0;n=0;simult=0;red=0;when=None
  for v in h.itertuples():
   t,y=paths[v.id];n+=len(t)
   delta.append(pd.Series(np.diff(y,prepend=0)*v.value_tick,index=t))
  if delta:
   z=pd.concat(delta).groupby(level=0,sort=True).sum().cumsum()
   c=h.groupby('exit_ms').net.sum().cumsum();cash=c.to_numpy()+balance
   eq=z.to_numpy()+balance
   assert abs(eq[-1]-cash[-1])<1e-6
   draw=np.maximum.accumulate(np.r_[high,eq])[1:]-eq
   worst=float(draw.max());when=iso(z.index[draw.argmax()])
   under=float((z-c.reindex(z.index,method='ffill').fillna(0)).min())
   dd=max(dd,float((np.maximum.accumulate(np.r_[peak,cash])[1:]-cash).max()))
   high=max(high,max(eq));peak=max(peak,max(cash));mtm=max(mtm,worst);balance=cash[-1]
   for j,v in enumerate(h.itertuples()):
    for w in list(h.itertuples())[j+1:]:
     dur=max(0,min(v.exit_ms,w.exit_ms)-max(v.entry_ms,w.entry_ms))
     simult+=dur;red+=int(dur>0 and v.net<0 and w.net<0)
  records.append(dict(day=date0,closes=len(h),balance=balance,net=h.net.sum(),peak_cash=peak,peak_equity=high,dd_closed=dd,dd_equity=mtm,day_equity_dd=worst,worst_mark_utc=when,min_float=under,max_active=h.active.max() if len(h) else 0,simultaneous_ms=simult,overlap_losses=red,ticks=n))
 return pd.DataFrame(records)
