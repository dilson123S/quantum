from base import *
from events import generate,admit3,run3
from itertools import groupby
def run():
 signals=[];tr=[];rej=[];paths=[];stress=[];checks=[]
 for s in TARGET:
  print(s,now(),flush=True)
  rows=generate(s)
  for (d,v),batch in groupby(sorted(rows,key=lambda r:(r['day'],r['version'],r['timestamp'],r['opportunity_id'])),lambda r:(r['day'],r['version'])):
   batch=list(batch)
   sigs=[r for r in batch if r['state']=='ENTRY_REQUESTED']
   q=tape(s,d)
   for r in sigs:
    x=(admit3 if v=='V3' else admit)(r,q)
    r['census']=x['reason'] or 'eligible'
    checks.append(dict(version=v,opportunity_id=r['opportunity_id'],**x))
   settled=(run3 if v=='V3' else run_rows)(sigs)
   for target,new in zip([tr,rej,paths,stress],settled):
    target.extend(dict(row,version=v) for row in new)
   signals+=batch
  print(s,'listo',now(),flush=True)
 check(len({e['opportunity_id'] for e in signals})==len(signals),'duplicación')
 for name,rows in [('signals',signals),('trades',tr),('rejected',rej),('transitions',paths),('stress',stress),('census',checks)]:
  save(rows,'variant_'+name)
 t=frame('variant_trades')
 print(t[(t.arm=='base')&(t.scenario=='base')].groupby(['instrument','version','period']).net_r.agg(['size','sum']))
