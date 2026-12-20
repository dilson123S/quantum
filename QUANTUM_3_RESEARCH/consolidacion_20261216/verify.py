"""Reconciliación económica portátil con la biblioteca estándar. Ejecutar tras extraer el paquete."""
from pathlib import Path
from collections import Counter,defaultdict
from decimal import Decimal as D
import csv,hashlib,json
root=Path(__file__).resolve().parent
def rows(file):
 with (root/'results'/(file+'.csv')).open(encoding='utf8',newline='') as stream:return list(csv.DictReader(stream))
def equal(a,b):
 if abs(D(str(a))-D(str(b)))>D('0.000001'):raise ArithmeticError((a,b))
def check(cond,label):
 if not cond:raise ValueError(label)
def run():
 if (root/'SHA256.json').exists():
  data=json.loads((root/'SHA256.json').read_bytes())
  for k,v in data.items():check(hashlib.sha256((root/k).read_bytes()).hexdigest()==v,k)
  print('SHA-256 OK',len(data))
 trades=rows('portfolio_trades')
 lost=rows('portfolio_rejections')
 check(len({x['id'] for x in trades+lost})==len(trades+lost)==793,'origins')
 p=rows('portfolio_comparison')[-1]
 z=[];daily=defaultdict(list)
 for r in trades:
  net=(D(r['side'])*(D(r['exit'])-D(r['entry']))-D(r['fee']))*D(r['lots'])*(D('1') if r['symbol']=='XAUUSD' else D('.01'))
  equal(net,r['net']);z.append(net);daily[r['day']].append(net)
  check(D(r['risk'])<=D(r['budget'])+D('1e-8') and D(r['risk_pct'])<=D('.500001') and D(r['us_pct'])<=D('.250001'),'risk')
  check(int(r['origin'])<=int(r['request'])<int(r['entry_ms'])<=int(r['exit_ms']),'time')
 equal(sum(z),p['net']);equal(sum(a for a in z if a>0)/-sum(a for a in z if a<0),p['pf'])
 balance=peak=D(10000); dd=D(0)
 for r in sorted(trades,key=lambda x:int(x['exit_ms'])):
  balance+=D(r['net']);peak=max(peak,balance);dd=max(dd,peak-balance)
 equal(dd,p['max_dd_closed'])
 per=rows('portfolio_risk')
 for d in per:equal(sum(daily[d['day']]),d['net'])
 equal(max(D(d['day_equity_dd']) for d in per),p['max_dd_equity'])
 print('PORTFOLIO',len(trades),'net',sum(z),'closed DD',dd,'shortfall',len(per)*2-len(z))
 for y in ('2023','2024'):
  for sym in ('ustech','us500'):
   sub=rows('idx_'+sym+'_trades'+y)
   cov=rows('idx_'+sym+'_coverage'+y)
   name=cov[0]['symbol']
   for m in rows('idx_summary'+y):
    if m['symbol']!=name or m['group']!='all':continue
    selected=[v for v in sub if v['complete']=='True' and v['tariff']==m['tariff'] and v['scenario']==m['scenario']]
    check(len(selected)==int(m['trades']),'ledger')
    if not selected:continue
    net=0
    for v in selected:
     amt=1 if m['scenario']=='base' else 1.5
     fee=amt*(20 if m['tariff']=='original' else (float(v['entry'])+float(v['exit_price']))*45e-6)
     a=(int(v['side'])*(float(v['exit_price'])-float(v['entry']))-fee)/float(v['denominator'])
     equal(a,v['net_r']);net+=a
    equal(net,m['net_r'])
   print(name,y,'accounting OK')
  for src in ['external_summary'+y]+(['transfer_results'] if y=='2023' else []):
   t=rows('transfer_trades' if src=='transfer_results' else 'external_trades'+y)
   for a in rows(src):
    if a['group']!='all':continue
    x=[b for b in t if b['scenario']==a['scenario'] and b['instrument']==a['symbol'] and b['complete']=='True']
    equal(len(x),a['trades'])
    if x:equal(sum(D(b['net_r']) for b in x),a['net_r'])
 s=rows('sequence_diagnostic')
 check(len(s)==134 and sum(int(v['has_sequence']) for v in s)==108,'sequences')
 print('ALL CHECKS PASSED')
if __name__=='__main__':run()
