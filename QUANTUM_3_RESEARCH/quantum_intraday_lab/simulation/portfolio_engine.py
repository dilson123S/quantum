"""Capital ficticio. Solo para configuraciones declaradas prometedoras."""
from common import *
from data.contract_adapter import monetary,margin
from decimal import Decimal,ROUND_FLOOR
import math
def size(sym,entry,stop_distance,cost,capital,held,free):
 p=S['portfolio'];f=I[sym]
 budget=min(capital*p['risk'],capital*p['aggregate']-held)
 step=Decimal(str(f['step']))
 per=monetary(sym,stop_distance+cost,1)
 if budget<=0 or per<=0:return None,'risk'
 qty=float(min(Decimal(str(f['max'])),(Decimal(str(budget))/Decimal(str(per))/step).to_integral_value(rounding=ROUND_FLOOR)*step))
 if qty<f['min']:return None,'minimum'
 m=margin(sym,entry,qty)
 if m>free:return None,'margin'
 risk=qty*per
 require(0<risk<=budget+1e-8,'exceso')
 return dict(volume=qty,margin=m,risk_usd=risk,budget=budget),None
def admit_portfolio(r,active,capital):
 if any(v['instrument']==r['instrument'] for v in active):return None,'same'
 if len(active)>=S['portfolio']['slots']:return None,'slots'
 return size(r['instrument'],r['entry'],r['stop_distance'],r['fee']+r['slip'],capital,sum(x['risk_usd'] for x in active),capital-sum(x['margin'] for x in active))

def book(records,deposit):
 active=[];closed=[];blocked=[];curve=[];cash=deposit
 # No se consulta el resultado al admitir. El libro liquida eventos ya ocurridos.
 order=sorted(records,key=lambda x:(x['entry_time'],list(I).index(x['instrument']),list(ARMS).index(x['strategy'])))
 def release(t):
  nonlocal cash
  for pos in sorted(active[:],key=lambda v:v['exit_time']):
   if pos['exit_time']>t:break
   require(pos['complete'],'trayectoria sin cobertura en cartera')
   pos['pnl_usd']=monetary(pos['instrument'],pos['net_ticks'],pos['volume'])
   cash+=pos['pnl_usd'];pos['balance']=cash;closed.append(pos);active.remove(pos)
 for r in order:
  release(r['entry_time'])
  v,reason=admit_portfolio(r,active,cash)
  if reason:
   blocked.append(dict(id=r['opportunity_id'],reason=reason));continue
  cur=dict(r,**v)
  cur['simultaneous']=len(active)+1;cur['same_time']=any(a['entry_time']==r['entry_time'] for a in active)
  cur['correlated_US']=sum(a['instrument']!='XAUUSD' for a in active)+(r['instrument']!='XAUUSD')
  cur['total_risk']=(v['risk_usd']+sum(a['risk_usd'] for a in active))/cash
  cur['total_margin']=v['margin']+sum(a['margin'] for a in active)
  active.append(cur)
 release(float('inf'))
 both=sum(1 for i,a in enumerate(closed) for b in closed[i+1:] if b['entry_time']<a['exit_time'] and a['pnl_usd']<0 and b['pnl_usd']<0)
 return closed,blocked,cash,both
def simulate():
 import pandas as pd
 from data.session_calendar import trading
 from validation.bootstrap import week
 z=pd.read_csv(OUT/'classification.csv')
 selected=z[z.classification=='PROMETEDORA']
 p=S['portfolio']
 days=len(trading('A'))+len(trading('B'))
 result=dict(status='SIN_CONFIGURACIONES_ADMISIBLES',selected=len(selected),days=days,capital=p['capital'],risk=p['risk'],cap=p['aggregate'],trades=0,operations_day=0.,net_usd=None,simulated=False)
 if len(selected):
  t=pd.read_csv(OUT/'trades.csv')
  t=t[(t.arm=='base')&(t.scenario=='base')&t.period.isin(['A','B'])].merge(selected[['instrument','strategy']],on=['instrument','strategy'])
  a,b,cash,both=book(t.to_dict('records'),p['capital'])
  result.update(status='EXPLORATORIA',simulated=True,trades=len(a),rejected=len(b),operations_day=len(a)/days,net_usd=cash-p['capital'],losing_pairs=both)
  if a:
   rows=pd.DataFrame(a);rows.to_csv(OUT/'portfolio_book.csv',index=False)
   rows['week']=rows.day.map(week)
   rows.pivot_table(index='week',columns=['instrument','strategy'],values='pnl_usd',aggfunc='sum',fill_value=0).corr().to_csv(OUT/'portfolio_corr.csv')
   result.update(peak_risk=rows.total_risk.max(),peak_margin=rows.total_margin.max(),together=(rows.simultaneous>1).sum(),two_us=(rows.correlated_US>1).sum())
  pd.DataFrame(b).to_csv(OUT/'portfolio_rejects.csv',index=False)
 pd.DataFrame([result]).to_csv(OUT/'portfolio_results.csv',index=False)
 print(result)
