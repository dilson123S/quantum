"""One pre-specified chronological fit per fold; the final artifact is advisory."""
import hashlib,json
from functools import lru_cache
import joblib
import numpy as np
import pandas as pd
from scipy.special import softmax
from scipy.optimize import minimize_scalar
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.metrics import roc_auc_score
from threadpoolctl import threadpool_limits
from .scenario_study import OUT,XCOL,KEY,CLASSES,HS,ARMS,FOLDS,epoch,M,DAY,SPEC
from .alpha_fit import book

YCOL=['direction','mfe','mae','tp','pay','seconds','net_r']
def pipeline(model):
    return make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),model)

def cost_features(x):
    return x.assign(room_after_cost=x.room.clip(0,5)-x.spread_r,
                    spread_at_obstacle=x.spread_r/(.25+x.room.clip(0,5)))

def admissible(row,arm):
    if not row['family']:return False
    if arm=='better':return (row['room'] or 0)>0 and ((row['depth'] or 0)>.3 or row['stage']>=4)
    return True

def train():
    market=pd.read_pickle(OUT/'market.pkl');labels=pd.read_pickle(OUT/'labels.pkl');paths=pd.read_pickle(OUT/'paths.pkl')
    labels=labels.merge(market,on=KEY,validate='many_to_one')
    paths=paths.merge(market,on=KEY,validate='many_to_one');paths['realized']=paths.net.div(paths.unit).fillna(0)
    metrics=[];preds=[]
    for fold,(a,b,c) in enumerate(FOLDS):
        a,b,c=map(epoch,(a,b,c));models={};actions={}
        for h in HS:
            u=labels[labels.h==h];tr=u[u.bound<a-125*M];ca=u[u.bound.between(a,b-125*M)];te=u[u.bound.between(b,c-125*M)].copy()
            model=pipeline(LogisticRegression(C=.15,max_iter=250)).fit(tr[XCOL],tr.scenario)
            classes=list(model.classes_);logs=np.log(np.maximum(model.predict_proba(ca[XCOL]),1e-12))
            y=np.array([classes.index(k) for k in ca.scenario])
            temp=minimize_scalar(lambda t:-np.log(softmax(logs/t,axis=1)[np.arange(len(y)),y]).mean(),bounds=(.5,5),method='bounded').x
            prob=softmax(np.log(np.maximum(model.predict_proba(te[XCOL]),1e-12))/temp,axis=1)
            rates={};prior=tr.scenario.value_counts(normalize=True)
            for j,k in enumerate(classes):
                group=tr[tr.scenario==k]
                rates[k]=dict(n=len(group),**{col:float(group[col].mean()) if group[col].notna().any() else None for col in YCOL},
                              sd=float(group.net_r.std()))
                truth=te.scenario.eq(k).astype(float).to_numpy();pr=prob[:,j]
                bins=np.minimum((pr*10).astype(int),9)
                ece=sum((bins==i).mean()*abs(truth[bins==i].mean()-pr[bins==i].mean()) for i in set(bins))
                metrics.append(dict(fold=fold,h=h,scenario=k,n=len(te),positives=int(truth.sum()),p=pr.mean(),observed=truth.mean(),
                    brier=np.mean((pr-truth)**2),base_brier=np.mean((prior[k]-truth)**2),ece=ece,auc=roc_auc_score(truth,pr) if len(set(truth))>1 else None))
            models[h]=(model,float(temp),rates)
            if h==30:
                te['H']=sum(prob[:,j]*rates[k]['net_r'] for j,k in enumerate(classes))
                te['p_favorable']=sum(prob[:,j] for j,k in enumerate(classes) if k in ('continuation','dip_resume'))
                baseline=te[KEY+['H','p_favorable']]
        for arm in ARMS:
            u=paths[(paths.arm==arm)&paths.family.notna()].copy()
            if arm=='better':u=u[(u.room>0)&((u.depth>.3)|(u.stage>=4))]
            # Gross proxy adds back one explicit entry cost reserve; J subtracts the
            # same reserve times predicted fill probability, once, in identical R units.
            tr=u[u.bound<a-125*M];ca=u[u.bound.between(a,b-125*M)];te=u[u.bound.between(b,c-125*M)].copy()
            ms=[]
            for target in (tr.realized,tr.realized+tr.spread_r*tr.filled,tr.filled.astype(float)):
                ms.append(pipeline(Ridge(alpha=150)).fit(tr[XCOL] if not ms else cost_features(tr[XCOL]),target))
            adj=float((ca.realized-ms[0].predict(ca[XCOL])).mean())
            def jscore(d):
                return ms[1].predict(cost_features(d[XCOL]))-np.clip(ms[2].predict(cost_features(d[XCOL])),0,1)*d.spread_r
            bias=float((ca.realized-jscore(ca)).mean())
            # Residual variation of the economic outcome, not a confidence interval of the mean.
            unc=float(np.quantile(abs(ca.realized-ms[0].predict(ca[XCOL])-adj),.75))
            actions[arm]=(ms,adj,bias,unc)
            te['I']=ms[0].predict(te[XCOL])+adj;te['J']=jscore(te)+bias;te['unc']=unc;te['fold']=fold
            preds.append(te.merge(baseline,on=KEY))
        if fold==1:
            artifact=(models,actions)
            joblib.dump(artifact,OUT/'scenario.joblib',compress=3)
            (OUT/'scenario.sha256').write_text(hashlib.sha256((OUT/'scenario.joblib').read_bytes()).hexdigest())
    pd.concat(preds,ignore_index=True).to_pickle(OUT/'predictions.pkl');pd.DataFrame(metrics).to_csv(OUT/'skill.csv',index=False)

@lru_cache(maxsize=1)
def frozen():
    ver=(OUT/'scenario.sha256').read_text().strip();path=OUT/'scenario.joblib'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=ver:raise ValueError('scenario hash')
    return ver,joblib.load(path)

def predict(data):
    ver,(models,actions)=frozen();x=pd.DataFrame(data)[XCOL].astype(float);results=[dict(version=ver,horizons={},actions={}) for _ in data]
    with threadpool_limits(limits=1):
        for h,(model,temp,rates) in models.items():
            probs=softmax(np.log(np.maximum(model.predict_proba(x),1e-12))/temp,axis=1)
            for r,p in zip(results,probs):
                classes=model.classes_;ev=sum(v*rates[k]['net_r'] for v,k in zip(p,classes))
                marg={col:sum(v*rates[k][col] for v,k in zip(p,classes)) for col in ('mfe','mae','tp','pay','direction')}
                if h!=5:
                    prev=r['horizons'][max(r['horizons'])]
                    for col in ('mfe','tp','pay'):marg[col]=max(marg[col],prev[col])
                    marg['mae']=min(marg['mae'],prev['mae'])
                time_weight=sum(v*rates[k]['pay'] for v,k in zip(p,classes))
                first=sum(v*rates[k]['pay']*(rates[k]['seconds'] or 0) for v,k in zip(p,classes))/time_weight if time_weight else None
                r['horizons'][h]=dict(seconds_if_profit=first,p=dict(zip(classes,p.tolist())),expected_r=ev,**marg,
                     sd_r=float(np.sqrt(sum(v*(rates[k]['sd']**2+(rates[k]['net_r']-ev)**2) for v,k in zip(p,classes)))))
        for arm,(ms,adj,bias,unc) in actions.items():
            i=ms[0].predict(x)+adj;j=ms[1].predict(cost_features(x))-np.clip(ms[2].predict(cost_features(x)),0,1)*x.spread_r.to_numpy()+bias
            for n,r in enumerate(results):
                if admissible(data[n],arm):r['actions'][arm]=dict(I=float(i[n]),J=float(j[n]),unc=unc)
    return results

if __name__=='__main__':
    with threadpool_limits(limits=1):train()
