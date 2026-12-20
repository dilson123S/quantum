"""Contrastes independientes de cobertura, presupuesto temporal y riesgo. Sin consultas a la API de trading."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from archive import rows,chain
from statistics import median
def audit():
 pause()
 quotes=[]
 for suffix in ('D001','D002'):
  f=next(OLD.glob(f'MT5_{suffix}_*.csv'))
  for x in rows(f):
   quotes.append(dict(account=suffix,**x,sha=filehash(f)))
 def bar(s,m):return next(x for x in quotes if x['account']==s and f'T22:{m}:' in x['start'])
 need(bar('D001','15')['digest']==bar('D002','15')['digest'] and bar('D002','15')['added']=='649','later revisions')
 need(bar('D002','20')['added']=='2' and bar('D002','45')['missing']=='2','identity')
 output('evidence/mt5_windows.csv',quotes)
 chain(OUT/'terminals',quotes)
 timeline=rows(P/'latency_breakdown.csv')
 timed=[r for r in timeline if int(r['in_bench'])]
 failures=[r for r in timed if int(r['commit'])>=1000]
 stats=[]
 for k in ('lag_source','compute','seal','commit','publication_after_seal'):
  a=sorted(int(x[k]) for x in timed)
  stats.append(dict(metric=k,n=len(a),median_ms=median(a),p95_ms=a[math.ceil(.95*len(a))-1],p99_ms=a[math.ceil(.99*len(a))-1],max_ms=max(a)))
 output('evidence/budgets.csv',stats)
 need(len(failures)==1 and failures[0]['commit']=='1085','timing')
 ct=rows(OUT/'transport.csv')
 avail=[]
 for j,s in enumerate(SY):
  a=[x for x in ct if x['symbol']==s]
  for k in 'AB':
   v=[x for x in a if x[k]=='1']
   avail.append(dict(symbol=s,policy=k,sealed_cuts=len(a),received_at_commit=len(v),local_rate=len(v)/len(a),proposals=sum(x['side']!='0' for x in v),abstain=sum(x['side']=='0' for x in v)))
 output('evidence/availability.csv',avail)
 current=OUT/'service_snapshot.json'
 if not current.exists():
  a=load(RESULT/'reports/local/salud.json');b=load(C/'enlace/run/estado.json')
  pins()
  immutable(current,dict(snapshot=now(),health={k:a[k] for k in ['at','through','principal','flex','hold','neural','stop','main_ready','flex_ready','ram_mb','free_mb','errors']},
   experimental={k:b[k] for k in ['pid','account','mode','permits','shadow_p3','errors','hold','receipt_error','last_receipt']},
   pilot='passive only',model=filehash(V/'frozen/weights1.npz')))
 print(stats)
if __name__=='__main__':audit()
