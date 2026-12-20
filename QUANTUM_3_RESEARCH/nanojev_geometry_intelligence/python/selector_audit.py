import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
import pandas as pd
from statistical_validation import blocks
room()
methods=['constant','ridge','tree3','logit','encoder_ridge']
p=pd.read_parquet(O/'simple_predictions.parquet')
fits=pd.read_csv(O/'simple_calibration.csv')
archive={k:pd.read_csv(W/(k+'.csv')).sort_values('uid') for k in methods}
compare=[]
for mode in ['linear','regularized']:
 for method in methods:
  a=archive[method]
  pred=p[p.method==method].merge(fits[(fits.method==method)&(fits.calibration==mode)][['geometry','intercept','slope']],on='geometry',validate='m:1')
  pred['value']=pred.intercept+pred.slope*pred.raw
  if mode=='regularized':
   assert np.allclose(pred.forecast,pred.value)
   pred['value']=pred.forecast
  ranks=pred[pred.allowed&(pred.value>0)].sort_values(['uid','value','geometry'],ascending=[True,False,True]).drop_duplicates('uid')
  use=a[['uid','request']].merge(ranks[['uid','geometry','value','delta_R']],on='uid',how='left').fillna({'geometry':'G0_T0','value':0,'delta_R':0})
  if mode=='regularized':assert np.allclose(use.delta_R,a.delta_R)
  compare.append(use.assign(calibrator=mode,estimator=method))
b=pd.concat(compare,ignore_index=True)
b.to_csv(O/'selector_choices.csv',index=False)
b['nonbaseline']=b.geometry!='G0_T0'
s=b.groupby(['calibrator','estimator']).agg(n=('uid','size'),selected=('nonbaseline','sum'),R=('delta_R','sum'),average=('delta_R','mean'))
s.to_csv(O/'selector_frequency.csv')
r=b[b.calibrator=='regularized'].pivot(index=['uid','request'],columns='estimator',values='delta_R')
a=r.reset_index().set_index('request')[methods]
agg=a.groupby(a.index//D).sum()
rows=[dict(challenger='encoder_ridge',reference=k,n=len(r),net_difference_R=float((a.encoder_ridge-a[k]).sum()),same_return=int((a.encoder_ridge==a[k]).sum())) for k in methods[:-1]]
blocks((agg.encoder_ridge.to_numpy()[:,None]-agg[methods[:-1]].to_numpy()),agg.index.to_numpy(),rows)
for row in rows:row['scope']='supplementary_descriptive_not_for_selection'
pd.DataFrame(rows).to_csv(O/'encoder_vs_simple.csv',index=False)
print(rows[0])
stat('secondary_control')
