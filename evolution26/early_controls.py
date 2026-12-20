"""Block refits and common-support diagnostics for the historical acceleration contrast."""
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from .early_impulse import OUT,PRIOR
from .momentum_study import ROOT,DAY,M,CRYPTOS
from .early_impulse import states
from .alpha_discovery import SPEC

def run():
    z=pd.read_pickle(PRIOR/'predictions.pkl').query('h==30').copy();report=[]
    for s in CRYPTOS:
        x=states(pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl'))
        w=z.symbol==s;z.loc[w,'vol']=x.atr.reindex(pd.to_datetime(z.loc[w,'bound'],unit='ms',utc=True)).to_numpy()/z.loc[w,'entry']
    for fold,z1 in z.groupby('fold'):
        for grid,rows in [('30m',z1),('1h',z1[z1.bound%(60*M)==0])]:
            for phase in (1,3,4):
                u=rows[rows.stage.isin([2,phase])].copy();u['hour']=u.bound.mod(DAY).floordiv(60*M)
                u['side_hr']=u.side.astype(str)+'_'+u.hour.floordiv(4).astype(str)
                u['age_band']=pd.cut(u.age,[-1,1,3,7,15,np.inf]).astype(str)
                strata=['symbol','side_hr','age_band']
                common=u.groupby(strata).stage.transform('nunique')==2
                # Estimate regularized partial contrast and re-fit it in each UTC-day bootstrap.
                u['min_risk']=u.unit*u.symbol.map(lambda s:SPEC[s]['volume_min'])
                x=pd.get_dummies(u[['hour','symbol','side','vol','spread_r','age','correlation','min_risk']],columns=['hour','symbol','side'],dtype=float)
                x=x.fillna(x.median()).fillna(0);x=(x-x.mean())/x.std().replace(0,1)
                X=np.c_[np.ones(len(u)),x,(u.stage==2).astype(float)];y=u.net_r.to_numpy()
                days=u.bound.to_numpy()//DAY;keys=np.unique(days);xx=[];xy=[]
                for day in keys:
                    g=X[days==day];xx.append(g.T@g);xy.append(g.T@y[days==day])
                yy=np.asarray(xy);xx=np.asarray(xx);pen=np.diag([1e-9]+[2.]*(X.shape[1]-2)+[1e-9])
                def slope(counts):
                    mat=np.tensordot(counts,xx,axes=1)+pen;vec=counts@yy
                    return np.linalg.solve(mat,vec)[-1]
                bs=np.asarray([slope(w) for w in np.random.default_rng(2710).multinomial(len(keys),np.ones(len(keys))/len(keys),2000)])
                report.append(dict(fold=fold,grid=grid,contrast=f'S2-S{phase}',days=len(keys),s2=(u.stage==2).sum(),
                    s2_with_common_support=((u.stage==2)&common).sum(),slope_r=slope(np.ones(len(keys))),
                    lower=np.quantile(bs,.025),upper=np.quantile(bs,.975)))
    pd.DataFrame(report).to_csv(OUT/'block_refits.csv',index=False)

def phase_only_controls():
    from .alpha_fit import book
    d=pd.read_pickle(PRIOR/'predictions.pkl').query('h==30 and stage==2');rows=[]
    for fold,g in d[d.bound%(60*M)==0].groupby('fold'):
        g=g.sort_values(['bound','symbol']);groups=[list(h.index) for _,h in g.groupby('bound')]
        picks=g.sort_values('spread_r',kind='stable').drop_duplicates('bound').sort_values('bound')
        v=book(picks)
        for seed in range(300):
            rng=np.random.default_rng(seed);w=g.loc[[rng.choice(group) for group in groups]]
            rows.append(dict(fold=fold,seed=seed,menus=len(groups),multi=sum(len(group)>1 for group in groups),
                different=sum(w.symbol.to_numpy()!=picks.symbol.to_numpy()),net=book(w).sum(),candidate=v.sum()))
    pd.DataFrame(rows).to_csv(OUT/'s2_only_controls.csv',index=False)
if __name__=='__main__':
    with threadpool_limits(limits=1):run();phase_only_controls()
