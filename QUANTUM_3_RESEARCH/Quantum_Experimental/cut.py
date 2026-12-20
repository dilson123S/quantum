"""Copia de verificación de los eventos nuevos ya sellados. No genera señales."""
import json,csv,hashlib
from pathlib import Path
L=Path(__file__).resolve().parent;P=L/'prospective';R=L/'results'
state=json.loads((P/'last.json').read_bytes());report=json.loads((R/'prospective_books.json').read_bytes())
archive={}
for k,h in report['frozen']['files'].items():assert hashlib.sha256((L/k).read_bytes()).hexdigest()==h
assert state['through']==report['through'] and not report['terminal'] and not report['orders']
for row in state['observations']:
 key,t,stamp,sym,side,status,h,expert=row
 if status not in ('propose','await_valuation','await_tape'):continue
 assert report['from_ms']<=t<=stamp<t+1000
 archive[key]=dict(source=key,request=t,sealed=stamp,instrument=['XAUUSD','US Tech 100','US SP 500','Wall Street 30'][sym],side=side,expert=expert,status=status,identity=h)
jobs={r[0]:r for r in csv.reader((P/'input/jobs.txt').open())}
rows=[];seen=set()
for x in csv.DictReader((P/'forward_audit.csv').open()):
 key=state['ids'][x['uid']];u=archive[key];z=jobs[x['uid']]
 assert u['sealed']<int(x['fill_ms'])
 identity=(x['policy'],x['model'],key)
 assert identity not in seen
 seen.add(identity)
 rows.append(dict(**u,policy=x['policy'],model=x['model'],decision=x['reason'],fill_ms=x['fill_ms'],fill_ticks=x['fill_ticks'],sl=z[5],tp=z[6],lots=x['lots'],risk=x['risk'],closed=x['closed_ms'],net=x['net']))
with (R/'observations_at_cut.csv').open('w',newline='',encoding='utf-8-sig') as f:
 w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows);w.writerows(v for v in archive.values() if v['status']!='propose')
print('verified',len(seen),'book records',len(archive),'sealed signals by hybrid')

