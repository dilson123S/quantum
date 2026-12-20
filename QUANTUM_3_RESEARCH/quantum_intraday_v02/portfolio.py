"""Compatibilidad. Reutiliza operaciones individuales con sus exclusiones propias."""
from base import *
from simulation.portfolio_engine import admit_portfolio
from data.contract_adapter import monetary
sets=['V0','V0+V1','V0+V2','V0+V3','V0+V1+V2+V3']
def duplicate(x,y):
 if x['instrument']!=y['instrument']:return False
 if (x['version']=='V3')==(y['version']=='V3'):return x['setup']==y['setup']
 return x['side']==y['side'] and abs(x['setup']-y['setup'])<=3*M
def simulate(trades,name,p):
 cash=peak=10000.;dd=0;active=[];ledger=[];accepted=[];halt=False
 universe=trades[trades.version.isin(name.split('+'))&trades.period.isin(list(p))]
 def settle(cut):
  nonlocal cash,peak,dd,halt
  for x in sorted(active[:],key=lambda x:x['exit_time']):
   if x['exit_time']>cut:break
   if not x['complete']:halt=True;return
   active.remove(x)
   net=monetary(x['instrument'],x['net_ticks'],x['volume'])
   x.update(pnl_usd=net,capital_after=cash+net);cash+=net;peak=max(peak,cash);dd=max(dd,peak-cash)
 def mark(now):
  floating=0.
  for pos in active:
   sym=pos['instrument'];t,b,a=tape(sym,pos['day']);i=t.searchsorted(now,side='right')-1
   if i<0 or now-t[i]>M:return None
   side=pos['side'];px=(b if side==1 else a)[i]
   floating+=monetary(sym,side*(px-pos['entry'])-pos['fee'],pos['volume'])
  return min(cash,cash+floating)
 for q in sorted(universe.to_dict('records'),key=lambda r:(r['entry_time'],r['version'],TARGET.index(r['instrument']))):
  settle(q['entry_time'])
  if halt:break
  x={**q,'book':name,'stage':p,'cash':cash,'accepted':False}
  ledger.append(x)
  if any(duplicate(x,y) for y in accepted):x.update(block='duplicate');continue
  capital=mark(x['entry_time'])
  if capital is None:x.update(block='stale_mark');continue
  size,err=admit_portfolio(x,active,capital)
  if err:x.update(block=err);continue
  exposure=size['risk_usd']+sum(y['risk_usd'] for y in active)
  common=len(active)>0
  x.update(**size,accepted=True,block='',mark_capital=capital,overlap=common,same_side=common and active[0]['side']==x['side'],
   common_minutes=max(0,min(x['exit_time'],active[0]['exit_time'])-x['entry_time'])/M if common else 0,
   total_risk=exposure,aggregate_fraction=exposure/capital)
  check(exposure<=capital*.005+1e-7 and size['risk_usd']<=capital*.0025+1e-7,'riesgo')
  accepted.append(x);active.append(x)
 if not halt:settle(float('inf'))
 n=len(accepted);days=sum(period(d) in p for d in trading())
 rows=dict(stage=p,book=name,days=days,candidates=len(universe),truncated=halt,n=n,per_day=n/days,
  overlap=sum(y['overlap'] for y in accepted),same_side=sum(y['same_side'] for y in accepted),
  common_minutes=sum(y['common_minutes'] for y in accepted),max_risk=max((y['aggregate_fraction'] for y in accepted),default=0),
  turnover_risk=sum(y['risk_usd'] for y in accepted),net_usd=cash-10000,realized_dd_usd=dd,
  avg_usd=(cash-10000)/n if n else None,**{reason:sum(y['block']==reason for y in ledger) for reason in ['duplicate','same','slots','minimum','margin','risk','stale_mark']})
 return ledger,rows
def run():
 t=frame('variant_trades').query("scenario=='base' and arm=='base'")
 full=[];out=[]
 for p in ['AB','S']:
  for name in sets:
   rows,stats=simulate(t,name,p)
   if name=='V0':ref=stats;keys={r['opportunity_id'] for r in rows if r['accepted']}
   stats.update(delta_count=stats['n']-ref['n'],delta_usd=stats['net_usd']-ref['net_usd'],delta_risk=stats['turnover_risk']-ref['turnover_risk'],
     displaces_v0=len(keys-{r['opportunity_id'] for r in rows if r['accepted']}))
   full+=rows;out.append(stats)
 save(full,'portfolio_ledger');save(out,'portfolio_diagnostic')
 print(pd.DataFrame(out)[['stage','book','n','per_day','net_usd','delta_usd','max_risk','realized_dd_usd','displaces_v0']].to_string(index=False))
