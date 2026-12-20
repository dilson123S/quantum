import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
import pandas as pd
def blocks(matrix,key,rows):
 rng=np.random.default_rng(4711)
 n=matrix.shape[0]
 for name,ids in [('day',key),('week',(key+3)//7)]:
  if name=='week':
   v=np.array([matrix[ids==k].sum(axis=0) for k in np.unique(ids)])
  else:v=matrix
  sz=len(v)
  draw=rng.multinomial(sz,np.full(sz,1/sz),size=10000)
  totals=draw@v
  low,high=np.quantile(totals,[.025,.975],axis=0);original=v.sum(axis=0)
  p=(1+(np.abs(totals-original)>=np.abs(original)-1e-10).sum(axis=0))/10001
  for ix,r in enumerate(rows):r.update({name+'_lo':low[ix],name+'_hi':high[ix],name+'_p':p[ix],name+'_blocks':sz,name+'_active':int((np.abs(v[:,ix])>1e-7).sum()),name+'_minus_best':original[ix]-v[:,ix].max()})
def run():
 room()
 q=pd.read_parquet(W/'cash.parquet')
 records=[];sessions=np.loadtxt(X/'cache/days.txt',dtype='i8')
 keys=['model','profile','config']
 for f,tag in [(0,'all'),(20635,'July_Aug'),(20666,'Aug')]:
  a=q[(q.day>=f)&(q.model!='Core')&~q.config.str.startswith('G0_T0-')]
  index=np.union1d(sessions[sessions>=f],a.day)
  mat=a.pivot_table(index='day',columns=keys,values='delta',aggfunc='sum',fill_value=0).reindex(index=index,fill_value=0)
  rows=[dict(zip(keys,k),period=tag,delta=mat[k].sum(),unit='USD') for k in mat.columns]
  blocks(mat.values,index,rows)
  records.extend(rows)
 gate=load(O/'gate.json')
 refs=[]
 for r in gate['decisions']:
  d=pd.read_csv(W/(r['model']+'.csv'))
  refs.append(d.groupby(d.request//D).delta_R.sum().rename(r['model']))
 a=pd.concat(refs,axis=1).fillna(0)
 rows=[dict(model=k,profile='simple',config='P1',period='Aug',unit='individual_R',delta=a[k].sum()) for k in a]
 blocks(a.values,a.index.to_numpy(),rows)
 records.extend(rows)
 for b in ['day','week']:
  for period in ['all','July_Aug','Aug']:
   a=sorted((r for r in records if r['period']==period),key=lambda r:r[b+'_p'])
   assert len(a)<=545
   p=0
   for ix,r in enumerate(a):
    p=max(p,min(1,(545-ix)*r[b+'_p']));r[b+'_holm']=p
 pd.DataFrame(records).to_csv(O/'statistical_results.csv',index=False)
 print('comparisons',len(records),'Holm positives',sum(r['week_holm']<.05 and r['day_holm']<.05 and r['delta']>0 for r in records))
 stat('stats')
if __name__=='__main__':run()
