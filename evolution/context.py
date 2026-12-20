"""Point-in-time context and separate post-close evidence for Evolution."""
from collections.abc import Mapping
import math

import numpy as np
import pandas as pd

H = 3600000
DAY = 24 * H
ASSETS = {"XAUUSD":"metals", "XAGUSD":"metals", "EURUSD":"fx", "GBPUSD":"fx",
          "USDJPY":"fx", "US Tech 100":"US indices", "US SP 500":"US indices", "Wall Street 30":"US indices"}


def enrich(features, bars):
    """bars indexed by H1 close. UTC daily aggregates become available at next midnight."""
    price=bars.close
    features["momentum_3_closed_bars"]=price.pct_change(3,fill_method=None)
    features["momentum_12_closed_bars"]=price.pct_change(12,fill_method=None)
    features["h1_structure"]=np.select([features.breakout_up,features.breakout_down,features.failed_break],
                                         ["breakout_up","breakout_down","failed_break"],default="inside_range")
    features["range_high_before_bar"]=bars.high.shift().rolling(20).max()
    features["range_low_before_bar"]=bars.low.shift().rolling(20).min()
    day=((bars.index-1)//DAY+1)*DAY
    daily=price.groupby(day).last().sort_index().iloc[1:]
    daily_trend=np.sign(daily-daily.ewm(span=5,min_periods=5,adjust=False).mean())
    features["d1_close_utc"]=daily.reindex(features.index,method="ffill")
    features["d1_return_utc"]=daily.pct_change(fill_method=None).reindex(features.index,method="ffill")
    features["d1_trend_utc"]=daily_trend.reindex(features.index,method="ffill")
    features["d1_available_ms"]=pd.Series(daily.index,index=daily.index).reindex(features.index,method="ffill")
    features["d1_basis"]="previous closed UTC days from observed H1 bars"
    hours=(features.index//H)%24
    features["session_utc"]=np.select([hours<7,hours<13,hours<17,hours<21],
        ["00-07 UTC","07-13 UTC","13-17 UTC","17-21 UTC"],default="21-24 UTC")
    return features


def correlated_exposure(symbol, side, positions, bars_by_symbol, decision_ms):
    """Empirical Pearson correlation on up to 120 aligned, closed one-hour returns."""
    def returns(name):
        frame=bars_by_symbol.get(name)
        if frame is None or frame.empty:
            return pd.Series(dtype=float)
        x=frame.loc[frame.time+H<=decision_ms,["time","close"]].sort_values("time")
        x=x.drop_duplicates("time",keep=False).set_index("time").close
        return x.pct_change(fill_method=None).where(x.index.to_series().diff()==H).tail(120)
    def val(pos,key,default=None):
        return pos.get(key,default) if isinstance(pos,Mapping) else getattr(pos,key,default)
    own=returns(symbol)
    result=[]
    for p in positions or ():
        peer=val(p,"symbol")
        if not peer:
            continue
        kind=val(p,"type")
        peer_side=1 if kind==0 else -1 if kind==1 else val(p,"side")
        paired=pd.concat([own,returns(peer)],axis=1).replace([np.inf,-np.inf],np.nan).dropna()
        corr=paired.iloc[:,0].corr(paired.iloc[:,1]) if len(paired)>=24 and paired.nunique().min()>1 else None
        corr=float(corr) if corr is not None and math.isfinite(corr) else None
        result.append(dict(symbol=peer,volume=val(p,"volume"),side=peer_side,magic=val(p,"magic"),
                           shared_asset_class=ASSETS.get(symbol)==ASSETS.get(peer) if symbol in ASSETS and peer in ASSETS else None,
                           paired_hours=len(paired),correlation=corr,signed_correlation=(
                               corr*side*peer_side if corr is not None and side in (-1,1) and peer_side in (-1,1) else None)))
    return dict(asof_ms=decision_ms,inventory_known=positions is not None,positions=result,
                basis="account positions observed before decision; paired H1 returns, minimum 24 of latest 120")


def exit_context(features, feature_book, exit_ms):
    """Only for outcome evidence. A failed directional break requires a later close back inside."""
    start=features.get("time")
    if start is None or feature_book is None or feature_book.empty:
        return {}
    path=feature_book.loc[(feature_book.index>start)&(feature_book.index<=exit_ms)].sort_index()
    known=feature_book.loc[(feature_book.index>=start)&(feature_book.index<=exit_ms)].sort_index()
    result={}
    if not known.empty and exit_ms-int(known.index[-1])<H:
        result.update(exit_regime=known.regime.iloc[-1],exit_regime_bar_ms=int(known.index[-1]))
    side=features.get("side")
    key="range_high_before_bar" if side==1 else "range_low_before_bar"
    level=features.get(key)
    broke=features.get("breakout_up" if side==1 else "breakout_down")
    if side in (-1,1) and broke and level is not None and not path.empty:
        reversal=path.loc[(path.close-float(level))*side<=0]
        if not reversal.empty:
            result["failed_break_after_entry"]=dict(level=level,observed_ms=int(reversal.index[0]),
                                                     close=float(reversal.close.iloc[0]))
    return result
