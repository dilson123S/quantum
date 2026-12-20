"""Conditional discrimination, paired attribution and decision-matched diagnostics."""
import numpy as np
import pandas as pd
from .scenario_model import OUT,KEY,epoch,M,FOLDS,XCOL,CLASSES,HS,pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from threadpoolctl import threadpool_limits
from .alpha_fit import book
def run():
    m=pd.read_pickle(OUT/'market.pkl');l=pd.read_pickle(OUT/'labels.pkl').merge(m,on=KEY)
    rows=[]
    for f,(a,b,c) in enumerate(FOLDS):
        a,b,c=map(epoch,(a,b,c))
        for h in HS:
            z=l[l.h==h];tr=z[z.bound<a-125*M];te=z[z.bound.between(b,c-125*M)].copy()
            mod=pipeline(LogisticRegression(C=.15,max_iter=250)).fit(tr[XCOL],tr.scenario)
            prob=mod.predict_proba(te[XCOL])
            for k,mask in [('failed_break',te.breakout),('late_exhaust',te.stage>=4)]:
                y=te.loc[mask,'scenario'].eq(k);p=prob[mask,list(mod.classes_).index(k)]
                rows.append(dict(fold=f,h=h,scenario=k,n=len(y),positive=y.sum(),conditional_auc=roc_auc_score(y,p) if y.nunique()==2 else None))
    pd.DataFrame(rows).to_csv(OUT/'conditional_skill.csv',index=False)
    pred=pd.read_pickle(OUT/'predictions.pkl')
    picks=pd.read_csv(OUT/'picks.csv').query("universe=='hourly'")
    rows=[]
    for fold,g in picks.groupby('fold'):
        z=pred[pred.fold==fold].set_index(KEY+['arm'])
        a=g[g.policy=='A'].set_index('bound')
        for name in ('H','I','J'):
            joint=g[g.policy==name].set_index('bound')
            ids=a.index.intersection(joint.index);sets={k:[] for k in ('A','instrument','direction','timing')};by={}
            for b in sorted(ids):
                x=a.loc[b];y=joint.loc[b]
                keys=[(b,x.symbol,x.side,'immediate'),(b,y.symbol,x.side,'immediate'),(b,y.symbol,y.side,'immediate'),(b,y.symbol,y.side,y.arm)]
                if any(k not in z.index for k in keys):continue
                for k,ix in zip(sets,keys):sets[k].append(ix)
                by[b]=keys
            prev=0
            for k,ix in sets.items():
                w=z.loc[ix].reset_index();v=book(w[w.filled].sort_values('bound'));total=v.sum()
                rows.append(dict(fold=fold,policy=name,change=k,shared=len(ix),fills=len(v),net=total,increment=total-prev if k!='A' else None))
                prev=total
    pd.DataFrame(rows).to_csv(OUT/'decomposition.csv',index=False)
if __name__=='__main__':
    with threadpool_limits(limits=1):run()
