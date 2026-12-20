from common import *
import numpy as np,pandas as pd
from validation.bootstrap import *
def holm(values):
 p=np.array(values);order=np.argsort(p);out=np.ones(len(p))
 out[order]=np.minimum(1,np.maximum.accumulate(p[order]*np.arange(len(p),0,-1)))
 return out
def tests(t):
 weeks=blocks();W=weights(len(weeks));tests=[];panel={}
 for sym in I:
  for k,arms in ARMS.items():
   z=t[(t.strategy==k)&(t.instrument==sym)&(t.period!='S')&t.complete&(t.scenario=='base')]
   for a in arms:
    r=z[z.arm==a];cash,num=bundle(r,weeks)
    h=dict(instrument=sym,strategy=k,arm=a)
    tests.append(dict(**h,comparison='mean_R',**estimate(cash,num,W)))
    if a=='base':
     base=cash;bn=num
     panel[sym+' '+k]=cash
    else:
     v=estimate(base-cash,np.ones(len(weeks)),W)
     if not num.sum() or not bn.sum():v['p']=1.
     v.update(active_blocks=int(((bn+num)>0).sum()),kish=(bn+num).sum()**2/max(1.,(bn+num)@(bn+num)))
     tests.append(dict(**h,comparison='base_minus_control_R_week',**v))
 df=pd.DataFrame(tests)
 require(len(df)==100 and len(W)==10000,'familia')
 df['holm']=holm(df.p)
 df.to_csv(OUT/'statistical_results.csv',index=False)
 x=pd.DataFrame(panel,index=[date(d) for d in weeks])
 x.to_csv(OUT/'week_panel.csv')
 x.corr().to_csv(OUT/'weekly_correlation.csv')
 return df
