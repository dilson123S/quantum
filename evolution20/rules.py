"""Fixed 2.0 candidates. Closed bars only. No broker transport."""
from pathlib import Path
import numpy as np
import pandas as pd
from strategy_lab import market
from strategy_lab.signals import _context

OUT=Path(__file__).resolve().parent/"results"
BASE="mean_reversion/M30/US Tech 100"
ARMS=("compression_breakout/M30/US Tech 100","momentum/M15/US SP 500","momentum/M15/US Tech 100",
      "momentum/M30/Wall Street 30","relative_strength/M15/US Tech 100","micro_speed/M5/EURUSD",
      "session_pullback/M60/USDJPY","session_expansion/M15/USDJPY","pullback/M15/US Tech 100")
def session(index):
    index=pd.DatetimeIndex(index)
    lh=index.tz_convert("Europe/London").hour
    nh=index.tz_convert("America/New_York").hour
    th=index.tz_convert("Asia/Tokyo").hour
    l=(lh>=8)&(lh<16);n=(nh>=9)&(nh<16);a=(th>=9)&(th<15)
    return np.select([l&n,l,n,a],["overlap","London","New York","Tokyo"],default="other")

def signals(b,peer,arm):
    name,m,symbol=arm.split("/");minutes=int(m[1:])
    c=b.close;side=np.sign(c-c.shift());atr=pd.concat([b.high-b.low,(b.high-c.shift()).abs(),(b.low-c.shift()).abs()],axis=1).max(axis=1).rolling(14).mean()
    h4=_context(c,minutes,4);h1=_context(c,minutes,1);span=c.ewm(span=12,adjust=False).mean()
    sess=session(b.index)
    if name=="micro_speed":
        move=c.diff()/atr.shift()
        trigger=(move.abs()>.7)&(b.tick_volume>b.tick_volume.shift().rolling(24).median()*1.5)&(b.spread<atr.shift()*.12)&(side==h1)&(sess=="overlap")
    elif name=="relative_strength":
        diff=c.pct_change(4)-peer.close.reindex(c.index).pct_change(4,fill_method=None)
        side=np.sign(diff)
        trigger=(diff.abs()>diff.shift().rolling(48).std())&(side==h1)&(side==np.sign(c.diff(4)))&np.isin(sess,["New York","overlap"])
    else:
        side=h4
        trigger=((c-span)*side>0)&((c.shift()-span.shift())*side<=0)&(sess=="Tokyo")
    on=trigger&~trigger.shift(fill_value=False)&atr.gt(0)&side.isin([-1,1])
    quality=(c.diff().abs()/atr).clip(0,1)
    return pd.DataFrame(dict(side=side,stop_distance=1.25*atr,target_r=1.5,hold_bars=max(1,120//minutes),
        quality=quality,minutes=minutes,symbol=symbol,strategy=name,arm=arm,
        regime=np.where(h4==side,"aligned","mixed")),index=c.index)[on]

def build():
    bounds=np.array(market.archive.BOUNDS); rows=[]
    for arm in ARMS[4:7]:
        name,m,s=arm.split("/");minutes=int(m[1:])
        if minutes==5:b=market.bars_for(s,5)
        else:
            b=pd.read_pickle(market.CACHE/f"{s}_15.pkl")
            if minutes==60:
                g=b.resample("1h",closed="right",label="right")
                b=g.agg(dict(open="first",high="max",low="min",close="last"))
                b=b[g.close.count()==4]
        peer=pd.read_pickle(market.CACHE/"US SP 500_15.pkl") if name=="relative_strength" else None
        for ts,row in signals(b,peer,arm).iterrows():
            stamp=int(ts.timestamp()*1000);fold=int(bounds.searchsorted(stamp,side="right")-1)
            if not 0<=fold<4 or not bounds[fold]+7*market.DAY<=stamp<bounds[fold+1]-7*market.DAY:continue
            q=market.quote_at(s,stamp)
            if q:
                for cost in market.COSTS:
                    path,_=market.model_path(s,row,stamp,q,cost)
                    if path:rows.append(dict(row,signal_ms=stamp,fold=fold,**path))
    pd.DataFrame(rows).to_pickle(OUT/"new_paths.pkl")
if __name__=="__main__":build()

