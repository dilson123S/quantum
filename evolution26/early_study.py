"""Paired development-only audit of frozen policies on the original hourly grid."""
import json
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from .early_impulse import OUT,PRIOR,select,states
from .momentum_study import ROOT,CRYPTOS,DAY,M
from .alpha_fit import book
from .alpha_discovery import SPEC

def metrics(v,base,group):
    v=v.reindex(group,fill_value=0);base=base.reindex(group,fill_value=0)
    cum=np.r_[0,v.cumsum()];dd=max(np.maximum.accumulate(cum)-cum)
    return dict(fills=int(v.ne(0).sum()),wins=int(v.gt(0).sum()),net=v.sum(),dd=dd,pf=v[v>0].sum()/-v[v<0].sum() if (v<0).any() else None,
        new=int(((v>0)&(base==0)).sum()),converted=int(((v>0)&(base<0)).sum()),amplified=int(((v>base)&(base>0)).sum()),
        sacrificed=int(((base>0)&(v<=0)).sum()),delta=(v-base).sum())

def adjusted(g):
    g=g.copy()
    g['hour']=g.bound.mod(DAY).floordiv(60*M).astype(str);g['contract']=g.symbol.map(lambda s:SPEC[s]['volume_min']*SPEC[s]['trade_contract_size'])*g.risk_price
    g['vol']=g.atr/g.entry
    controls=pd.get_dummies(g[['symbol','hour','side','vol','spread_r','age','correlation','contract']],columns=['symbol','hour','side'],dtype=float)
    X=StandardScaler().fit_transform(controls.fillna(controls.median()).fillna(0))
    z=(g.stage==2).astype(float).to_numpy();y=g.net_r.to_numpy()
    zr=z-Ridge(alpha=2).fit(X,z).predict(X);yr=y-Ridge(alpha=2).fit(X,y).predict(X)
    day=g.bound.to_numpy()//DAY;keys=np.unique(day);idx=np.random.default_rng(2710).integers(len(keys),size=(2000,len(keys)))
    num=np.array([sum((zr*yr)[day==k]) for k in keys]);den=np.array([sum(zr[day==k]**2) for k in keys])
    return dict(n=len(g),days=len(keys),raw=y[z==1].mean()-y[z==0].mean(),adjusted=num.sum()/den.sum(),
        lo=np.quantile(num[idx].sum(1)/den[idx].sum(1),.025),hi=np.quantile(num[idx].sum(1)/den[idx].sum(1),.975))

def run():
    OUT.mkdir(exist_ok=True)
    d=pd.read_pickle(PRIOR/'predictions.pkl').query('h==30').copy()
    d['atr']=np.nan
    for s in CRYPTOS:
        st=states(pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl'))
        mask=d.symbol==s;d.loc[mask,'atr']=st.atr.reindex(pd.to_datetime(d.loc[mask,'bound'],unit='ms',utc=True)).to_numpy()
    d['room_r']=d.room*d.atr/d.risk_price;d['med_mfe']=d['q_mfe_0.5']
    audit=[];policies=[];controls=[];attribution=[]
    for fold,g in d.groupby('fold'):
        for grid,z in [('30m',g),('1h',g[g.bound%(60*M)==0])]:
            for st in (1,3,4):
                audit.append(dict(fold=fold,grid=grid,comparison=f'S2-S{st}',**adjusted(z[z.stage.isin((2,st))])))
        g=g[g.bound%(60*M)==0].sort_values(['bound','symbol']).reset_index(drop=True)
        menus=[];lut={};metrics_rows=[]
        for t,m in g.groupby('bound'):
            pool=m.set_index('symbol');p=select(pool);p.update(A=pool.index[0],F=pool.p_net_r.idxmax(),G_rank=pool['rank'].idxmax(),boost=pool.boost_ev.idxmax())
            menus.append(dict(bound=t,**p))
            lut.update({(t,r.symbol):r.Index for r in m.itertuples()})
        menu=pd.DataFrame(menus).set_index('bound')
        for mode,mm in [('full',menu),('matched',menu.dropna())]:
            ids=lambda s:[lut[t,sym] for t,sym in s.dropna().items()]
            base=book(g.loc[ids(mm.A)])
            for p in mm.columns:
                picks=g.loc[ids(mm[p])];v=book(picks)
                policies.append(dict(fold=fold,mode=mode,policy=p,menus=len(mm),proposals=len(picks),**metrics(v,base,mm.index)))
                for sym,w in picks.groupby('symbol'):
                    attribution.append(dict(fold=fold,mode=mode,policy=p,symbol=sym,n=len(w),mid_favorable=w.Ydir.mean(),spread_r=w.spread_r.mean(),room_r=w.room_r.mean(),net_r=w.net_r.mean(),risk_per_lot=w.unit.mean()))
                if p not in ('B','C','D','E','F','G_adapt'):continue
                # Same timestamps, technical family, risk and symbol quotas each day.
                byday=[(list(w.index),list(w)) for _,w in mm[p].dropna().groupby(mm[p].dropna().index//DAY)]
                for seed in range(120):
                    rng=np.random.default_rng(seed);idx=[]
                    for times,initial in byday:
                        sym=initial.copy()
                        for i,j in rng.integers(len(times),size=(4*len(times),2)):
                            if (times[i],sym[j]) in lut and (times[j],sym[i]) in lut:sym[i],sym[j]=sym[j],sym[i]
                        idx.extend(lut[t,s] for t,s in zip(times,sym))
                    val=book(g.loc[idx]);controls.append(dict(fold=fold,mode=mode,policy=p,seed=seed,net=val.sum(),candidate=v.sum(),changed=sum(a!=b for a,b in zip(idx,ids(mm[p])))))
    for name,rows in [('s2_adjusted',audit),('policies',policies),('placebos',controls),('attribution',attribution)]:
        pd.DataFrame(rows).to_csv(OUT/f'{name}.csv',index=False)
if __name__=='__main__':run()
