"""Fixed October-November follow-up on actual MT5 EURUSD ticks. Only the extra sleeve is measured."""
from datetime import timedelta
import json
import MetaTrader5 as mt
import pandas as pd
import numpy as np
from threadpoolctl import threadpool_limits
from evolution20.external import START,END
from evolution20.rules import session
from strategy_lab import market
from strategy_lab.signals import generate
from .models import score,load,NAMES
from .data import OUT
def bars(tape,m):
    parts=[]
    for t,b,a in tape.values():
        if len(t)==0:continue
        mid=(b+a)/2;k=t//(m*60000);i=np.r_[0,np.flatnonzero(np.diff(k))+1];j=np.r_[i[1:],len(t)]-1
        parts.append(pd.DataFrame(dict(open=mid[i],high=np.maximum.reduceat(mid,i),low=np.minimum.reduceat(mid,i),close=mid[j]),index=pd.to_datetime((k[i]+1)*m*60000,unit="ms",utc=True)))
    return pd.concat(parts)
def run():
    mdl=load(json.loads((OUT/'registry.json').read_text())['champion'])
    if mdl['last']>=START.timestamp()*1000:raise ValueError("future artifact")
    if not mt.initialize() or mt.account_info().server!="Deriv-Demo" or mt.account_info().trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:raise ValueError("demo required")
    # This standalone replay changes only its own process's historical data provider.
    tape={};symbol="EURUSD";rows=[]
    try:
        for day in pd.date_range(START-timedelta(days=10),END+timedelta(days=1),inclusive='left'):
            idx=int(day.timestamp())//86400;raw=mt.copy_ticks_range(symbol,day.to_pydatetime(),(day+pd.Timedelta(days=1)).to_pydatetime(),mt.COPY_TICKS_ALL)
            if raw is None:raise ValueError(mt.last_error())
            t=raw['time_msc'];valid=(t//86400000==idx)&(raw['ask']>=raw['bid'])&(raw['bid']>0)
            tape[idx]=(t[valid],raw['bid'][valid],raw['ask'][valid])
        a=pd.DataFrame(mt.copy_rates_range("XAUUSD",mt.TIMEFRAME_H1,START-timedelta(days=12),END));gold=a.set_index(a.time*1000).close
        peer=pd.DataFrame(mt.copy_rates_range("US SP 500",mt.TIMEFRAME_M15,START-timedelta(days=10),END))
        peer=peer.set_index(pd.to_datetime(peer.time+900,unit='s',utc=True)).close.pct_change(4,fill_method=None)
        empty=(np.array([],dtype="int64"),np.array([]),np.array([]))
        market.archive.tile=lambda s,day:tape.get(day,empty)
        market.archive.gold_history=lambda:gold
        market.archive.SPECS[symbol]=mt.symbol_info(symbol)._asdict();market.END=int((END+timedelta(days=1)).timestamp()*1000)
        f15=bars(tape,15);relative=f15.close.pct_change(4,fill_method=None)-peer.reindex(f15.index)
        for m in (15,30):
            b=f15 if m==15 else bars(tape,m);d=generate(b,symbol,m);d=d[(d.index>=START)&(d.index<END)&d.strategy.isin(['pullback','momentum','compression_breakout','volatility_expansion'])]
            for ts,r in d.iterrows():
                sess=session([ts])[0]
                if sess not in ('London','overlap','New York'):continue
                stamp=int(ts.timestamp()*1000);q=market.quote_at(symbol,stamp)
                if not q or (q[2]-q[1])/r.stop_distance>.12:continue
                path,_=market.model_path(symbol,r,stamp,q,1.)
                if path:rows.append(dict(r,arm=f"liquid/{r.strategy}/M{m}/EURUSD",session=sess,rel_return=relative.asof(ts),spread_stop=(q[2]-q[1])/r.stop_distance,signal_ms=stamp,**path))
        d=pd.DataFrame(rows).sort_values(['fill_ms','quality'],ascending=[True,False]);d.index=range(len(d))
        with threadpool_limits(1):pred=score(mdl,d)
        summary=[]
        for policy in ('technical',*NAMES):
            equity=7980.61;last=0;streak=0;n=0
            take=np.ones(len(d),dtype=bool) if policy=="technical" else pred[policy].to_numpy()>0
            for row in d[take].itertuples():
                if row.signal_ms<=last:continue
                v=market.engine._lot(market.archive.SPECS[symbol],equity*.001*(.75 if streak>=2 else 1),row.unit_risk)
                if not v:continue
                equity+=v*row.net;n+=1;last=row.exit_ms;streak=streak+1 if row.net<0 else 0
            summary.append(dict(policy=policy,opportunities=len(d),n=n,net=equity-7980.61,accepted_r=d.loc[take,'r'].sum(),avoided=-d.loc[~take,'r'].clip(upper=0).sum(),forgone=d.loc[~take,'r'].clip(lower=0).sum()))
        (OUT/'external.json').write_text(json.dumps(summary,indent=2));pd.concat([d,pred],axis=1).to_pickle(OUT/'external.pkl')
    finally:mt.shutdown()
if __name__=='__main__':run()
