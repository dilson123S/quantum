"""Fit selection, calibration and independent time blocks for directional research."""
import hashlib
import json
import math
import platform
import warnings
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import (RandomForestClassifier, GradientBoostingClassifier,
    HistGradientBoostingClassifier, HistGradientBoostingRegressor)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (roc_auc_score, balanced_accuracy_score, precision_recall_fscore_support,
                            matthews_corrcoef, log_loss, mean_pinball_loss)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from .entry_direction import HORIZONS, SEED
from .direction_study import OUT, M
from .feed import CRYPTOS
from . import entry_direction

CLASSES=np.array([-1,0,1])
FOLDS=(('2026-11-10','2026-11-14','2026-11-17','2026-11-23'),
       ('2026-11-24','2026-11-29','2026-12-02','2026-12-10'))


def epoch(v):return int(pd.Timestamp(v,tz='UTC').timestamp()*1000)


def masks(data, dates):
    a,b,c,d=map(epoch,dates);x=data.bound;embargo=125*M
    return [x<a-embargo,(x>=a)&(x<b-embargo),(x>=b)&(x<c-embargo),(x>=c)&(x<d-embargo)]


def transform(probs,temp):
    p=np.maximum(probs,1e-10)**(1/temp)
    return p/p.sum(axis=1,keepdims=True)


def score(y,p,days=None):
    p=np.asarray(p,dtype=float)
    p=p/p.sum(axis=1,keepdims=True)
    pred=CLASSES[np.argmax(p,axis=1)]
    auc=lambda y,p:float(roc_auc_score(y,p)) if len(np.unique(y))==2 else None
    nz=y!=0
    pr,re,_,_=precision_recall_fscore_support(y,pred,labels=CLASSES,zero_division=0)
    cals=[]
    for i in (0,2):
        bins=np.minimum((p[:,i]*5).astype(int),4)
        for k in np.unique(bins):
            mask=bins==k;cals.append([int(CLASSES[i]),int(k),int(mask.sum()),float(p[mask,i].mean()),float((y[mask]==CLASSES[i]).mean())])
    result=dict(n=len(y),auc_direction=auc(y[nz]>0,(p[:,2]-p[:,0])[nz]),auc_up=auc(y==1,p[:,2]),
        balanced=balanced_accuracy_score(y,pred),mcc=matthews_corrcoef(y,pred),brier=np.mean(np.sum((p-(y[:,None]==CLASSES))**2,axis=1)),
        log_loss=log_loss(y,p,labels=CLASSES),precision=pr.tolist(),recall=re.tolist(),calibration=cals)
    if days is not None:
        rng=np.random.default_rng(SEED);u=np.unique(days);samples=[]
        for _ in range(200):
            take=np.concatenate([np.flatnonzero(days==k) for k in rng.choice(u,len(u),replace=True)])
            sample=nz[take];val=auc(y[take][sample]>0,(p[:,2]-p[:,0])[take][sample])
            if val is not None:samples.append(val)
        result.update(day_blocks=len(u),day_bootstrap_95=np.quantile(samples,[.025,.975]).tolist() if samples else None)
    return result


def make_model(name):
    if name=='logistic':return make_pipeline(SimpleImputer(keep_empty_features=True),StandardScaler(),LogisticRegression(C=.05,max_iter=250))
    if name=='hist':return HistGradientBoostingClassifier(max_iter=32,max_leaf_nodes=9,l2_regularization=4,early_stopping=False,random_state=SEED)
    if name=='xgb':
        from xgboost import XGBClassifier
        return XGBClassifier(n_estimators=32,max_depth=2,learning_rate=.09,n_jobs=2,random_state=SEED)
    if name=='forest':return make_pipeline(SimpleImputer(keep_empty_features=True),
        RandomForestClassifier(n_estimators=32,max_depth=5,min_samples_leaf=40,n_jobs=2,random_state=SEED))
    return make_pipeline(SimpleImputer(keep_empty_features=True),GradientBoostingClassifier(n_estimators=20,max_depth=2,
        max_features='sqrt',min_samples_leaf=35,random_state=SEED))


def groups(cols):
    return {k:[c for c in cols if match(c)] for k,match in {
        'structure':lambda c:c in ('state','hh','hl','struct_age','pivot_hi','pivot_lo','bos','choch','bos_atr','break_run','reclaim','rejection','failed','depth_up','depth_down','range_pos'),
        'cross':lambda c:c.startswith('cross_'),'micro':lambda c:c.startswith('micro_'),
        'multitime':lambda c:c.startswith(('t1_','t15_','t30_','t60_','t240_')),
        'phase':lambda c:c=='phase' or c.endswith('_phase')}.items()}


def fit():
    F=pd.read_pickle(OUT/'features.pkl');Y=pd.read_pickle(OUT/'labels.pkl')
    F=F[F.bound%(15*M)==0].copy()
    cols=[c for c in F if c not in ('symbol','bound','atr','er1')]
    family=groups(cols);names=('logistic','hist','forest','boost','xgb')
    results=[];predictions=[];ablations=[];aux=[];bundle={'columns':cols,'models':{},'aux':{},'groups':family}
    for fold,dates in enumerate(FOLDS):
        for h in HORIZONS:
            d=F.merge(Y[Y.h==h],on=['symbol','bound'],validate='one_to_one').sort_values(['bound','symbol']).reset_index(drop=True)
            train,sel,cal,test=masks(d,dates);X=d[cols];y=d.direction
            ti=np.flatnonzero(train); si=np.flatnonzero(sel); ci=np.flatnonzero(cal);vi=np.flatnonzero(test)
            spans={k:{'n':len(ix),'day_blocks':int((d.bound.iloc[ix]//86400000).nunique()),
                      'nonoverlap_2h_clusters':int((d.bound.iloc[ix]//7200000).nunique())} for k,ix in zip(('train','selection','calibration','test'),(ti,si,ci,vi))}
            fits={};ranking={}
            for name in names:
                model=make_model(name);model.fit(X.iloc[ti],y.iloc[ti]+int(name=='xgb'))
                p=model.predict_proba(X.iloc[si]);signal=p.argmax(axis=1)
                estimated=np.select([signal==0,signal==2],[d.short_net.iloc[si],d.long_net.iloc[si]],default=0)
                # Minimize the proper probability score; break close scores by economic value.
                ranking[name]=(round(float(log_loss(y.iloc[si],p)),2),-float(np.mean(estimated)))
                fits[name]=model
            name=min(ranking,key=ranking.get);model=fits[name]
            pc=model.predict_proba(X.iloc[ci])
            temp=min((.75,1.,1.25,1.5,2.),key=lambda v:log_loss(y.iloc[ci],transform(pc,v)))
            p=transform(model.predict_proba(X.iloc[vi]),temp);yy=y.iloc[vi].to_numpy();days=d.bound.iloc[vi].to_numpy()//86400000
            row=dict(fold=fold,h=h,name=name,temp=temp,spans=spans,ranking=ranking,score=score(yy,p,days),by_phase={},
                     other_oos={n:score(yy,m.predict_proba(X.iloc[vi])) for n,m in fits.items() if n!=name})
            for phase in sorted(d.phase.iloc[vi].unique()):
                mask=d.phase.iloc[vi].to_numpy()==phase
                if mask.sum()>=20:row['by_phase'][str(phase)]=score(yy[mask],p[mask])
            # Baselines learn class frequencies from training only, conditional on a simple sign.
            rng=np.random.default_rng(SEED)
            for label,sg in [('random',rng.choice([-1,1],len(d))),('last',np.sign(d.v1)),
                             ('immediate',np.sign(d.v3)),('H4',np.sign(d.t240_v3))]:
                sg=np.asarray(sg);base=np.tile((np.bincount(y.iloc[ti]+1,minlength=3)+1)/(len(ti)+3),(len(vi),1))
                for v in (-1,0,1):
                    z=y.iloc[ti[sg[ti]==v]]
                    if len(z):base[sg[vi]==v]=(np.bincount(z+1,minlength=3)+1)/(len(z)+3)
                row.setdefault('controls',{})[label]=score(yy,base)
            results.append(row)
            out=d.iloc[vi][['symbol','bound','direction','return_mid','long_net','short_net','phase']].copy()
            out['h']=h;out['fold']=fold;out[['down','neutral','up']]=p;predictions.append(out)
            if fold==1:bundle['models'][h]=(name,model,temp)
            if h==30:
                for group,removed in family.items():
                    kept=[c for c in cols if c not in removed]
                    variations=[('full',cols),('minus_'+group,kept)] if group=='structure' else [('minus_'+group,kept)]
                    for variant,cc in variations:
                        m=make_model('logistic').fit(X.iloc[ti][cc],y.iloc[ti]);p0=m.predict_proba(X.iloc[vi][cc])
                        ablations.append(dict(fold=fold,variant=variant,**score(yy,p0)))
                for target in ('mfe_up','mae_up','sec_1','sec_-1','barrier_0.25','barrier_0.5','barrier_1.0'):
                    valid=d[target].notna();ix=np.flatnonzero(train&valid);vx=np.flatnonzero(test&valid)
                    if target.startswith('barrier'):
                        m=make_model('hist').fit(X.iloc[ix],d[target].iloc[ix])
                        probs=np.zeros((len(vx),len(CLASSES)))
                        probs[:,np.asarray(m.classes_,dtype=int)+1]=m.predict_proba(X.iloc[vx])
                        metric=score(d[target].iloc[vx].to_numpy(),probs)
                    else:
                        m=HistGradientBoostingRegressor(loss='quantile',quantile=.5,max_iter=35,max_leaf_nodes=8,
                            early_stopping=False,random_state=SEED).fit(X.iloc[ix],d[target].iloc[ix])
                        metric={'median_pinball':mean_pinball_loss(d[target].iloc[vx],m.predict(X.iloc[vx]),alpha=.5),'n':len(vx)}
                    if fold==1:bundle['aux'][target]=m
                    aux.append(dict(fold=fold,target=target,metrics=metric))
                # Causal state labels one 15-minute step ahead (not a trade label).
                future=F[['bound','symbol','phase']].copy();future.bound-=15*M
                phases=d.merge(future.rename(columns={'phase':'next_phase'}),on=['bound','symbol'])
                tr,_,_,te=masks(phases,dates);m=make_model('hist').fit(phases.loc[tr,cols],phases.loc[tr,'next_phase'])
                labels=m.classes_;known=te&phases.next_phase.isin(labels)
                aux.append(dict(fold=fold,target='phase_plus_15',coverage=int(known.sum()),n=int(te.sum()),
                                log_loss=log_loss(phases.loc[known,'next_phase'],m.predict_proba(phases.loc[known,cols]),labels=labels)))
                if fold==1:bundle['aux']['phase_plus_15']=m
            print('fold',fold,'h',h,name,round(row['score']['auc_direction'],3),flush=True)
            (OUT/'scores.json').write_text(json.dumps(results,indent=1))
    pd.concat(predictions).to_pickle(OUT/'oos.pkl')
    (OUT/'ablations.json').write_text(json.dumps(ablations,indent=1))
    (OUT/'aux.json').write_text(json.dumps(aux,indent=1))
    joblib.dump(bundle,OUT/'direction.joblib',compress=3)
    (OUT/'manifest.json').write_text(json.dumps(dict(seed=SEED,python=platform.python_version(),sklearn=sklearn.__version__,
        splits=FOLDS,forecast_delay_min=3,authority='advisory',files={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [OUT/'direction.joblib',OUT/'features.pkl',OUT/'labels.pkl',OUT/'natural.pkl',OUT/'specs.json',__import__('pathlib').Path(__file__),__import__('pathlib').Path(entry_direction.__file__)]}),indent=2))


if __name__=='__main__':
    with threadpool_limits(limits=2):fit()

