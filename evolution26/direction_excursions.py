"""Early quality and first barriers on both naturally proposed sides in units of the actual bracket risk."""
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor,HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score,brier_score_loss,mean_absolute_error
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits
from .direction_portfolio import OUT,tape_day,ranking_inputs
from .direction_models import FOLDS,masks
from .feed import DAY,connected
from .entry_direction import SEED
from .direction_study import M


def run():
    F=pd.read_pickle(OUT/'features.pkl');spec=json.loads((OUT/'specs.json').read_text())
    N=pd.concat([pd.read_pickle(OUT/n) for n in ('natural.pkl','candidate_paths.pkl')],ignore_index=True)
    N=N.query("scale==1 and lag==0")
    # A family or timeframe alias at the same side, quote and geometry is a single path.
    N=N[(N.bound%(30*M)==0)].drop_duplicates(['bound','symbol','side','risk']).merge(F,on=['symbol','bound','atr']).sort_values(['symbol','bound'])
    labels=[]
    with connected():
        for r in N.itertuples():
            sp=spec[r.symbol];t,b,a=tape_day(r.symbol,r.bound//DAY*DAY)
            start=r.bound+3*M;end=start+30*M;i,j=np.searchsorted(t,[start,end])
            if i>=len(t) or j>=len(t) or j<=i or t[i]-start>10000 or t[j]-end>10000 or np.diff(t[i:j+1]).max()>M:continue
            mark=(b if r.side>0 else a)[i:j+1];t=t[i:j+1]
            risk=r.risk/sp['trade_contract_size'];fee=r.entry*.00015+sp['point']
            move=(r.side*(mark-r.entry)-fee)/risk
            data={'idx':r.Index,'mfe_r':max(0,move.max()),'mae_r':max(0,-move.min())}
            ii=np.flatnonzero(move>0)
            data['wait_sec_capped']=float((t[ii[0]]-t[0])/1000) if len(ii) else 1800.
            data['immediate']=float(move[np.searchsorted(t,start+M,'right')-1]>0)
            for q in (.25,.5,1.):
                hit=np.flatnonzero(np.abs(move)>=q)
                data['upfirst_'+str(q)]=float(len(hit)>0 and move[hit[0]]>=q)
            labels.append(data)
    sample=N.join(pd.DataFrame(labels).set_index('idx'),how='inner')
    X=ranking_inputs(sample);out=[];bundle=dict(columns=list(X),models={})
    for fold,dates in enumerate(FOLDS):
        tr,_,ca,te=masks(sample,dates)
        for k in ('mfe_r','mae_r','wait_sec_capped','immediate','upfirst_0.25','upfirst_0.5','upfirst_1.0'):
            if k.startswith('upfirst') or k=='immediate':
                model=HistGradientBoostingClassifier(max_iter=30,max_leaf_nodes=8,l2_regularization=5,early_stopping=False,random_state=SEED).fit(X[tr],sample.loc[tr,k])
                logit=model.decision_function(X[ca]).reshape(-1,1)
                cal=LogisticRegression(C=.1).fit(logit,sample.loc[ca,k])
                p=cal.predict_proba(model.decision_function(X[te]).reshape(-1,1))[:,1]
                y=sample.loc[te,k]
                metrics=dict(auc=roc_auc_score(y,p),brier=brier_score_loss(y,p),mean_prediction=p.mean(),observed=y.mean())
            else:
                model=HistGradientBoostingRegressor(max_iter=30,max_leaf_nodes=8,l2_regularization=5,early_stopping=False,random_state=SEED).fit(X[tr],sample.loc[tr,k])
                cal=None;p=model.predict(X[te]);y=sample.loc[te,k]
                metrics=dict(mae=mean_absolute_error(y,p),mean_prediction=p.mean(),observed=y.mean())
            out.append(dict(fold=fold,target=k,n_train=int(tr.sum()),n_test=int(te.sum()),day_blocks=int((sample.bound[te]//DAY).nunique()),**metrics))
            if fold==1:bundle['models'][k]=(model,cal)
    joblib.dump(bundle,OUT/'risk_path.joblib',compress=3)
    (OUT/'barreras_R.json').write_text(json.dumps(out,indent=1))
    print(out[-1])


if __name__=='__main__':
    with threadpool_limits(limits=2):run()

