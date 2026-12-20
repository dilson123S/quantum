"""Paired, chronological research on the existing frozen continuation experiments."""
import hashlib
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits
from .quote_microstructure import OUT,PREVIOUS,measurements
from .continuation_precision import DIR,LOC,M,DAY,FOLDS,epoch,PREV
from .direction_portfolio import tape_day
from .scenario_model import pipeline
from .alpha_fit import book

TARGETS=['dir1','dir3','dir5','dir15','dir30','dir60','q25','q50','pay','persist15','mfe','mae1','tp','net_r']
CONT=['mfe','mae1','net_r']


def dataset():
    z=pd.read_pickle(PREVIOUS/'trials.pkl')
    rows=[]
    for (sym,day),g in z.groupby(['symbol',z.bound//DAY*DAY]):
        t,b,a=tape_day(sym,int(day))
        for r in g.itertuples():
            x=measurements(t,b,a,r.bound,r.side)
            if r.filled:
                i=t.searchsorted(r.entry_ms)
                for h in (30,60):
                    j=t.searchsorted(r.entry_ms+h*M)
                    if j<len(t) and t[j]-r.entry_ms-h*M<=10000:
                        x['dir'+str(h)]=int(r.side*(b[j]+a[j]-b[i]-a[i])>0)
                if np.isfinite([r.dir3,r.dir5,r.dir15]).all():
                    x['persist15']=int(bool(r.dir3 and r.dir5 and r.dir15))
            rows.append(dict(idx=r.Index,**x))
    return z.join(pd.DataFrame(rows).set_index('idx'))


def run():
    OUT.mkdir(exist_ok=True)
    data=dataset()
    data.to_pickle(OUT/'sample.pkl')
    base=list(dict.fromkeys(DIR+LOC));micro=[k for k in data if k.startswith(tuple('q'+str(x)+'_' for x in (5,15,30,60,180,300)))]
    quality=[];books=[];paired=[];diagnosis=[];corr=[];random=[];scenarios=[]
    hist=pd.read_csv(PREVIOUS/'picks.csv');menus=pd.read_csv(PREV/'picks.csv').query("universe=='hourly'")
    labels=pd.read_pickle(PREV/'labels.pkl').query('h==30')
    for fold,(lo,mid,hi) in enumerate(FOLDS):
        lo,mid,hi=map(epoch,(lo,mid,hi));train=data[data.bound<lo-125*M];test=data[data.bound.between(mid,hi-125*M)].copy()
        train=train[train.original];test=test[test.original]
        bounds=menus[menus.fold==fold].bound.unique();picks=hist[hist.fold==fold]
        cc=train[base+micro].corr(method='spearman')
        for k in micro:
            v=cc.loc[k,base].dropna().abs()
            if len(v):corr.append(dict(fold=fold,feature=k,closest=v.idxmax(),rho_abs=v.max()))
        for model_name,cols in [('base',base),('M1',base+micro),('nonlinear',base+micro)]:
            fits={}
            for y in TARGETS:
                if model_name=='nonlinear' and y not in ['dir5','q25']:continue
                tr=train.dropna(subset=[y]);te=test.dropna(subset=[y])
                binary=y not in CONT
                if model_name=='nonlinear':
                    model=HistGradientBoostingClassifier(max_iter=45,max_leaf_nodes=5,min_samples_leaf=45,random_state=2711)
                else:model=pipeline(LogisticRegression(C=.03,max_iter=250) if binary else Ridge(alpha=300))
                model.fit(tr[cols],tr[y]);fits[y]=model
                predict=lambda s:model.predict_proba(s[cols])[:,1] if binary else model.predict(s[cols])
                if y=='q25':test[model_name]=predict(test)
                pred=predict(te)
                for s in ['ALL',*te.symbol.unique()]:
                    idx=np.ones(len(te),dtype=bool) if s=='ALL' else te.symbol.eq(s).values
                    yy=te.loc[idx,y];pp=pred[idx]
                    quality.append(dict(fold=fold,model=model_name,target=y,symbol=s,n=len(yy),auc=roc_auc_score(yy,pp) if binary and yy.nunique()>1 else None,
                            error=np.mean((pp-yy)**2) if binary else np.mean(abs(pp-yy)),pred=pp.mean(),observed=yy.mean()))
            if fold==1 and model_name=='M1':
                joblib.dump(dict(cols=cols,models=fits),OUT/'m1.joblib',compress=3)
        w=test[test.bound.isin(bounds)].sort_values(['bound','symbol'])
        chosen=w.loc[w.groupby('bound').M1.idxmax()]
        choices={'M1':chosen,'base':w.loc[w.groupby('bound').base.idxmax()],'nonlinear':w.loc[w.groupby('bound').nonlinear.idxmax()]}
        # Reuse actual reference legs only for comparisons requiring filled, matched positions.
        for name in ['A','B','D','F','K2']:
            actual=picks[picks.policy==name]
            g=actual[['bound','symbol','side','net']].merge(w,on=['bound','symbol','side'],suffixes=('_account',''))
            if name=='B':b_times=set(g.bound)
            choices[name]=g
        for name,g in choices.items():
            for mode in ['natural','same_B_time','same_B_time_symbol']:
                ref=choices['B']
                zz=g if mode=='natural' else g[g.bound.isin(b_times)] if mode=='same_B_time' else g.merge(ref[['bound','symbol','side']],on=['bound','symbol','side'])
                for stress in (1.,1.5,2.):
                    z=zz[zz.filled].copy().sort_values('bound')
                    if stress>1:
                        for k in ['entry','end','unit','net']:z[k]=z[k+str(stress)]
                    z=z.dropna(subset=['net']);v=book(z)
                    if name in ['A','B','D','F','K2'] and mode=='natural':
                        # Frozen references at all costs already include portfolio rejections and substitutions.
                        refbook=pd.read_csv(PREVIOUS/'books.csv').query("fold==@fold and policy==@name and mode=='natural' and stress==@stress").iloc[0]
                        fills,net,dd,pf=refbook[['fills','net','dd','pf']]
                    else:
                        cum=np.r_[0,v.cumsum()];fills,net,dd,pf=len(v),v.sum(),max(np.maximum.accumulate(cum)-cum),v[v>0].sum()/-v[v<0].sum() if (v<0).any() else np.nan
                    obs=z[z.bound.isin(v.index)]
                    books.append(dict(fold=fold,policy=name,mode=mode,stress=stress,fills=fills,net=net,dd=dd,pf=pf,dir15=obs.dir15.mean(),q25=obs.q25.mean(),expect_r=obs.net.div(obs.unit).mean()))
                    if mode=='natural' and stress==1:
                        paired.extend(dict(fold=fold,policy=name,bound=t,net=n) for t,n in v.items())
                        for win,h in obs.groupby(obs.net>0):
                            diagnosis.append(dict(fold=fold,policy=name,win=win,n=len(h),**h[['age','persistence','er8','distance','spread_r','room_r','dir1','dir15','q25','q60_move','q60_rate']].mean().to_dict()))
        rng=np.random.default_rng(2711)
        # Shuffle within simultaneous menus, retaining the same opportunities and one slot each.
        for i in range(200):
            perm=w.assign(j=rng.random(len(w)));g=w.loc[perm.groupby('bound').j.idxmax()]
            v=book(g[g.filled]);random.append(dict(fold=fold,seed=i,net=v.sum(),fills=len(v)))
        g=w.merge(labels[['bound','symbol','side','scenario']],on=['bound','symbol','side'])
        for (sc,side,agree),u in g.groupby(['scenario','side',g.q60_move.gt(0)]):
            scenarios.append(dict(fold=fold,scenario=sc,side=side,pressure_aligned=agree,n=len(u),**u[['dir5','persist15','q25','mae1','mfe','net_r']].mean().to_dict()))
    for name,x in [('quality',quality),('books',books),('legs',paired),('features',corr),('placebos',random),('B_profile',diagnosis),('scenarios',scenarios)]:pd.DataFrame(x).to_csv(OUT/(name+'.csv'),index=False)
    (OUT/'m1.sha256').write_text(hashlib.sha256((OUT/'m1.joblib').read_bytes()).hexdigest())

if __name__=='__main__':
    with threadpool_limits(limits=1):run()
