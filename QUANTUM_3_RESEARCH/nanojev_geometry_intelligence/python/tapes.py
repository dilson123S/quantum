import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
import quantum_rust_core as core
def prepare():
 folder=W/'tape';folder.mkdir(exist_ok=True)
 raw=Q/'data/experiments/quantum_q5/market';c={int(r['day']):r for r in csvread(H/'tapes.csv')}
 assert min(c)==20574 and max(c)==20696
 bars=[];stat('tapes:start')
 for d,row in c.items():
  room();pieces=[];target=folder/f'{d}.bin'
  if target.exists() and hashfile(target)==row['d']:v=np.fromfile(target,dtype='<i4').reshape(-1,4)
  else:
   for j,s in enumerate(SY):
    p=raw/s/f'{d}.npz';assert hashfile(p)==row[s],p
    with np.load(p,allow_pickle=False) as z:
     t=z['t'].cumsum(dtype='i8');b=z['b'].cumsum(dtype='i8');a=b+z['s'].astype('i8')
     assert abs(float(z['p'].item())-.01)<1e-7
    r=np.empty((len(t),4),'<i4');r[:,0]=t;r[:,1]=j;r[:,2]=b;r[:,3]=a;pieces.append(r)
   v=np.vstack(pieces);v=v[v[:,0].argsort(kind='stable')]
   v.tofile(target);assert hashfile(target)==row['d']
  for j in range(4):
   y=np.ascontiguousarray(v[v[:,1]==j][:,[0,2,3]].T,dtype='i8')
   if not y.shape[1]:continue
   y[0]+=d*D
   ar=np.array(core.build_bars(*y,60000));bars.append(np.column_stack((np.full(len(ar),j),ar)))
  if d%15==0:print('day',d,flush=True);stat('tape:'+str(d))
 a=np.vstack(bars);a=a[a[:,10]==1]
 np.save(W/'m1.npy',a)
 stat('tapes:end')
if __name__=='__main__':prepare()
