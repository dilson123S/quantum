import sys,os,subprocess,hashlib,json,time
from pathlib import Path
P=Path(__file__).resolve().parent;V=P.parent
os.environ.update(OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
import numpy as np,quantum_rust_core as rust
f=P/'initial_H1.json'
assert not f.exists() and __debug__ and sys.flags.isolated
cmd=[str(Path(os.environ['LOCALAPPDATA'])/'Programs/Python/Python314/python.exe'),'-I','-B',str(P/'prior_read.py')]
a=[[] for _ in range(4)];trace=[];H=3600000;cut=1797379200000
with subprocess.Popen(cmd,stdout=subprocess.PIPE,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW) as p:
 while True:
  v=p.stdout.read(32)
  if not v:break
  j,start,n,gap=map(int,np.frombuffer(v,'<i8'))
  assert 0<=j<4 and 0<=n<3000000 and cut-120*H<=start<cut and start%H==0
  b=p.stdout.read(24*n)
  x=np.frombuffer(b,'<i8').reshape(n,3)
  assert int(np.diff(np.r_[start,x[:,0],start+H]).max())==gap
  if n:
   r=rust.build_bars(*[np.ascontiguousarray(u) for u in x.T],H)
   assert len(r)==1 and r[0][0]==start and r[0][1]==start+H and bool(r[0][9])==(gap<=60000)
   if gap<=60000:a[j].append(r[0])
  trace.append(dict(sym=j,open_ms=start,n=n,max_gap=gap,sha=hashlib.sha256(b).hexdigest(),complete=gap<=60000))
  if len(trace)%40==0:print(len(trace),list(map(len,a)),flush=True)
 assert p.wait()==0
for j,b in enumerate(a):
 b.reverse()
 assert len(b)==len(set(r[0] for r in b))==49 and b[-1][1]<=cut
 history=[g for g in trace if g['sym']==j]
 assert [g['open_ms'] for g in history]==list(range(cut-H,int(b[0][0])-1,-H))
 assert [g['open_ms'] for g in history if g['complete']]==[int(r[0]) for r in reversed(b)]
obj=dict(created=time.time_ns()//1000000,context_only=True,source='MT5 Deriv-Demo',tf=60,end=cut,bars=a)
with f.open('x') as g:json.dump(obj,g)
(P/'evidence/context_audit.json').write_text(json.dumps(dict(context_sha=hashlib.sha256(f.read_bytes()).hexdigest(),checks=trace),indent=1))
print('PASS',len(trace),[b[0][0] for b in a],list(map(len,a)))
