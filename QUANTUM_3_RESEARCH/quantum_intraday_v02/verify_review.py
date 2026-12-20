"""Comprobación portátil. Solo biblioteca estándar, sin ejecutar el motor."""
import csv,io,hashlib,json,math,sys,zipfile
from pathlib import Path
zip_path=Path(sys.argv[1]) if len(sys.argv)>1 else None
z=zipfile.ZipFile(zip_path) if zip_path else None
def read(path):
 return z.read(path) if z else (Path(__file__).parent/path).read_bytes()
def verify(v,where):
 if not v:raise ValueError(where)
def csvs(name):
 return list(csv.DictReader(io.StringIO(read('results/'+name+'.csv').decode('utf8'))))
def equal(x,y):verify(abs(float(x)-float(y))<1e-7,(x,y))
def draw(arr):
 val=high=dd=0.
 for x in arr:
  val+=x;high=max(high,val);dd=max(dd,high-val)
 return dd
m=json.loads(read('manifest.json'))
if z:verify(set(z.namelist())==set(m['files'])|{'manifest.json'} and len(z.namelist())==len(m['files'])+1,'inventario')
for p,h in m['files'].items():verify(hashlib.sha256(read(p)).hexdigest()==h,p)
f=csvs('impulse_funnel');p=csvs('rejected_path_analysis');tr=csvs('variant_trades')
verify(len(f)==len(set(r['opportunity_id'] for r in f))==1487 and len(p)==4461,'embudo')
verify(len(set((r['opportunity_id'],r['scenario']) for r in tr))==len(tr),'duplicación')
for t in tr:
 net=int(t['side'])*(float(t['exit_price'])-float(t['entry']))-float(t['fee'])
 equal(t['net_r'],net/float(t['denominator']))
for w in csvs('economic_results'):
 a=sorted((r for r in tr if r['period'] in w['period'] and r['scenario']=='base' and all(w[k]==r[k] for k in ['instrument','arm','version'])),key=lambda r:int(r['entry_time']))
 x=[float(r['net_r']) for r in a]
 equal(w['n'],len(x));equal(w['net_r'],sum(x));equal(w['dd_r'],draw(x))
 equal(w['win'],sum(r>0 for r in x));equal(w['loss'],sum(r<0 for r in x))
b=csvs('portfolio_ledger')
for u in csvs('portfolio_diagnostic'):
 a=sorted((r for r in b if r['stage']==u['stage'] and r['book']==u['book'] and r['accepted']=='True'),key=lambda r:int(r['exit_time']))
 x=[float(r['volume'])*.01*float(r['net_ticks']) for r in a]
 equal(len(a),u['n']);equal(sum(x),u['net_usd']);equal(draw(x),u['realized_dd_usd'])
 verify(all(float(r['aggregate_fraction'])<=.00500000001 and float(r['risk_usd'])<=.0025*float(r['mark_capital'])+1e-9 for r in a),'riesgo')
stats=sorted(csvs('statistical_results'),key=lambda r:float(r['p']));highest=0
verify(len(stats)==148,'Holm')
for i,r in enumerate(stats):
 highest=min(1,max(highest,(len(stats)-i)*float(r['p'])));equal(r['holm'],highest)
print('OK',len(m['files']),'archivos,',len(f),'impulsos,',len(tr),'liquidaciones, 10 carteras y 148 ajustes Holm.')
