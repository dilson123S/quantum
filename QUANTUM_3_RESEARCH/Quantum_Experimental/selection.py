import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *

import csv,collections
def load(p):
 with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
meta={(r['model'],r['uid']):r for r in load(C/'proposals.csv')}
selected=collections.defaultdict(dict)
for r in load(C/'current_audit.csv'):
 if r['policy']!='D' or r['model'] not in ('P3','V1'):continue
 m=meta[r['model'],r['uid']];key=(m['request'],m['symbol'])
 assert key not in selected[r['model']]
 selected[r['model']][key]=(m,r)
data=[]
def score(p):
 if p is None:return 0.
 m,r=p
 if int(r['outcome'])<=0:return None
 assert float(r['lots'])>0
 return float(r['net'])/float(r['risk'])
for k in sorted(selected['P3'].keys()|selected['V1'].keys()):
 a=selected['V1'].get(k);b=selected['P3'].get(k)
 va,vb=score(a),score(b)
 if a and b and a[0]['side']==b[0]['side']:
  assert va==vb or abs(va-vb)<1e-8
  kind='same'
 elif a and b:kind='opposite'
 elif b:kind='added'
 else:kind='omitted'
 data.append(dict(request=k[0],instrument=k[1],type=kind,expert=b[0]['expert'] if b else '',r_v1=va,r_p3=vb,difference=vb-va if None not in (va,vb) else None))
with (R/'neural_selection.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.DictWriter(f,fieldnames=data[0].keys());w.writeheader();w.writerows(data)
for k in sorted(set(r['type'] for r in data)):
 x=[r for r in data if r['type']==k];v=[r for r in x if r['difference'] is not None]
 print(k,len(x),len(v),sum(i['r_v1']>0 for i in v),sum(i['r_p3']>0 for i in v),round(sum(i['difference'] for i in v),4))

