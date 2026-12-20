"""Standard library only. Read-only independent audit of the review archive."""
from pathlib import Path
from zipfile import ZipFile
import json,hashlib,csv,io,collections,math,sys
path=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name('QUANTUM_NEURAL_RUST_V03_REVIEW.zip')
with ZipFile(path) as z:
 m=json.loads(z.read('manifest.json'))
 assert len(z.namelist())==len(m)+1 and set(z.namelist())==set(m)|{'manifest.json'}
 for name,h in m.items():
  assert hashlib.sha256(z.read(name)).hexdigest()==h,name
 print('SHA256 verified',len(m))
 def read(n):return csv.DictReader(io.TextIOWrapper(z.open('results/'+n+'.csv'),encoding='utf-8'))
 scores={r['system']:r for r in read('portfolio_comparison')}
 assert len(scores)==8
 by=collections.defaultdict(list)
 for t in read('audit_fills'):
  if float(t['why'])<=0:continue
  amount=(float(t['side'])*(float(t['exit'])-float(t['entry']))-float(t['fee']))*float(t['contract'])*.01*float(t['lots'])
  assert abs(amount-float(t['net']))<1e-7
  by[t['system']].append((int(float(t['exit_ms'])),amount))
 for k,r in scores.items():
  a=by[k];curve=collections.defaultdict(float)
  for ms,net in a:curve[ms]+=net
  e=pk=dd=0.
  for ms in sorted(curve):e+=curve[ms];pk=max(e,pk);dd=max(dd,pk-e)
  pf=sum(max(u,0) for _,u in a)/-sum(min(u,0) for _,u in a)
  assert len(a)==int(r['n']) and abs(dd-float(r['dd']))<1e-6 and abs(e-float(r['net']))<1e-6 and abs(pf-float(r['pf']))<1e-6
  print(k,len(a),round(e,3),round(dd,3))
 n=0;prev=0
 for r in read('expert_selection'):
  assert prev<int(r['observation_id']) and max(int(r['pair_last']),int(r['session_last']))<int(r['request'])
  prev=int(r['observation_id']);n+=1
 assert n==76483
 print('Verified individual fills, realized DD, PF, and',n,'chronological decision IDs.')

