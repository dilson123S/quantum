"""Prueba CPU sin gradientes, sin leer pesos, sin persistir redes ni pronósticos."""
import sys,os,time,json,types
from pathlib import Path
os.environ['CUDA_VISIBLE_DEVICES']='-1'
import torch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from muestra import *
sys.path.insert(0,str(N))
from nanojev.neural_heads import Neural
torch.set_num_threads(1)
torch.manual_seed(4711)
frozen=json.loads((N/'v03/frozen/spec.json').read_bytes())
ctx=frozen['ctx']; assert len(set(ctx))==len(ctx) and list(frozen['features'])==F
make=extract(N/'v03/stream_features.py',['make'],dict(np=np,core=core,orig=types.SimpleNamespace(F=F)))['make']
# Un corte fijado en el tramo de ajuste con las cuatro series, sin seleccionar por desenlace.
t=int(pd.Timestamp('2025-10-15 12:00:00',tz='UTC').timestamp()*1000)
peer={};rows=[]; seq={k:[] for k in sizes};checks=0
for j,s in enumerate(syms):
 frames,raw=features(s)
 assert t in set(ready(frames).t)
 x=frames[5].set_index('close_time')
 assert t in x.index and t-5*M in x.index
 peer[f'ctx_ret{j}']=float(x.loc[t].lr);peer[f'ctx_missing{j}']=0
 _,_,op,_=daymeta('2025-10-15')
 z=dict(ctx_sin=np.sin(2*np.pi*t/D),ctx_cos=np.cos(2*np.pi*t/D),ctx_ny=(t-op)/D,ctx_usa=int(t>=op),ctx_asia=int(t%D<420*M))
 for i in range(4):z[f'ctx_asset{i}']=int(i==j)
 for k,width in sizes.items():
  f=frames[k];f=f[f.close_time<=t]; assert 0<=t-f.close_time.iloc[-1]<k*M
  mat=f[cols].to_numpy('f8')
  a,u,atr,mom,spread=make(mat,k)
  np.testing.assert_allclose(a[-width:],f[F].to_numpy()[-width:],rtol=1e-9,atol=1e-9)
  for var in ['trend','er','vol']:
   np.testing.assert_allclose(u['ctx_'+var+str(k)],f[var].iloc[-1],rtol=1e-9,atol=1e-9)
  seq[k].append(a[-width:])
  z.update(u);checks+=1
  if k==5:z.update(ctx_cost=spread/atr,ctx_momentum=mom)
 rows.append(z)
for z in rows:
 z.update(peer)
 assert set(z)==set(ctx) and np.isfinite(list(z.values())).all()
x=[torch.tensor(np.stack(v),dtype=torch.float32) for v in seq.values()]
v=torch.tensor([[z[h] for h in ctx] for z in rows],dtype=torch.float32)
assert all(torch.isfinite(a).all() for a in x)
model=Neural(len(ctx)).eval()
with torch.inference_mode():
 y=model(x,v)
 assert [tuple(q.shape) for q in y]==[(4,2,3),(4,3,5),(4,2,2),(4,2),(4,64)]
 assert all(torch.isfinite(a).all() and not a.requires_grad for a in y)
out=dict(torch=str(torch.__version__),rust=str(core.__file__),nparam=sum(p.numel() for p in model.parameters()),inputs=[list(q.shape) for q in x+[v]],heads=[list(q.shape) for q in y],finite=True,comparisons=checks,context=len(ctx),stamp=t,weights='untrained temporary, CPU',peak_MB=round(proc.memory_info().peak_wset/2**20,2))
print(out)
Path('canal.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
