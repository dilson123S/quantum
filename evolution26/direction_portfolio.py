"""Paired research books, causal candidate menus, shared risk and chronological attribution."""
import json
from collections import defaultdict
from functools import lru_cache
import joblib
import numpy as np
import pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge
from threadpoolctl import threadpool_limits
from evolution.capital import available
from evolution.demo_live import CRYPTO_PRIORITY
from .feed import mt, bars, connected, dt, DAY, ROOT, CRYPTOS
from .direction_study import OUT, START, END, quote_tuple,M
from .direction_models import FOLDS,masks,groups
from .entry_direction import SEED
from .pricing import bracket,settlement,session_ok

PRIORITY={arm:(list(CRYPTO_PRIORITY).index(s),i) for s,arms in CRYPTO_PRIORITY.items() for i,arm in enumerate(arms)}
POLICIES=('A_catalog','A_pullback','B_structure','C_dynamics','D_prob','E_adaptive','random')
CAPITAL=8000.


@lru_cache(maxsize=12)
def tape_day(symbol,day):
    archive=ROOT/'evolution26/results/archive'/f'{symbol}_{day}.npz'
    if archive.exists():
        with np.load(archive) as pack:return (pack['t']+day,pack['b'],pack['a'])
    raw=mt.copy_ticks_range(symbol,dt(day),dt(day+DAY),mt.COPY_TICKS_ALL)
    t,b,a=quote_tuple(raw);i=np.searchsorted(t,day+DAY)
    return t[:i],b[:i],a[:i]


def triggers(row):
    """A defended pivot or a decelerating counter-move gives the direction its own evidence."""
    side=np.sign(row['state'])
    structural=side if side and np.isfinite(side) and side*row['rejection']>0 and side*row['v1']>0 and side*row['v12']>0 else 0
    direction=np.sign(row['v12'])
    previous=row['v3']-row['a3']
    dynamic=direction if direction*previous<=0 and direction*row['v3']>0 and direction*row['v1']>0 else 0
    return int(structural),int(dynamic)


def extra_paths(F,spec):
    records=[]
    with connected():
        raw={s:bars(s,mt.TIMEFRAME_M5,(START-pd.Timedelta(days=1)).to_pydatetime(),END.to_pydatetime()) for s in CRYPTOS}
        levels={}
        for s,r in raw.items():
            z=r[['high','low','close']].copy();z.high=r.high.rolling(4).max();z.low=r.low.rolling(4).min()
            z.index+=pd.Timedelta(minutes=5);levels[s]=z
        for r in F.itertuples(index=False):
            ts=r.bound
            if ts%(15*M) or not session_ok(ts) or dt(ts+123*M).hour>=21:continue
            structural,dynamic=triggers(r._asdict())
            if not (structural or dynamic):continue
            s=r.symbol;t,b,a=tape_day(s,ts//DAY*DAY);anchor=ts+3*M
            i,j=np.searchsorted(t,[anchor,anchor+120*M])
            if j>=len(t) or i>=j or t[i]-anchor>10000 or t[j]-anchor-120*M>10000 or np.diff(t[i:j+1]).max()>M:continue
            level=levels[s].loc[dt(ts)];sp=spec[s]
            for family,side in [('pb_structure',structural),('pb_dynamics',dynamic)]:
                if side==0:continue
                dist=max(1.25*r.atr,level.close-level.low if side>0 else level.high-level.close)
                for scale,lag in ((1.,0),(1.5,0),(2.,0),(1.,15000)):
                    k=np.searchsorted(t,anchor+lag)
                    if t[k]-anchor-lag>10000:continue
                    g=bracket(dict(side=side,dist=dist),b[k],a[k],sp,scale)
                    if not g:continue
                    out=settlement(g,t[k:j+1],b[k:j+1],a[k:j+1],anchor+120*M,sp,scale)
                    records.append(dict(symbol=s,bound=ts,arm=s+'/'+family+'/M5',family=family,side=side,
                        minutes=5,context=r.t240_v3,atr=r.atr,entry=g['entry'],risk=g['unit'],scale=scale,lag=lag,**out))
    return pd.DataFrame(records)


def ranking_inputs(g,columns=None):
    base=['side','minutes','state','er8','v1','v3','a3','depth_up','depth_down','pivot_hi','pivot_lo',
          'rejection','t240_v3','t15_v3','t60_v3','micro_imbalance','cross_beta','cross_residual','phase']
    X=g[base].copy()
    for col in ('v3','a3','state','t240_v3','micro_imbalance'):
        X['signed_'+col]=g[col]*g.side
    X=pd.concat([X,pd.get_dummies(g[['symbol','family']],dtype=float)],axis=1)
    return X.reindex(columns=columns,fill_value=0) if columns is not None else X


def paired(g,policy,spec,*,capital=CAPITAL,minimum_ev=0):
    equity=peak=opening=capital
    busy=0;streak=0;last_day=None
    records=[];rng=np.random.default_rng(SEED)
    for ts,menu in g.groupby('bound',sort=True):
        day=ts//DAY
        if day!=last_day:last_day=day;opening=equity
        if ts+3*M<=busy:continue
        if policy=='A_catalog':menu=menu[menu.arm.isin(PRIORITY)].sort_values('rank')
        if policy=='A_pullback':menu=menu[menu.family=='pullback'].sort_values('rank')
        if policy=='B_structure':menu=menu[menu.family=='pb_structure'].sort_values('symbol')
        if policy=='C_dynamics':menu=menu[menu.family=='pb_dynamics'].sort_values('symbol')
        if policy=='D_prob':menu=menu[(menu.prob>menu.opposite)&(menu.prob>menu.neutral)&(menu.expect_direction>0)].sort_values('expect_direction',ascending=False)
        if policy=='E_adaptive':menu=menu[menu.ev>minimum_ev].sort_values('ev',ascending=False)
        if policy=='random':menu=menu.iloc[rng.permutation(len(menu))]
        for r in menu.itertuples():
            sp=spec[r.symbol]
            try:budget=available(equity,opening,peak,0.,0.,streak)
            except ValueError:break
            cap=min(budget/r.risk,equity/(r.entry*sp['margin_per_price_lot']),sp['volume_max'])
            qty=sp['volume_min']+np.floor((cap-sp['volume_min'])/sp['volume_step']+1e-10)*sp['volume_step']
            if qty<sp['volume_min']:continue
            pnl=r.net*qty
            records.append(dict(bound=ts,symbol=r.symbol,arm=r.arm,side=r.side,reason=r.reason,net=pnl,r=pnl/(qty*r.risk),
                volume=qty,exit_ms=r.end,entry=r.entry,peak=r.favorable*qty,low=r.adverse*qty,
                positive5=r.side*r.mid5>0 if np.isfinite(r.mid5) else None))
            equity+=pnl;peak=max(equity,peak);busy=r.end;streak=streak+1 if pnl<0 else 0
            break
    return records


def evaluate(rows,baseline,bounds):
    pn={r['bound']:r['net'] for r in rows};ref={r['bound']:r['net'] for r in baseline}
    keys=sorted(set(bounds));v=np.array([pn.get(k,0) for k in keys],dtype=float);o=np.array([ref.get(k,0) for k in keys],dtype=float)
    if not keys:return {}
    delta=v-o;days=np.array(keys)//DAY;daily=np.array([delta[days==d].sum() for d in np.unique(days)])
    rng=np.random.default_rng(SEED);ci=np.quantile([rng.choice(daily,len(daily),replace=True).mean() for _ in range(1000)],[.025,.975])
    path=np.r_[0.,v.cumsum()]
    balance=peak=dd_lower=dd_upper=0.
    for r in rows:
        dd_lower=max(dd_lower,peak-balance-r['low'],r['peak']-r['net'])
        peak=max(peak,balance+r['peak'])
        dd_upper=max(dd_upper,peak-balance-r['low'])
        balance+=r['net']
    return dict(opportunities=len(keys),trades=len(rows),wins=int((v>0).sum()),losses=int((v<0).sum()),net=v.sum(),
        expectation_r=float(np.mean([r['r'] for r in rows])) if rows else None,usd_per_opportunity=v.mean(),
        pf=v[v>0].sum()/-v[v<0].sum() if any(v<0) else None,dd_usd=float((np.maximum.accumulate(path)-path).max()),
        new_wins=int(((v>0)&(o==0)).sum()),converted=int(((v>0)&(o<0)).sum()),sacrificed=int(((v<=0)&(o>0)).sum()),
        amplified=int(((o>0)&(v>o)).sum()),delta_usd=delta.sum(),day_delta_95=ci.tolist(),
        floating_dd_bounds_usd=[dd_lower,dd_upper],trade_days=len(daily),wins_per_day=(v>0).sum()/len(daily),
        favorable5=float(np.mean([r['positive5'] for r in rows if r['positive5'] is not None])) if any(r['positive5'] is not None for r in rows) else None)


def run():
    F=pd.read_pickle(OUT/'features.pkl');spec=json.loads((OUT/'specs.json').read_text())
    cache=OUT/'candidate_paths.pkl'
    if cache.exists():extra=pd.read_pickle(cache)
    else:
        extra=extra_paths(F,spec)
        extra.to_pickle(cache)
    N=pd.concat([pd.read_pickle(OUT/'natural.pkl'),extra],ignore_index=True)
    N=N[N.bound%(15*M)==0].merge(F,on=['bound','symbol','atr'])
    O=pd.read_pickle(OUT/'oos.pkl');Y=pd.read_pickle(OUT/'labels.pkl')
    # If a tape is missing, discard the whole shared decision block. Never switch
    # to a different instrument because its future happened to be observable.
    coverage=Y[Y.h==120].groupby('bound').symbol.nunique()
    N=N[N.bound.isin(coverage[coverage==len(CRYPTOS)].index)]
    y5=Y[Y.h==5][['bound','symbol','return_mid']].rename(columns={'return_mid':'mid5'})
    N=N.merge(y5,how='left',on=['bound','symbol']);Y=Y[Y.h==30]
    summary=[];trades=[];families=[]
    for fold,dates in enumerate(FOLDS):
        raw=N[(N.scale==1)&(N.lag==0)].copy()
        tr,se,cal,te=masks(raw,dates)
        X=ranking_inputs(raw);target=raw.net/raw.risk
        fits={}
        for alpha in (10.,100.,1000.):
            model=make_pipeline(SimpleImputer(keep_empty_features=True),StandardScaler(),Ridge(alpha=alpha)).fit(X[tr],target[tr])
            fits[alpha]=(float(np.mean((model.predict(X[se])-target[se])**2)),model)
        alpha=min(fits,key=lambda k:fits[k][0]);model=fits[alpha][1]
        # Regress the conditional economic outcome by realized direction on the calibration period.
        calib=raw[cal].merge(Y[['bound','symbol','direction']],on=['bound','symbol'])
        means={(side,k):float((u.net/u.risk).mean()) for (side,k),u in calib.groupby(['side','direction'])}
        bias=float((target[cal]-model.predict(X[cal])).mean())
        if fold==1:joblib.dump(dict(model=model,columns=list(X),bias=bias,means=means),OUT/'rank.joblib')
        reference_bounds=np.array(sorted(set(raw.loc[te & (raw.bound%(120*M)==0),'bound'])))
        for (scale,lag),d in N.groupby(['scale','lag']):
            *_,te=masks(d,dates);d=d[te].merge(O[(O.fold==fold)&(O.h==30)][['symbol','bound','up','down','neutral']],on=['bound','symbol'])
            d['rank']=[PRIORITY.get(a,(10,90))[0]*100+PRIORITY.get(a,(10,90))[1] for a in d.arm]
            d['ev']=model.predict(ranking_inputs(d,list(X)))+bias
            d['prob']=np.where(d.side==1,d.up,d.down);d['opposite']=np.where(d.side==1,d.down,d.up)
            d['expect_direction']=[sum(means[(r.side,k)]*v for k,v in zip((-1,0,1),(r.down,r.neutral,r.up))) for r in d.itertuples()]
            if scale==1 and lag==0:
                for values,g in d.groupby(['family','phase']):
                    families.append(dict(fold=fold,family=values[0],phase=values[1],n=len(g),mean_r=float((g.net/g.risk).mean())))
            # Common, pre-fixed two-hour clock to prevent overlapping portfolio blocks.
            # Every menu at this clock is retained even when a policy has no candidate.
            grid=d[d.bound%(120*M)==0]
            policies={p:paired(grid,p,spec) for p in POLICIES}
            if scale==1 and lag==0:
                for threshold in (-.05,.05):
                    policies[f'E_threshold_{threshold}']=paired(grid,'E_adaptive',spec,minimum_ev=threshold)
            for pol,rows in policies.items():
                summary.append(dict(fold=fold,scale=scale,lag=lag,policy=pol,**evaluate(rows,policies['A_catalog'],reference_bounds)))
                trades.extend(dict(fold=fold,scale=scale,lag=lag,policy=pol,**r) for r in rows)
    pd.DataFrame(trades).to_csv(OUT/'operaciones_virtuales.csv',index=False)
    pd.DataFrame(families).to_csv(OUT/'familias_fase.csv',index=False)
    (OUT/'economia.json').write_text(json.dumps(summary,indent=1))
    print(pd.DataFrame(summary).query('fold==1 and scale==1 and lag==0')[['policy','trades','wins','net','pf','new_wins','converted','sacrificed']].to_string(index=False))


if __name__=='__main__':
    with threadpool_limits(limits=2):run()

