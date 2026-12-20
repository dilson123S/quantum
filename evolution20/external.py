"""Forward-date tick audit of predefined candidates. Separate accounts; no substitution for the common shared book."""
from datetime import UTC,datetime,timedelta
import json
import numpy as np
import pandas as pd
import MetaTrader5 as mt
from specialist_lab import observer as obs
from specialist_lab.models12 import predict
from strategy_lab import market
from strategy_lab.signals import generate
from .rules import OUT,session
START=datetime(2026,10,1,tzinfo=UTC);END=datetime(2026,12,1,tzinfo=UTC)
CASES=[("US Small Cap 2000","compression_breakout",30),("AUDUSD","pullback",15),("US Oil","volatility_expansion",15),("US SP 500","momentum",15),("USDJPY","volatility_expansion",15)]
def run():
    trades=[];audit=[]
    if not mt.initialize() or mt.account_info().server!="Deriv-Demo" or mt.account_info().trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:raise RuntimeError("demo required")
    real=market.archive.tile;gold=market.archive.gold_history
    gold_bars=mt.copy_rates_range("XAUUSD",mt.TIMEFRAME_H1,START-timedelta(days=15),END)
    gh=pd.DataFrame(gold_bars);gs=gh.set_index(gh.time*1000).close
    market.archive.gold_history=lambda:gs
    try:
        for s,name,m in CASES:
            tape={};parts=[];errors=0;observed=0
            start=START-timedelta(days=10);finish=END+timedelta(days=1)
            for day in pd.date_range(start,finish,inclusive="left"):
                idx=int(day.timestamp())//86400;lo=idx*market.DAY
                raw=mt.copy_ticks_range(s,day.to_pydatetime(),(day+pd.Timedelta(days=1)).to_pydatetime(),mt.COPY_TICKS_ALL)
                if raw is None:errors+=1;continue
                t=raw["time_msc"];mask=(t>=lo)&(t<lo+market.DAY)&(raw["ask"]>=raw["bid"])&(raw["bid"]>0)
                t,b,a=t[mask],raw["bid"][mask],raw["ask"][mask]
                if len(t) and np.any(np.diff(t)<0):raise ValueError(s)
                tape[idx]=(t,b,a);observed+=len(t)
                if len(t):
                    mid=(b+a)*.5;k=t//(60000*m);i=np.r_[0,np.flatnonzero(np.diff(k))+1];j=np.r_[i[1:],len(t)]-1
                    parts.append(pd.DataFrame(dict(open=mid[i],close=mid[j],high=np.maximum.reduceat(mid,i),low=np.minimum.reduceat(mid,i)),index=pd.to_datetime((k[i]+1)*m*60000,unit="ms",utc=True)))
            if not parts or errors:
                audit.append(dict(symbol=s,errors=errors,ticks=observed));continue
            spec=mt.symbol_info(s)._asdict()
            market.archive.SPECS[s]=spec
            empty=(np.array([],dtype=np.int64),np.array([]),np.array([]))
            market.archive.tile=lambda sym,day:tape.get(day,empty)
            market.day_ticks.cache_clear();market.contract.cache_clear()
            market.END=int(finish.timestamp()*1000)
            signals=generate(pd.concat(parts),s,m);signals=signals[(signals.strategy==name)&(signals.index>=START)&(signals.index<END)]
            if s=="USDJPY":signals=signals[session(signals.index)=="Tokyo"]
            denied=0;skips=0
            balances={c:7980.61 for c in market.COSTS};last={c:0 for c in balances};losses=dict.fromkeys(balances,0)
            for ts,r in signals.iterrows():
                stamp=int(ts.timestamp()*1000)
                if s=="US SP 500" and predict(dict(r,signal_ms=stamp),stamp)["recommendation"]!="ACCEPT":
                    denied+=1;continue
                q=market.quote_at(s,stamp)
                if not q:skips+=1;continue
                for cost in market.COSTS:
                    if stamp<=last[cost]:continue
                    path,reason=market.model_path(s,r,stamp,q,cost)
                    if not path:continue
                    v=market.engine._lot(spec,balances[cost]*.001*(.75 if losses[cost]>=2 else 1.),path["unit_risk"])
                    if not v:continue
                    net=v*path["net"];balances[cost]+=net;last[cost]=path["exit_ms"]
                    losses[cost]=losses[cost]+1 if net<0 else 0
                    trades.append(dict(symbol=s,strategy=name,signal_ms=stamp,volume=v,net_usd=net,**path))
            audit.append(dict(symbol=s,strategy=name,signals=len(signals),model_rejected=denied,no_quote=skips,ticks=observed,errors=errors,balances=balances))
            (OUT/"external_ticks.json").write_text(json.dumps(audit,indent=2))
            pd.DataFrame(trades).to_pickle(OUT/"external_closes.pkl")
    finally:market.archive.tile=real;market.archive.gold_history=gold;mt.shutdown()
if __name__=="__main__":run()
