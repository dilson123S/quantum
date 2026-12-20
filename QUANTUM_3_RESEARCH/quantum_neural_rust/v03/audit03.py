import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
def run():
 from competence import disjoint
 h=pd.read_csv(R/'competence_history.csv')
 h=h[h.model!='Core']
 c=pd.read_parquet(R/'matured_experiences.parquet',filters=[('model','=','Core')])
 sel=pd.read_csv(R/'expert_selection.csv')
 days=sel.groupby('fold').day_i.unique()
 records=[]
 for (f,j,u),g in c.groupby(['fold','sym','side']):
  for t in sorted(days[f]):
   eligible=g[g.mature_ms<(t+1)*DAY].sort_values('mature_ms')
   for label,p in [('last50',eligible.tail(50)),('sessions20',eligible[eligible.day_i.isin(sorted([q for q in days[f] if q<=t])[-20:])])]:
    if not len(p):continue
    mass=p.realized.abs().groupby(p.day_i).sum()
    records.append(dict(fold=f,sym=j,model='Core',side=u,day_i=t,window=label,n=len(p),days=p.day_i.nunique(),asof=int((t+1)*DAY),blocks60=disjoint(p.request.to_numpy()),last=int(p.mature_ms.max()),mean=p.realized.mean(),sd=p.realized.std(),cost=p.execution_cost.mean(),abs_day_share=mass.max()/mass.sum(),state='unknown_no_comparable_EV'))
 csv('competence_history',pd.concat([h,pd.DataFrame(records)],ignore_index=True))
 # The earlier decimal rendering of UTC milliseconds could round up to the decision.
 q=sel[(sel.pair_last.astype('f8').map(lambda x:float(format(x,'.12g')))>=sel.request)]
 csv('timestamp_precision',q.assign(lead_ms=q.request-q.pair_last)[[oid,'request','pair_last','lead_ms']])
 assert (q.pair_last<q.request).all()
 v=pd.read_parquet(R/'matured_experiences.parquet',filters=[('model','=','V1')])
 for (f,j),g in sel.groupby(['fold','sym']):
  t=g.request.to_numpy();u=v[(v.fold==f)&(v.sym==j)].paired_ms.dropna().sort_values().to_numpy()
  i=u.searchsorted(t,side='left')
  assert np.array_equal(np.r_[0,u][i],g.pair_last)
 # Transition test at the exact last decision before a natural end-of-fold reset.
 assert sel.groupby(['sym','fold']).first().pair_last.eq(0).all()
 r=pd.read_parquet(R/'expert_predictions.parquet',columns=['model','request'])
 print('PASS paired maturity independently reconstructed on all',len(sel),'decisions',len(q),'format artefacts',len(r),'prediction-side rows')
 print('Core',len(c),'V1 matured sides',len(v))
 print('Archived inputs check',sha(V/'protocol.json'))
if __name__=='__main__':run()
