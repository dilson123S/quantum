"""Continuation-only causal features, fit and seal. Never imports order transport."""
import hashlib,json
from functools import lru_cache
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier,HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.metrics import brier_score_loss,mean_absolute_error
from threadpoolctl import threadpool_limits
from .alpha_discovery import OUT as PRIOR,ROOT,CRYPTOS,M,DAY,HS,dt
from .alpha_fit import epoch,auc
from .router import resample
from .entry_direction import structure
OUT=PRIOR.parent/'momentum_20261210'
KEY=['symbol','bound','side']

def features(raw):
    res={}
    rr=pd.concat({s:r.close.pct_change(fill_method=None) for s,r in raw.items()},axis=1)
    rr.index+=pd.Timedelta(minutes=5)
    for s,r in raw.items():
        b=resample(r,5);z=structure(b);c=b.close
        side=np.sign(c.diff(12));valid=(side*np.sign(c.diff(3))>0)&(b.index.to_series().diff()==pd.Timedelta(minutes=5))
        run=(~valid|side.ne(side.shift())).cumsum()
        f=pd.DataFrame(index=c.index)
        for k in (3,5,8,12,20):
            f[f'i{k}']=side*c.diff(k)/z.atr
            f[f'v{k}']=side*z[f'v{k}'];f[f'a{k}']=side*z[f'a{k}'];f[f'er{k}']=z[f'er{k}']
        f['ratio']=f.v3-f.v12
        f['age']=c.groupby(run).cumcount()
        f['distance']=side*(c-c.groupby(run).transform('first'))/z.atr
        f['start_velocity']=f.v3.groupby(run).transform('first')
        f['start_acc']=f.a3.groupby(run).transform('first')
        f['concentration']=c.diff().abs().rolling(12).max()/c.diff().abs().rolling(12).sum().replace(0,np.nan)
        f['persistence']=np.where(side>0,z.up_fraction,1-z.up_fraction)
        f['extensions']=(side*z.bos>0).groupby(run).cumsum()
        f['dips']=(side*c.diff()<0).groupby(run).cumsum()
        f['room']=np.where(side>0,z.pivot_hi,z.pivot_lo)
        f['mean_dist']=side*(c-c.rolling(20).mean())/z.atr
        f['wick']=np.where(side>0,z.upper,z.lower)
        f['range_expansion']=z.expansion;f['failed']=side*z.failed
        f['run']=side*z.close_run;f['slope']=side*z.slope;f['slope_change']=side*z.slope_change
        f['advanced_extremes']=np.where(side>0,z.hh_fraction,1-z.hl_fraction)
        f['stage']=np.select([~valid,(f.failed>0)&(f.a3<0),f.age<2,f.distance>2,f.ratio<0,f.a3>0],[0,6,1,4,5,2],default=3)
        f['location']=np.select([~valid,(f.room>=0)&(f.room<.5),f.distance>2,side*z.bos>0,side*c.diff()<0,f.age<2,z.er8<.25],[0,1,2,3,4,5,6],default=7)
        own=rr[s];btc=rr.BTCUSD
        f['relative']=side*(own.rolling(3).sum()-rr.mean(axis=1).rolling(3).sum())/own.rolling(24).std().replace(0,np.nan)
        f['beta']=own.rolling(48).cov(btc)/btc.rolling(48).var()
        f['residual']=side*(own-f.beta.shift()*btc)/own.rolling(24).std()
        f['correlation']=own.rolling(48).corr(btc)
        f['lead']=own.rolling(48).corr(btc.shift())-btc.rolling(48).corr(own.shift())
        f['relative_persistence']=side*(np.sign(own)-np.sign(rr.mean(axis=1))).rolling(8).mean()
        f['side']=side;f['valid']=valid;res[s]=f.replace([np.inf,-np.inf],np.nan)
    return res

def targets(d,h):
    q=d.copy()
    q['Ydir']=q.direction.astype(float)
    for x in (.25,.5,1.):
        q['reach'+str(x)]=(q.mfe>=x).astype(float)
        q['first'+str(x)]=q['net'+str(x)].eq(1).astype(float)
    q['tp']=q.reason.eq('TP').astype(float)
    q['exhaust']=((q.mfe>=.25)&(q.reason!='TP')&(q.net<=0)).astype(float)
    q['payback']=q.first_sec.notna().astype(float)
    q['seconds']=q.first_sec.fillna(h*60)
    q['net_r']=q.net/q.unit
    return q

def fit():
    OUT.mkdir(exist_ok=True)
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    fs=features(raw);frames=[]
    for s,f in fs.items():
        f=f[f.valid].drop(columns='valid').copy();f['bound']=f.index.as_unit('ms').asi8;f['symbol']=s;frames.append(f)
    X=pd.concat(frames,ignore_index=True);cols=[k for k in X if k not in KEY]+['spread_r']
    candidates=pd.read_pickle(PRIOR/'market.pkl').query('continuation').drop(columns=['net','reason','room','relative'],errors='ignore')
    keep=KEY+['spread_r','unit','entry','entry_ms','end','risk_price']
    data=X.merge(candidates[keep],on=KEY,validate='one_to_one')
    L=pd.read_pickle(PRIOR/'barriers.pkl');data=data.merge(L[L.status=='covered'],on=KEY)
    predictions=[];metrics=[];bundle={'cols':cols,'models':{}}
    for fold,(a,b,c) in enumerate([('2026-10-23','2026-10-28','2026-11-05'),('2026-11-12','2026-11-18','2026-12-02')]):
        a,b,c=map(epoch,(a,b,c))
        for h in HS:
            d=targets(data[data.h==h],h)
            tr=d[d.bound<a-125*M];ca=d[d.bound.between(a,b-125*M)];te=d[d.bound.between(b,c-125*M)].copy()
            for name in ('Ydir','first0.25','first0.5','first1.0','reach0.25','reach0.5','reach1.0','tp','exhaust','payback','seconds','net_r','mfe','mae'):
                binary=name not in ('seconds','net_r','mfe','mae')
                mode='binary' if binary else 'reg'
                if binary and (tr[name].nunique()<2 or ca[name].nunique()<2):
                    p=np.full(len(te),(tr[name].sum()+1)/(len(tr)+2));model=(float(p[0]),None)
                elif binary:
                    m=make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression(C=.08,max_iter=250)).fit(tr[cols],tr[name])
                    pl=LogisticRegression(C=.5).fit(m.decision_function(ca[cols]).reshape(-1,1),ca[name])
                    p=pl.predict_proba(m.decision_function(te[cols]).reshape(-1,1))[:,1];model=(m,pl)
                else:
                    m=make_pipeline(SimpleImputer(),StandardScaler(),Ridge(alpha=120)).fit(tr[cols],tr[name])
                    bias=float((ca[name]-m.predict(ca[cols])).mean())
                    p=m.predict(te[cols])+bias;model=(m,bias)
                te['p_'+name]=p
                metrics.append(dict(fold=fold,h=h,target=name,model='regularized',train=len(tr),cal=len(ca),n=len(te),
                    auc=auc(te[name],p) if binary else None,error=brier_score_loss(te[name],p) if binary else mean_absolute_error(te[name],p)))
                if fold==1:bundle['models'][h,name]=model
            for name in ('mfe','mae'):
                for quant in (.25,.50,.75):
                    m=HistGradientBoostingRegressor(loss='quantile',quantile=quant,max_iter=25,max_leaf_nodes=7,early_stopping=False,random_state=2026).fit(tr[cols],tr[name])
                    p=m.predict(te[cols]);te[f'q_{name}_{quant}']=p
                    if fold==1:bundle['models'][h,f'q_{name}_{quant}']=(m,0.)
            if h==30:
                m=HistGradientBoostingRegressor(max_iter=30,max_leaf_nodes=7,l2_regularization=5,early_stopping=False,random_state=2026).fit(tr[cols],tr.net_r)
                te['boost_ev']=m.predict(te[cols])
                metrics.append(dict(fold=fold,h=h,target='net_r',model='boost',train=len(tr),cal=len(ca),n=len(te),error=mean_absolute_error(te.net_r,te.boost_ev)))
                if fold==1:bundle['models'][30,'boost_ev']=(m,0.)
                # Learn simultaneous pair preferences only on the training segment.
                pairs=tr.merge(tr,on='bound',suffixes=('','_other'));pairs=pairs[pairs.symbol<pairs.symbol_other]
                dx=pairs[cols].to_numpy()-pairs[[k+'_other' for k in cols]].to_numpy()
                yy=(pairs.net_r>pairs.net_r_other).astype(int)
                rank=make_pipeline(SimpleImputer(),StandardScaler(with_mean=False),LogisticRegression(fit_intercept=False,C=.02,max_iter=250)).fit(np.r_[dx,-dx],np.r_[yy,1-yy])
                # Aggregate pair scores within each contemporaneous menu, not across time.
                te['rank']=pair_scores(te,cols,rank)
                if fold==1:bundle['rank']=rank
            te['fold']=fold
            near=te[['p_reach0.25','p_reach0.5','p_reach1.0']].to_numpy()
            te[['p_reach0.25','p_reach0.5','p_reach1.0']]=np.minimum.accumulate(near,axis=1)
            predictions.append(te)
    pd.concat(predictions).to_pickle(OUT/'predictions.pkl');pd.DataFrame(metrics).to_csv(OUT/'metrics.csv',index=False)
    joblib.dump(bundle,OUT/'candidate.joblib',compress=3)
    (OUT/'frozen.sha256').write_text(hashlib.sha256((OUT/'candidate.joblib').read_bytes()).hexdigest())
def pair_scores(table,cols,model):
    pairs=table.reset_index(drop=True).reset_index().merge(table,on='bound',suffixes=('','_other'))
    pairs=pairs[pairs.symbol!=pairs.symbol_other]
    scores=np.full(len(table),.5)
    if len(pairs):
        diff=pairs[cols].to_numpy()-pairs[[k+'_other' for k in cols]].to_numpy()
        avg=pd.Series(model.predict_proba(diff)[:,1],index=pairs['index']).groupby(level=0).mean()
        scores[avg.index]=avg
    return scores
if __name__=='__main__':
    with threadpool_limits(limits=2):fit()

def thesis_study():
    """Competing executable barriers and observed path classes at 30 minutes."""
    from .alpha_discovery import SPEC
    from .direction_portfolio import tape_day
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    fs=features(raw)
    cols=joblib.load(OUT/'candidate.joblib')['cols']
    market=pd.read_pickle(PRIOR/'market.pkl').query('continuation')
    covered=pd.read_pickle(PRIOR/'barriers.pkl').query("status=='covered' and h==30")
    z=market.merge(covered[KEY],on=KEY);rows=[]
    for (symbol,day),g in z.groupby(['symbol',z.bound//DAY*DAY]):
        t,b,a=tape_day(symbol,day);sp=SPEC[symbol]
        for r in g.itertuples():
            i,j=np.searchsorted(t,[r.entry_ms,r.entry_ms+30*M])
            mark=(b if r.side>0 else a)[i:j+1]
            move=r.side*(mark-r.entry)/r.risk_price
            net=move-(r.entry*.00015+sp['point'])/r.risk_price
            sl=np.flatnonzero(move<=-1+1e-9);tp=np.flatnonzero(net>=1)
            y=int(len(tp)>0 and (not len(sl) or tp[0]<sl[0]))
            limit=sl[0]+1 if len(sl) else len(net)
            trajectory=net[:limit]
            kind=('continuation' if r.reason=='TP' else 'temporary_retracement' if r.net>0 and trajectory.min()<=-.25
                  else 'exhaustion' if r.net<=0 and trajectory.max()>=.25 else 'reversal' if len(sl)
                  else 'continuation' if r.net>0 else 'consolidation')
            f=fs[symbol].loc[dt(r.bound)].to_dict()
            rows.append(dict(f,symbol=symbol,bound=r.bound,spread_r=r.spread_r,Y6=y,phase_result=kind))
    d=pd.DataFrame(rows);results=[];counts=[]
    for fold,(a,b,c) in enumerate([('2026-10-23','2026-10-28','2026-11-05'),('2026-11-12','2026-11-18','2026-12-02')]):
        a,b,c=map(epoch,(a,b,c));tr=d[d.bound<a-125*M];ca=d[d.bound.between(a,b-125*M)];te=d[d.bound.between(b,c-125*M)]
        for kind,n in te.phase_result.value_counts().items():counts.append(dict(fold=fold,observed=kind,n=n))
        for name in ('Y6','exhaustion'):
            y=lambda frame:frame.Y6 if name=='Y6' else frame.phase_result.eq('exhaustion')
            m=make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression(C=.08,max_iter=250)).fit(tr[cols],y(tr))
            cal=LogisticRegression(C=.5).fit(m.decision_function(ca[cols]).reshape(-1,1),y(ca))
            p=cal.predict_proba(m.decision_function(te[cols]).reshape(-1,1))[:,1]
            results.append(dict(fold=fold,name=name,n=len(te),positive=int(y(te).sum()),auc=auc(y(te),p),brier=brier_score_loss(y(te),p)))
            if fold==1:joblib.dump((cols,m,cal),OUT/f'{name}.joblib')
    pd.DataFrame(results).to_csv(OUT/'thesis_metrics.csv',index=False)
    pd.DataFrame(counts).to_csv(OUT/'path_classes.csv',index=False)
    (OUT/'thesis_hashes.json').write_text(json.dumps({n:hashlib.sha256((OUT/f'{n}.joblib').read_bytes()).hexdigest() for n in ('Y6','exhaustion')}))
