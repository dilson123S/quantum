import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
import numpy as np
def main():
 folder=W/'tape';folder.mkdir(exist_ok=True)
 raw=Q/'data/experiments/quantum_q5/market'
 for row in rows(H/'tapes.csv'):
  room();d=int(row['day']);target=folder/f'{d}.bin'
  if target.exists() and sha(target)==row['d']:continue
  pieces=[]
  for j,s in enumerate(SY):
   p=raw/s/f'{d}.npz';assert sha(p)==row[s],p
   with np.load(p,allow_pickle=False) as z:
    t=z['t'].cumsum(dtype='i8');b=z['b'].cumsum(dtype='i8');a=b+z['s'].astype('i8')
    assert abs(float(z['p'].item())-.01)<1e-7
   r=np.empty((len(t),4),'<i4');r[:,0]=t;r[:,1]=j;r[:,2]=b;r[:,3]=a;pieces.append(r)
  v=np.vstack(pieces);v=v[v[:,0].argsort(kind='stable')];v.tofile(target);assert sha(target)==row['d']
 (W/'jobs.txt').write_text(''.join(','.join(r)+'\n' for r in csv.reader((X/'cache/jobs.txt').open()) if int(r[1])&15))
 import polars as pl
 a=pl.read_parquet(G/'results/proposals_frozen.parquet')
 (W/'neural.txt').write_text('\n'.join(map(str,sorted(set(map(int,a.filter(pl.col('expert')!='Core')['uid'].to_list()))))))
 log('tapes');print('OK 123 days')
if __name__=='__main__':main()
