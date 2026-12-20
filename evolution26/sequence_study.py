"""One prespecified chronological representation comparison with terminal, executable labels."""
import json
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.metrics import roc_auc_score,brier_score_loss
from threadpoolctl import threadpool_limits
from .sequence_entry import OUT,PRIOR,ROOT,COLS,WINDOWS,resample,at_time,describe,peers,score,mechanisms,policy
from .trajectory_study import tape_day,DAY,epoch,M,book,COMP
from .opportunity_discovery import OUT as DISC
from .microstructure_report import tab
BINARY=('tp','dir5','quarter','half','one')
TARGETS=(*BINARY,'r','mfe','mae','minutes')

def features(u):
    rows=[]
    for s,g in u.groupby('symbol'):
        m5=pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl')[['open','high','low','close']]
        days=sorted(set(g.bound//DAY*DAY));chunks=[]
        for day in sorted(set(days)|{d-DAY for d in days}):
            if not (ROOT/f'evolution26/results/archive/{s}_{int(day)}.npz').exists():continue
            t,b,_=tape_day(s,int(day))
            if len(t):chunks.append(pd.Series(b,index=pd.to_datetime(t,unit='ms',utc=True)).resample('1min',closed='left',label='right').ohlc())
        mins=pd.concat(chunks).sort_index();frames={1:mins,**{tf:resample(m5,tf) for tf in WINDOWS if tf!=1}}
        for bound,sh in g.groupby('bound'):
            part=at_time(frames,pd.Timestamp(bound,unit='ms',tz='UTC'))
            if not part:continue
            for r in sh.itertuples():
                x=describe(part,r.side)
                if x is not None:rows.append(dict(x,bound=bound,key=r.key))
    f=pd.DataFrame(rows);d=u.merge(f,on=['bound','key']);out=[]
    for b,g in d.groupby('bound'):
        raw={x['key']:x for x in g.to_dict('records')};peers(raw);out.extend(raw.values())
    return pd.DataFrame(out)

def fit(tr,ca,cols):
    x=tr[cols].to_numpy(dtype=float);med=np.nanmedian(x,axis=0);med=np.nan_to_num(med);x=np.where(np.isfinite(x),x,med)
    sd=x.std(axis=0);sd[sd<1e-6]=1;X=np.clip((x-med)/sd,-6,6)
    model=dict(cols=cols,median=med.tolist(),scale=sd.tolist(),weights={})
    for k in TARGETS:
        y=tr[k];valid=y.notna()
        reg=LogisticRegression(C=.05,max_iter=500) if k in BINARY else Ridge(alpha=200.)
        reg.fit(X[valid],y[valid]);model['weights'][k]=np.r_[reg.intercept_,reg.coef_.ravel()].tolist()
    p=score(ca,model);limits=p.r.quantile([.25,.5,.75]).tolist();bins=np.searchsorted(limits,p.r,side='right')
    lower=[]
    for i in range(4):
        block=ca.loc[bins==i].groupby(ca.bound//DAY).r.mean()
        lower.append(float(block.mean()-1.96*block.std()/np.sqrt(len(block))) if len(block)>=4 else -10.)
    model.update(limits=limits,lower=lower);return model

def study():
    OUT.mkdir(exist_ok=True)
    labels=pd.read_pickle(PRIOR/'trajectory_labels.pkl')
    orig=pd.read_pickle(DISC/'universe.pkl');orig['key']=orig.symbol+'/'+orig.side.astype(str)
    cols=['bound','key','symbol','h4','phase',*COLS]
    u=features(orig[cols]);u.to_pickle(OUT/'inputs.pkl')
    ycols=['bound','key','factor','net','r','tp','dir5','mfe','mae','minutes','entry_ms','end','entry','unit','status']
    y=labels[ycols].copy();y['quarter']=y.mfe.ge(.25).where(y.mfe.notna()).astype(float);y['half']=y.mfe.ge(.5).where(y.mfe.notna()).astype(float);y['one']=y.mfe.ge(1).where(y.mfe.notna()).astype(float)
    d=u.merge(y[y.factor==1],on=['bound','key']);cal=epoch('2026-11-11');cut=epoch('2026-11-18')
    tr=d[(d.end<cal-125*M)&d.net.notna()];ca=d[(d.bound>=cal)&(d.end<cut-125*M)&d.net.notna()]
    base=pd.read_csv(COMP/'decisiones.csv');base=base[base.policy=='P0'];times=base.bound.unique()
    # Keep whole menus only: no hidden alternative removed by absence of M1 history.
    ng=orig[orig.bound.isin(times)].groupby('bound').size();seen=u[u.bound.isin(times)].groupby('bound').size().reindex(ng.index)
    test=u[u.bound.isin(ng.index[seen==ng])].sort_values(['bound','key']).reset_index(drop=True)
    summary=[k for k in u if k.startswith(('b1w','b5w','b15w','b30w','b60w','b240w','peer_'))]
    ordered=[k for k in u if k.startswith('l') and k[1].isdigit()]
    models={};pred=[];abl=[]
    sources={'S0':COLS,'S1':COLS+summary,'S2':COLS+ordered}
    for n,cols1 in list(sources.items())+[(f'TF{tf}',COLS+[k for k in summary if k.startswith(f'b{tf}w')]) for tf in WINDOWS]:
        model=fit(tr,ca,cols1);pr=score(test,model);tmp=test[['bound','key','symbol','side','h4','phase']].join(pr.add_prefix('p_'));tmp['rep']=n
        obs=tmp.merge(y[y.factor==1],on=['bound','key']).dropna(subset=['net'])
        abl.append(dict(rep=n,n=len(obs),auc=roc_auc_score(obs.tp,obs.p_tp),brier=brier_score_loss(obs.tp,obs.p_tp),rmse=np.sqrt(np.mean((obs.r-obs.p_r)**2)),corr=obs.r.corr(obs.p_r,method='spearman')))
        if n in sources:models[n]=model;pred.append(tmp)
    offsets=pd.read_csv(COMP/'costos.csv');models['offset']=dict(zip(offsets.symbol,offsets.ask_offset-offsets.bid_offset))
    fn=OUT/'frozen.json';raw=json.dumps(models,sort_keys=True,allow_nan=False)
    if fn.exists() and fn.read_text()!=raw:raise RuntimeError('Modelo congelado diferente')
    fn.write_text(raw);pd.DataFrame(abl).to_csv(OUT/'predictivo.csv',index=False)
    p=pd.concat(pred,ignore_index=True);p.to_pickle(OUT/'predicciones.pkl')
    choices=base[base.bound.isin(test.bound)][['policy','bound','key']].to_dict('records')
    rng=np.random.default_rng(102211)
    for (n,b),g in p.groupby(['rep','bound']):
        rank=g.set_index('key').rename(columns={'p_r':'r'});chosen,wait=policy(rank,models[n])
        choices.extend([dict(policy=n,bound=b,key=chosen),dict(policy=n+'_wait',bound=b,key=wait)])
        if n=='S0':
            for i in range(100):choices.append(dict(policy=f'rand{i}',bound=b,key=rng.choice(g.key)))
    choices=pd.DataFrame(choices);choices.to_csv(OUT/'decisiones.csv',index=False)
    results=[];detail=[];quant=[]
    for factor,lab in y.groupby('factor'):
        merged=choices.merge(lab,on=['bound','key'],how='left').merge(orig[['bound','key','symbol']],on=['bound','key'],how='left').sort_values('bound')
        core=merged[~merged.policy.str.startswith('rand')]
        unknown=core[core.key.notna()&(core.status.isna()|core.status.isin(['censored','sin_tick','TP_carry_unknown','SL_carry_unknown']))].bound.unique()
        # Exclude entire hours when any main policy is indeterminate.
        kept=merged[~merged.bound.isin(unknown)];books={};runs={}
        for name,g in kept.groupby('policy'):
            if factor!=1 and name.startswith('rand'):continue
            fills=g[g.net.notna()];v=book(fills);books[name]=v;runs[name]=fills
        for name,v in books.items():
            fills=runs[name];adm=fills[fills.bound.isin(v.index)]
            a,b=v.align(books['P0'],fill_value=0);curve=np.r_[0,v.cumsum()]
            record=dict(policy=name,cost=factor,hours=kept.bound.nunique(),unknown_hours=len(unknown),admissions=len(v),wins=(v>0).sum(),net=v.sum(),pf=v[v>0].sum()/-v[v<0].sum() if (v<0).any() else None,drawdown=max(np.maximum.accumulate(curve)-curve),
                occupied=adm.minutes.sum()/60,expect_usd=v.sum()/kept.bound.nunique(),delta=(a-b).sum(),new=((a>0)&(b==0)).sum(),converted=((a>0)&(b<0)).sum(),sacrificed=((a<=0)&(b>0)).sum(),introduced=((a<0)&(b>=0)).sum(),unknown_selected=int(merged[(merged.policy==name)&merged.bound.isin(unknown)].key.notna().sum()))
            results.append(record)
            if factor==1 and not name.startswith('rand'):
                for k in TARGETS:record['obs_'+k]=adm[k].mean()
                for b1,val in v.items():detail.append(dict(policy=name,bound=b1,net=val))
    pd.DataFrame(results).to_csv(OUT/'carteras.csv',index=False);pd.DataFrame(detail).to_csv(OUT/'movimientos.csv',index=False)
    for n,g in p.groupby('rep'):
        q=g.merge(y[y.factor==1],on=['bound','key']).dropna(subset=['net'])
        for k,sub in [('quintil',pd.qcut(q.p_tp,5,duplicates='drop')),('instrumento',q.symbol),('H4',np.sign(q.side*q.h4).fillna(9))]:
            for level,z in q.groupby(sub,observed=True):quant.append(dict(rep=n,group=k,level=str(level),n=len(z),forecast=z.p_tp.mean(),tp=z.tp.mean(),r=z.r.mean(),brier=((z.p_tp-z.tp)**2).mean()))
    pd.DataFrame(quant).to_csv(OUT/'calibracion.csv',index=False)
    print(len(tr),len(ca),test.bound.nunique(),len(test));print(pd.DataFrame(results).query("cost==1 and not policy.str.startswith('rand')",engine='python')[['policy','hours','admissions','wins','net','delta']].round(2).to_string(index=False))
if __name__=='__main__':
    with threadpool_limits(limits=2):study()
