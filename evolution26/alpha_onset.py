"""Small-group transfer and onset predictions. All shrinkage and medians fitted before test."""
import numpy as np
import pandas as pd
from scipy.special import expit,logit
from sklearn.metrics import brier_score_loss
from sklearn.dummy import DummyRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from .alpha_fit import epoch,auc
from .alpha_discovery import OUT,COLS,M,NAMES
def run():
    d=pd.read_pickle(OUT/'market.pkl');l=pd.read_pickle(OUT/'barriers.pkl')
    key=['bound','symbol','side']
    o=l[(l.h==1)&(l.status=='covered')][key+['direction','net0.25','mae','first_sec']].copy()
    d=d.merge(o,on=key)
    rows=[];early=[]
    for fold,(a,b,c) in enumerate([('2026-10-23','2026-10-28','2026-11-05'),('2026-11-12','2026-11-18','2026-12-02')]):
        a,b,c=map(epoch,(a,b,c))
        for name in NAMES:
            g=d[d[name]].copy();tr=g[g.bound<a-125*M];ca=g[g.bound.between(a,b-125*M)];te=g[g.bound.between(b,c-125*M)]
            for label in ['direction','net0.25']:
                y=lambda f: (f[label]==1).astype(int)
                if len(te)<10 or y(tr).nunique()<2 or y(ca).nunique()<2:continue
                m=make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression(C=.1,max_iter=250)).fit(tr[COLS],y(tr))
                calibrator=LogisticRegression(C=.3).fit(m.decision_function(ca[COLS]).reshape(-1,1),y(ca))
                prob=lambda f:calibrator.predict_proba(m.decision_function(f[COLS]).reshape(-1,1))[:,1]
                pp=prob(te);pred=pp.copy()
                for sym,v in ca.groupby('symbol'):
                    mask=(te.symbol==sym).values
                    correction=(v[label].eq(1).sum()-prob(v).sum())/(len(v)+60)
                    pred[mask]=np.clip(pp[mask]+correction,.001,.999)
                rows.append(dict(fold=fold,family=name,target=label,n=len(te),auc=auc(y(te),pp),brier=brier_score_loss(y(te),pp),
                    pooled_local_brier=brier_score_loss(y(te),pred),average=pp.mean(),observed=y(te).mean()))
            for target in ('first_sec','mae'):
                train=tr.dropna(subset=[target]);test=te.dropna(subset=[target])
                if len(train)<60 or len(test)<20:continue
                reg=make_pipeline(SimpleImputer(),StandardScaler(),Ridge(alpha=100)).fit(train[COLS],train[target])
                x=reg.predict(test[COLS])
                early.append(dict(fold=fold,family=name,target=target,n=len(test),covered=len(te),
                    mae=np.abs(x-test[target]).mean(),median_baseline=np.abs(train[target].median()-test[target]).mean()))
    pd.DataFrame(rows).to_csv(OUT/'onset_probability.csv',index=False);pd.DataFrame(early).to_csv(OUT/'onset_time.csv',index=False)
if __name__=='__main__':run()
