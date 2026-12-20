"""Causal routing from closed M5 bars. The same function serves research and shadow."""
import numpy as np
import pandas as pd
from .feed import CRYPTOS

def resample(raw,minutes):
    grouped=raw.resample(f"{minutes}min",label="right",closed="left",origin="epoch")
    bars=grouped.agg(dict(open="first",high="max",low="min",close="last",spread="median",tick_volume="sum"))
    return bars[grouped.close.count()==minutes//5].copy()

def events(raw,symbol,btc):
    out=[]
    ctx=resample(raw,240).close
    trend=np.sign(ctx.ewm(span=6,min_periods=6).mean().diff(2))
    for minutes in (5,15,30,60):
        b=resample(raw,minutes);c=b.close
        prev=c.shift();tr=pd.concat([b.high-b.low,(b.high-prev).abs(),(b.low-prev).abs()],axis=1).max(axis=1)
        atr=tr.rolling(16).mean();mean=c.shift().rolling(24).mean();z=(c-mean)/c.shift().rolling(24).std().replace(0,np.nan)
        drift=c.diff(12);eff=drift.abs()/c.diff().abs().rolling(12).sum().replace(0,np.nan)
        context=trend.reindex(b.index,method="ffill",tolerance=pd.Timedelta(hours=4))
        vol=atr/atr.shift().rolling(48).median()
        hi=b.high.shift().rolling(20).max();lo=b.low.shift().rolling(20).min()
        breakout=(c>hi).astype(int)-(c<lo).astype(int)
        trending=eff>.42;flat=eff<.28
        reversal=-np.sign(z).where(flat & (z.abs()>1.9)&(vol<1.3),0)
        directional=np.sign(drift).where(trending & (np.sign(drift)==context)&(z.abs()<2.8),0)
        expanding=breakout.where((vol.shift()<1)&(tr>1.35*atr),0)
        if symbol in CRYPTOS:
            rules={"momentum":directional,"pullback":context.where((context*c.diff()>0)&(context*c.diff().shift()<0)&((prev-mean).abs()<atr),0),
                   "mean_reversion":reversal,"breakout":breakout.where(trending & (breakout==context),0),"expansion":expanding}
            if symbol!="BTCUSD":
                ref=resample(btc,minutes).close.pct_change(12).reindex(b.index)
                rel=c.pct_change(12)-ref
                rules["relative_strength"]=directional.where((np.sign(rel)==directional)&(rel.abs()>atr/c),0)
            rules["weekend_momentum"]=directional.where(b.index.dayofweek>=5,0)
        else:
            rules={"stat_reversion":reversal,"stat_momentum":np.sign(drift).where(trending & (eff.shift()<=.42),0),
                   "regime_change":np.sign(drift).where((vol>1.4)&(vol.shift()<=1.4)&trending,0),
                   "transition":np.sign(c.diff()).where((c.diff()*c.diff().shift()>0)&(eff>.55)&(eff.shift()<=.55),0)}
            if symbol.startswith("Range Break"):rules["range_break"]=breakout
            else:rules["expansion"]=expanding
        for name,side in rules.items():
            # Route shorter horizons to transitions and longer horizons to trend/range research.
            if minutes in (5,30) and name not in ("expansion","transition","pullback","relative_strength"):continue
            side=side.fillna(0)
            mask=(side!=0)&(side!=side.shift())&atr.gt(0)&context.notna()&vol.notna()
            if not mask.any():continue
            stop=pd.Series(np.where(side>0,c-b.low.rolling(4).min(),b.high.rolling(4).max()-c),index=c.index)
            stop=np.maximum(stop,1.25*atr)
            g=pd.DataFrame(dict(symbol=symbol,market="crypto" if symbol in CRYPTOS else "synthetic",strategy=name,
                minutes=minutes,side=side,dist=stop,atr=atr,eff=eff,vol=vol,z=z,context=context,close=c,spread_points=b.spread,
                weekend=b.index.dayofweek>=5),index=b.index)[mask]
            g["ms"]=g.index.as_unit("ms").asi8;g["arm"]=symbol+"/"+name+"/M"+str(minutes)
            out.append(g)
    return pd.concat(out).sort_values(["ms","arm"]) if out else pd.DataFrame()
