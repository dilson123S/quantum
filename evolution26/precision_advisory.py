"""Three frozen corrections on the existing continuation menu."""
import hashlib
from functools import lru_cache
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from .continuation_precision import OUT,DIR,LOC,context,structure,feature_frames,features,DAY,M,CRYPTOS,bars,mt,dt

@lru_cache(maxsize=1)
def bundle():
    file=OUT/'precision.joblib';h=hashlib.sha256(file.read_bytes()).hexdigest()
    if h!=(OUT/'precision.sha256').read_text().strip():raise ValueError('precision fingerprint')
    return h,joblib.load(file)

def choose(frame):
    original=frame[frame.original].sort_values('symbol',kind='stable')
    if original.empty:return {}
    # K1 keeps A's instrument; the opposite direction requires a persistent BOS.
    def oriented(g):
        side=g[g.original].iloc[0]
        choices=g[g.original|g.counter_ok]
        best=choices.K1dir5.idxmax()
        return best if choices.loc[best,'K1dir5']>side.K1dir5 else side.name
    ids=[oriented(frame[frame.symbol==symbol]) for symbol in original.symbol]
    k1=ids[0];k2=original.K2q25.idxmax()
    # K3 uses the same independently supported directions and localizes by
    # probability of winning the initial barrier race with all inputs.
    k3=frame.loc[ids].K3q25.idxmax()
    return dict(K1=k1,K2=k2,K3=k3)

@lru_cache(maxsize=1)
def causal_frame(bound):
    raw={s:bars(s,mt.TIMEFRAME_M5,dt(bound-10*DAY),dt(bound-1)) for s in CRYPTOS}
    if any(len(v)<1200 for v in raw.values()):return {}
    fr=feature_frames(raw);mf=features(raw);result={}
    for s in CRYPTOS:
        ix=dt(bound)
        if ix not in fr[s].index or ix not in mf[s].index:return {}
        mi=bars(s,mt.TIMEFRAME_M1,dt(bound-180*M),dt(bound-1))
        mi.index+=pd.Timedelta(minutes=1)
        contiguous=mi.index.to_series().diff().ne(pd.Timedelta(minutes=1)).cumsum()
        z=mi[contiguous==contiguous.iloc[-1]] if len(mi) else mi
        m1=structure(z).iloc[-1] if len(z)>=20 and z.index[-1]==ix else {}
        result[s]=(fr[s].loc[ix],mf[s].loc[ix],m1)
    return result

def advisory(pre,bound):
    if not (OUT/'precision.sha256').exists():return {},{}
    frames=causal_frame(bound)
    if not frames:return {},{}
    digest,models=bundle();rows=[];results={}
    for key,p in pre.items():
        s=p['symbol'];x=context(*frames[s],p['side'],p['risk'],p['context']['spread_r'])
        rows.append(dict(x,id=key+'/immediate',symbol=s,original=p['menu']['continuation']))
    if not rows:return {},{}
    w=pd.DataFrame(rows).set_index('id')
    with threadpool_limits(limits=1):
        for name,(cols,models_y) in models.items():
            for y,(model,cal) in models_y.items():
                if hasattr(cal,'predict_proba'):v=cal.predict_proba(model.decision_function(w[cols]).reshape(-1,1))[:,1]
                else:v=model.predict(w[cols])+cal
                w[name+y]=v
    for k,r in w.iterrows():
        results[k]=dict(regime=r.regime,independent_opposite=bool(r.counter_ok),expected_net_r=r.K3net_r,
            predictions={name:{y:float(r[name+y]) for y in fits} for name,(_,fits) in models.items()})
    return choose(w),dict(sha=digest,forecasts=results)


def cycle(c,bound):
    from .scenario_advisory import advance,outlooks
    from .feed import now,mt
    import json
    if not (OUT/'precision.sha256').exists():return
    ver=policy_version()
    at=now()
    if not bound+15000<=at<bound+145000 or c.execute('select 1 from scenario_menus where bound=? and version=?',(bound,ver)).fetchone():return
    row=c.execute("select seal,plan from scenario_menus where bound=? and version not like 'precision:%' order by seal limit 1",(bound,)).fetchone()
    if not row:return
    orig=json.loads(row[1]);pre=orig['forecasts']
    # New experimental seal: refresh executable quotes, hold the original absolute bracket.
    frames=causal_frame(bound)
    if not frames:return
    for key,p in pre.items():
        sym=p['symbol'];info=mt.symbol_info(sym);q=mt.symbol_info_tick(sym);t=now()
        if not q or not bound<=q.time_msc<=t or t-q.time_msc>10000 or not 0<q.bid<=q.ask:return
        side=p['side'];g=p['geometry'];px=(q.ask if side==1 else q.bid)+side*info.point
        mark=q.bid if side==1 else q.ask
        if min(side*(mark-g['stop']),side*(g['target']-mark))<max(info.trade_tick_size,info.point*info.trade_stops_level):return
        p.update(bid=q.bid,ask=q.ask,broker=q.time_msc,risk=abs(px-g['stop']))
        g.update(entry=px,mid=(q.bid+q.ask)/2)
        p['context']['spread_r']=(q.ask-q.bid)/p['risk']
    picks,precision=advisory(pre,bound)
    if not precision:return
    # The comparison is limited to instrument pairs with a natural original continuation.
    orig_picks={k:orig['picks'].get(k) for k in ('A','B','D','F')}
    picks=dict(orig_picks,**picks)
    stamp=now()
    if stamp>=bound+150000 or any(stamp-f['broker']>10000 for f in pre.values()):return
    arms={k:dict(trigger=stamp) for k in set(picks.values()) if k}
    plan=dict(model=ver,forecasts=pre,picks=picks,contract_rejections=orig['contract_rejections'],
              precision=precision,reference_seal=row[0])
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',(ver,bound,stamp,json.dumps(plan,allow_nan=False),json.dumps(arms)))

@lru_cache(maxsize=1)
def policy_version():
    from pathlib import Path
    digest=hashlib.sha256(bundle()[0].encode())
    for path in (Path(__file__),Path(__file__).with_name('continuation_precision.py')):
        digest.update(path.read_bytes())
    return 'precision:'+digest.hexdigest()
