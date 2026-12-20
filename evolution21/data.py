"""Frozen candidate universe and pre-decision features for the 2.1 study."""
from pathlib import Path
import numpy as np
import pandas as pd
from evolution20.portfolio import inputs,OLD,BASE,FROZEN
from evolution20.rules import ARMS,session
from strategy_lab.market import quote_at,CACHE
OUT=Path(__file__).resolve().parent/"results"
CORE=(FROZEN,BASE,ARMS[7])
IDS=["arm","symbol","signal_ms"]
CAT=["arm","symbol","strategy","regime","session"]
NUM=["minutes","side","quality","spread_stop","h1_direction","h4_direction","rel_return"]
def prepare():
    d=inputs()
    raw=pd.read_pickle(OLD/"opportunity_paths.pkl")
    raw=raw[(raw.symbol=="EURUSD")&raw.minutes.isin((15,30))&raw.strategy.isin(("momentum","pullback","compression_breakout","volatility_expansion"))].copy()
    raw["arm"]="liquid/"+raw.strategy+"/M"+raw.minutes.astype(str)+"/"+raw.symbol
    raw=raw[np.isin(session(pd.to_datetime(raw.signal_ms,unit="ms",utc=True)),["London","overlap","New York"])]
    d=pd.concat([d,raw],ignore_index=True)
    quote={}
    peer=pd.read_pickle(CACHE/'US SP 500_15.pkl').close.pct_change(4,fill_method=None)
    for symbol,g in d.groupby("symbol"):
        b=pd.read_pickle(CACHE/f'{symbol}_15.pkl').close.pct_change(4,fill_method=None)
        relative=(b-peer.reindex(b.index)).sort_index()
        for stamp in sorted(g.signal_ms.unique()):
            q=quote_at(symbol,int(stamp))
            ref=relative.asof(pd.Timestamp(stamp,unit="ms",tz="UTC"))
            quote[symbol,stamp]=(q[2]-q[1] if q else np.nan,ref)
    arr=np.array([quote[s,t] for s,t in zip(d.symbol,d.signal_ms)])
    d['spread_stop']=arr[:,0]/d.stop_distance;d['rel_return']=arr[:,1]
    d=d[~d.arm.str.startswith("liquid/")|(d.spread_stop*d.cost<=.12)].copy()
    d["session"]=session(pd.to_datetime(d.signal_ms,unit="ms",utc=True))
    assert not d.duplicated(IDS+["cost"]).any()
    d.to_pickle(OUT/"candidates.pkl")
if __name__=="__main__":prepare()
