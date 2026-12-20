"""Continuation-only precision experiment. Research and observational inference."""
import hashlib
from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score,brier_score_loss
from sklearn.linear_model import Ridge,LogisticRegression
from threadpoolctl import threadpool_limits
from .scenario_study import ROOT,OUT as PREV,KEY,CRYPTOS,SPEC,M,DAY,FOLDS,epoch
from .scenario_model import pipeline
from .entry_direction import feature_frames,structure
from .direction_portfolio import tape_day
from .momentum_study import features
from .feed import mt,bars,dt
OUT=PREV.parent/'directional_precision_20261210'
ALPHA=PREV.parent/'alpha_20261210'
MOM=PREV.parent/'momentum_20261210'
SIGNED=['state','hh','hl','bos','choch','reclaim','failed','slope','slope_change','break_run','v3','v5','v8','v12']
DIR=SIGNED+['m1state','m1v3']+[f't{tf}_{k}' for tf in (15,30,60,240) for k in ('state','v3','bos')]
LOC=['er3','er8','age','concentration','persistence','distance','wick','room','room_r','spread_r','range_expansion','relative','lead','correlation','body_range','close_pos','extensions','v3','a3','ratio']
Y=['dir1','dir3','dir5','dir15','q25','q50','pay','one','tp','net_r','mae1','seconds','no_quarter']
BINARY=set(Y)-{'net_r','mae1','seconds'}

def context(r,m,m1,side,risk,spread):
    v={k:side*r[k] for k in SIGNED}
    for tf in (15,30,60,240):
        for k in ('state','v3','bos'):v[f't{tf}_{k}']=side*r[f't{tf}_{k}']
    v.update(m1state=side*m1.get('state',np.nan),m1v3=side*m1.get('v3',np.nan))
    for k in LOC:
        if k in m and k not in v:v[k]=m[k]
    room=r.pivot_hi if side==1 else r.pivot_lo
    v.update(room=room,room_r=room*r.atr/risk,spread_r=spread,body_range=side*r.body_range,close_pos=r.close_pos if side>0 else 1-r.close_pos)
    # Oriented coordinates for an independently confirmed opposite-side hypothesis.
    if side!=m.side:
        for k in ('distance','relative','a3','ratio'):v[k]*=-1
        v.update(persistence=1-m.persistence,wick=r.upper if side>0 else r.lower,extensions=0)
    v['counter_ok']=v['bos']>0 and v['break_run']>=2 and v['slope']>0 and (v['reclaim']>0 or v['state']>0)
    v['regime']=('failed_break' if v['failed']>0 else 'transition' if v['choch']>0 else 'with_trend' if v['state']>0 and v['v3']>0 else
        'retracement' if v['state']>0 and v['v3']<=0 else 'counter_bounce' if v['state']<0 and v['v3']>0 else 'against_trend' if v['state']<0 else 'range')
    return v

def minute_history(s,days):
    chunks=[]
    for day in days:
        t,b,_=tape_day(s,int(day))
        if len(t):
            q=pd.Series(b,index=pd.to_datetime(t,unit='ms',utc=True))
            chunks.append(q.resample('1min',closed='left',label='right').ohlc().dropna())
    m=pd.concat(chunks).sort_index()
    group=m.index.to_series().diff().ne(pd.Timedelta(minutes=1)).cumsum()
    return pd.concat([structure(z)[['state','v3']].iloc[20:] for _,z in m.groupby(group) if len(z)>20])

def build():
    OUT.mkdir(exist_ok=True)
    allm=pd.read_pickle(PREV/'market.pkl')
    # Same hourly/half-hour grid as the frozen continuation reference.
    allm=allm[allm.bound%(30*M)==0];paired=allm.groupby(['bound','symbol']).continuation.transform('any')
    universe=allm[paired];raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    fr=feature_frames(raw);fm=features(raw);rows=[]
    old=pd.read_pickle(ALPHA/'market.pkl').set_index(KEY)
    paths=pd.read_pickle(PREV/'paths.pkl').query("arm=='immediate'").set_index(KEY)
    for s,g in universe.groupby('symbol'):
        minute=minute_history(s,np.unique(g.bound//DAY*DAY));sp=SPEC[s]
        for r in g.itertuples():
            k=(r.bound,s,r.side)
            if k not in paths.index or k not in old.index:continue
            fill=paths.loc[k];ref=old.loc[k];stamp=pd.to_datetime(r.bound,unit='ms',utc=True)
            v=context(fr[s].loc[stamp],fm[s].loc[stamp],minute.loc[stamp] if stamp in minute.index else {},r.side,ref.risk_price,r.spread_r)
            row=dict(v,bound=r.bound,symbol=s,side=r.side,original=r.continuation,stage=r.stage,**fill[['filled','entry_ms','entry','unit','end','net']].to_dict())
            if not fill.filled:
                rows.append(row);continue
            t,b,a=tape_day(s,r.bound//DAY*DAY);i=np.searchsorted(t,fill.entry_ms);j=np.searchsorted(t,ref.entry_ms+30*M)
            if j>=len(t) or i>=j:continue
            t,b,a=t[i:j+1],b[i:j+1],a[i:j+1];mids=(a+b)/2;side=r.side;unit=fill.unit/sp['trade_contract_size']
            mark=b if side>0 else a;liq=(side*(mark-fill.entry)-sp['point']-fill.entry*.00015)/unit
            sl=ref.entry-side*ref.risk_price;hit=np.flatnonzero(side*(mark-sl)<=1e-9)
            cut=hit[0] if len(hit) else len(t);close=np.searchsorted(t,fill.end,'right')
            live=liq[:close];ticks=t[:close];pos=np.flatnonzero(live>0)
            for h in (1,3,5,15):
                ix=np.searchsorted(t,fill.entry_ms+h*M);row[f'dir{h}']=int(side*(mids[ix]-mids[0])>0) if ix<len(t) and t[ix]-fill.entry_ms-h*M<=10000 else np.nan
            def first(q):
                up=np.flatnonzero(live>=q);dn=np.flatnonzero(live<=-q)
                return int(len(up)>0 and (not len(dn) or ticks[up[0]]<ticks[dn[0]]))
            row.update(q25=first(.25),q50=first(.50),pay=int(len(pos)>0),one=int(np.any(liq[:min(close,cut)]>=1)),
                tp=int(side*(mark[close-1]-(np.ceil if side>0 else np.floor)((ref.entry+1.6*side*ref.risk_price)/sp['trade_tick_size'])*sp['trade_tick_size'])>=-1e-9 and cut>=close),
                net_r=fill.net/fill.unit,mae1=min(0,live[ticks<=fill.entry_ms+M].min()),seconds=(ticks[pos[0]]-ticks[0])/1000 if len(pos) else np.nan,
                no_quarter=int(live.max()<.25),mfe=max(0,live.max()))
            for stress in (1.5,2.):
                # Frozen SL/TP; executable spread widened around the midpoint; reject infeasible new geometry.
                from .pricing import settlement
                mid=mids;width=(a-b)*stress/2;pt=sp['point'];entry=mid[0]+side*(width[0]+pt*stress)
                target=(np.ceil if side>0 else np.floor)((ref.entry+1.6*side*ref.risk_price)/sp['trade_tick_size'])*sp['trade_tick_size']
                geo=dict(side=side,entry=entry,stop=sl,target=target,mid=mid[0],fee=entry*sp['trade_contract_size']*.00015*stress)
                guard=max(sp['trade_tick_size'],pt*sp['trade_stops_level']);exmark=mid[0]-side*width[0]
                leg=settlement(geo,t,b,a,t[-1],sp,stress) if min(side*(exmark-sl),side*(target-exmark))>=guard else None
                for key,val in dict(net=leg['net'] if leg else np.nan,end=leg['end'] if leg else np.nan,entry=entry,unit=(abs(entry-sl)+2*pt*stress)*sp['trade_contract_size']+geo['fee']).items():row[key+str(stress)]=val
            rows.append(row)
    pd.DataFrame(rows).to_pickle(OUT/'trials.pkl')

def fit():
    d=pd.read_pickle(OUT/'trials.pkl');scores=[];quality=[];bundle={}
    for fold,(a,b,c) in enumerate(FOLDS):
        a,b,c=map(epoch,(a,b,c));tr=d[d.bound<a-125*M];ca=d[d.bound.between(a,b-125*M)];te=d[d.bound.between(b,c-125*M)].copy()
        for name,cols in [('K1',DIR),('K2',LOC),('K3',list(dict.fromkeys(DIR+LOC))),('momentum',['v3','v12']),('M5',SIGNED)]:
            fits={}
            for y in Y:
                u=tr.dropna(subset=[y]);v=ca.dropna(subset=[y]);z=te.dropna(subset=[y])
                if y in BINARY:
                    mod=pipeline(LogisticRegression(C=.1,max_iter=250)).fit(u[cols],u[y])
                    cal=LogisticRegression(C=.5).fit(mod.decision_function(v[cols]).reshape(-1,1),v[y])
                    pred=cal.predict_proba(mod.decision_function(z[cols]).reshape(-1,1))[:,1];auc=roc_auc_score(z[y],pred)
                    loss=brier_score_loss(z[y],pred);base=brier_score_loss(z[y],np.full(len(z),u[y].mean()))
                else:
                    mod=pipeline(Ridge(alpha=150)).fit(u[cols],u[y]);cal=float((v[y]-mod.predict(v[cols])).mean())
                    pred=mod.predict(z[cols])+cal;auc=None;loss=np.mean(abs(z[y]-pred));base=np.mean(abs(z[y]-u[y].mean()))
                fits[y]=(mod,cal)
                quality.append(dict(fold=fold,model=name,target=y,n=len(z),auc=auc,error=loss,base_error=base,pred=np.mean(pred),observed=z[y].mean()))
                if y in ('dir5','q25','net_r'):
                    x=te[cols];te[name+y]=cal.predict_proba(mod.decision_function(x).reshape(-1,1))[:,1] if y in BINARY else mod.predict(x)+cal
            if fold==1 and name.startswith('K'):bundle[name]=(cols,fits)
        te['fold']=fold;scores.append(te)
    pd.DataFrame(quality).to_csv(OUT/'quality.csv',index=False);pd.concat(scores).to_pickle(OUT/'prediction.pkl')
    joblib.dump(bundle,OUT/'precision.joblib',compress=3);(OUT/'precision.sha256').write_text(hashlib.sha256((OUT/'precision.joblib').read_bytes()).hexdigest())
if __name__=='__main__':
    with threadpool_limits(limits=1):build();fit()
