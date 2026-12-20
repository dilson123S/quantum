"""Auditoría numérica de entradas archivadas. Sin nuevas decisiones ni entrenamiento."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
import ast,types,functools,zoneinfo,collections
import numpy as np,pandas as pd,quantum_rust_core as core
from scipy.special import ndtr,softmax
def pure(f,names,g,constants=()):
 # Las librerías originales tienen arranques con efectos secundarios. Solo funciones puras.
 tree=ast.parse(f.read_bytes())
 tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names or isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in constants]
 need(sum(isinstance(n,ast.FunctionDef) for n in tree.body)==len(names),str(f))
 exec(compile(tree,str(f),'exec'),g)
def extract():
 pins()
 const={}
 pure(J/'research/experiences.py',[],const,['WIDTH','F','TF'])
 orig=types.SimpleNamespace(**{a:const[a] for a in ['WIDTH','F','TF']})
 need(orig.WIDTH==[64,32,24] and orig.F==SPEC['features'] and list(TF)==list(orig.TF),'definitions')
 env=dict(orig=orig,d=types.SimpleNamespace(SY=SY,contracts=SPEC['terms']),dt=dt,ZoneInfo=zoneinfo.ZoneInfo,lru_cache=functools.lru_cache,
   np=np,pd=pd,core=core,ndtr=ndtr,softmax=softmax,live=True,spec=SPEC,models=['V1','N1','Logit'],sides=['buy','sell'],DAY=86400000,M=60000,
   date=lambda i:dt.date(1970,1,1)+dt.timedelta(days=i))
 pure(L/'quantum_intraday_lab/data/session_calendar.py',['schedule'],env,['NY','HOL'])
 pure(J/'nanojev/decision_engine.py',['decide'],env)
 pure(V/'base03.py',['predict'],env)
 pure(V/'stream_features.py',['make','batch'],env)
 with np.load(V/'frozen/weights1.npz',allow_pickle=False) as pack:w=dict(pack)
 return env,w
def audit():
 env,w=extract()
 captured={}
 def inspect(g,frames,w):
  captured.update(X=g[SIZE].to_numpy('f4'),banks={k:v.to_numpy('f4') for k,v in frames.items()},ids=g.sym.tolist())
  return original(g,frames,w)
 SIZE=SPEC['ctx']
 original=env['predict'];env['predict']=inspect
 stamps={};observed={};hist={};metrics=[];delta=[];verified=[];probes=[]
 with ro() as db:
  ts=db.execute('select t,capture,infer,seal,commit_ms from timing where t<=? order by t',(END,)).fetchall()
  samples=db.execute(SQL+' and f.t<=? order by f.t,f.j',(END,)).fetchall()
  for r in samples:observed.setdefault(r[1],{})[r[0]]=r
  chunks=db.execute('select * from chunks where hi<=? order by lo',(END,)).fetchall()
  full=tables(db,END)
 a={k:[] for k in full};chain='';previous=1797379200000
 for lo,hi,h,at in chunks:
  need(lo==previous and hi<=at and filehash(D/'quotes'/f'{lo}.npz')==h,'chunk/chain')
  chain=sha((chain+h).encode());hist[hi]=sha((chain+SH).encode());previous=hi
 for idx,(t,cap,infer,seal,commit) in enumerate(ts):
  if idx%5==0:pause()
  for key,v in full.items():
   z=a[key]
   while len(z)<len(v) and v[len(z)][1]<=t:z.append(v[len(z)])
  captured.clear()
  recs=env['batch'](a,t,w)
  need(set(recs)==set(observed[t]),f'population {t}')
  for ix,j in enumerate(captured['ids']):
   r=observed[t][j];atr,row=recs[j];p=json.loads(r[7])[0]
   err=max(abs(float(row[k])-p[k]) for k in ('V1_buy','V1_sell','V1_sd_buy','V1_sd_sell'))
   need(err<1e-6 and p['V1_side']==row['V1_side']==r[9] and r[6]==hist[t] and r[5]==MODEL and r[2]==atr,'divergence '+str((t,j,err)))
   features=captured['X'][ix].tobytes()
   for k,n in zip(TF,[64,32,24]):features+=captured['banks'][k][ix*n:(ix+1)*n].tobytes()
   proof_hash,cross=proof(a,j,t)
   verified.append(dict(t=t,j=j,feature_hash=sha(features),input_hash=proof_hash,source_hash=r[6],side=r[9],error=err,mask=''.join(str(int(e=='missing_mask')) for e in cross)))
  if len(recs)==4 and idx%5==0 and all(x!='missing_mask' for x in cross):
   # Diferencias de sensibilidad. Sin clasificar estos cálculos como pronósticos.
   for k in [0,1,2,3]:
    raw=dict(a);v=a[k,5][-1].copy();v[5]+=.5
    raw[k,5]=a[k,5][:-1]+[v]
    alt=env['batch'](raw,t,w)
    for j in recs:
     if j!=k and j in alt:
      probes.append(dict(t=t,peer=k,j=j,abs_delta=max(abs(alt[j][1][f]-recs[j][1][f]) for f in ('V1_buy','V1_sell'))))
   raw=dict(a);raw[0,60]=[]
   alt=env['batch'](raw,t,w)
   for j in [1,2,3]:
    diff=max(abs(alt[j][1][f]-recs[j][1][f]) for f in ('V1_buy','V1_sell'))
    delta.append(dict(t=t,j=j,impact_no_h1_gold=diff,change_side=alt[j][1]['V1_side']!=recs[j][1]['V1_side']))
 output('evidence/features.csv',verified);output('evidence/sensitivity.csv',probes);output('evidence/no_gold_h1.csv',delta)
 weights=[]
 for i,k in enumerate(SIZE):
  weights.append(dict(feature=k,**{str(n):float(np.linalg.norm(w[f'v{n}.encoder.merge.0.weight'][:,-len(SIZE)+i])) for n in SPEC['seeds']}))
 output('evidence/input_weights.csv',weights)
 print('features',len(verified),max(r['error'] for r in verified),'cross',len(probes),'gold->nasdaq',[(len(x),max(x),sum(bool(v) for v in x)) for x in [[r['abs_delta'] for r in probes if r['peer']==0 and r['j']==1]]],'H1',len(delta),max(r['impact_no_h1_gold'] for r in delta),sum(r['change_side'] for r in delta))
if __name__=='__main__':audit()
