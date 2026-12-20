"""Verifica el paquete extraído, sin necesidad del repo ni de los ticks."""
from pathlib import Path
import math,csv,json,hashlib,collections
R=Path(__file__).resolve().parent
def rows(f):
 with (R/'results'/f).open(encoding='utf8',newline='') as z:yield from csv.DictReader(z)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def audit():
 if not __debug__:raise ValueError('Se requieren las comprobaciones')
 m=json.loads((R/'manifest.json').read_bytes())
 for p,h in m['sha256'].items():assert sha(R/p)==h,p
 assert len(list(rows('data_quality.csv')))==1460
 assert sum(int(x['ticks']) for x in rows('data_quality.csv'))==284403584
 base=collections.defaultdict(list);ids=set();checks=0
 for r in rows('trades.csv'):
  key=(r['scenario'],r['opportunity_id'])
  assert key not in ids
  ids.add(key)
  if r['complete']=='False':
   assert r['exit_reason']=='DATA_FAILURE' and not r['net_r']
   continue
  den=float(r['denominator'])
  v=(int(r['side'])*(float(r['exit_price'])-float(r['entry']))-float(r['fee']))/den
  assert abs(v-float(r['net_r']))<1e-9
  assert int(r['timestamp'])<int(r['entry_time'])<=int(r['exit_time'])
  checks+=1
  if r['scenario']==r['arm']=='base' and r['period']!='S':base[r['instrument'],r['strategy']].append(v)
 for r in rows('classification.csv'):
  v=base[r['instrument'],r['strategy']]
  assert abs(math.fsum(v)-float(r['base_r']))<1e-8 and len(v)==int(r['n_a'])+int(r['n_b'])
 assert len(base)==12 and checks==17690
 p=list(rows('statistical_results.csv'))
 assert len(p)==100 and min(float(r['holm']) for r in p)>.05
 assert next(rows('portfolio_results.csv'))['simulated']=='False'
 print('OK',len(m['sha256']),'archivos,',checks,'cierres con controles y estrés,',sum(map(len,base.values())),'principales A+B, 100 contrastes')
if __name__=='__main__':audit()
