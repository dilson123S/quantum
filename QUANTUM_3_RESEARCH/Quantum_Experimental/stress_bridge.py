"""Contabilidad del estrés sin recalibrar las decisiones. Las valoraciones fijas son un contraste, no una cartera."""
from pathlib import Path
import csv,math
L=Path(__file__).resolve().parent
C=L/'cache';R=L/'results'
def rows(name):
 with (C/name).open(encoding='utf-8-sig') as f:yield from csv.DictReader(f)
meta={(x['model'],x['uid']):x for x in rows('proposals.csv')}
key=lambda x:(x['model'],x['policy'],x['uid'])
values={key(x):x for x in rows('current_mix_audit.csv')}
data={}
for x in rows('current_audit.csv'):
 k=key(x)
 if not k[0].startswith('Hybrid'):continue
 z=values[k];a=meta[k[0],k[2]]
 r=data.setdefault(k[:2],dict(model=k[0],policy=k[1],before=0,after=0,base_n=0,new_n=0,omitted_n=0,common_n=0,repriced=0,lot_change=0,new=0,omitted=0))
 old=float(x['net']);new=float(z['net'])
 if math.isfinite(old):r['before']+=old;r['base_n']+=1
 if math.isfinite(new):r['after']+=new
 if math.isfinite(old) and math.isfinite(new):
  r['common_n']+=1
  moved=(int(a['side'])*(float(z['close_ticks'])-float(z['fill_ticks']))-float(z['fee_ticks']))*float(x['lots'])*(1. if a['symbol']=='XAUUSD' else .01)
  r['repriced']+=moved-old;r['lot_change']+=new-moved
 elif math.isfinite(new):r['new']+=new;r['new_n']+=1
 elif math.isfinite(old):r['omitted']+=old;r['omitted_n']+=1
for r in data.values():
 assert abs(r['before']+r['repriced']+r['lot_change']+r['new']-r['omitted']-r['after'])<1e-6
 for k,v in r.items():
  if isinstance(v,float):r[k]=round(v,5)
 if r['policy']=='Flexible':print(r)
with (R/'stress_bridge.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.DictWriter(f,fieldnames=next(iter(data.values())).keys());w.writeheader();w.writerows(data.values())

