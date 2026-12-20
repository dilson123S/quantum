"""Frozen M15/M30 shadow signal rules. Each index is the UTC time a bar closed."""
import numpy as np
import pandas as pd

STRATEGIES=("trend_following","momentum","pullback","structural_breakout","opening_range_breakout",
            "mean_reversion","compression_breakout","volatility_expansion","liquidity_sweep")
BASELINES=("baseline_momentum","baseline_reversion")
COLUMNS=["strategy","side","quality","stop_distance","target_r","hold_bars","regime",
         "symbol","minutes","trigger_timeframe","regime_transition","trend_state","volatility_state",
         "structure_state","h1_direction","h4_direction","accepted","reason"]


def _context(close, minutes, hours):
    groups=close.resample(f"{hours}h",label="right",closed="right",origin="epoch")
    series=groups.last().where(groups.count()==hours*60//minutes).dropna()
    ema=series.ewm(span=6,min_periods=6,adjust=False).mean()
    direction=np.sign(ema-ema.shift(2)).where(ema.shift(2).notna())
    return direction.reindex(close.index,method="ffill",tolerance=pd.Timedelta(hours=hours))


def _opening_range(bars, symbol, minutes):
    """Require the two/four complete half/quarter-hour bars in a fixed local initial hour."""
    if symbol in {"US SP 500","Wall Street 30","US Tech 100","XAUUSD","XAGUSD"}:
        zone,anchor="America/New_York",570
    else:
        zone,anchor="Europe/London",480
    local=bars.index.tz_convert(zone)
    day=pd.Series(local.date,index=bars.index)
    offset=local.hour*60+local.minute-anchor
    forming=(offset>0)&(offset<=60)
    count=pd.Series(forming,index=bars.index).groupby(day,sort=False).cumsum()
    # Cumulative extrema + ffill within each session avoid broadcasting a future range.
    high=bars.high.where(forming).groupby(day,sort=False).cummax().groupby(day,sort=False).ffill()
    low=bars.low.where(forming).groupby(day,sort=False).cummin().groupby(day,sort=False).ffill()
    return high,low,(offset>60)&(offset<=180)&(count==60//minutes)


def generate(bars,symbol,minutes,*,include_rejections=False):
    """Return independent simultaneous candidates; optional trigger vetoes retain intended direction."""
    if minutes not in (15,30):
        raise ValueError("Only M15 and M30 rules have been specified")
    if not isinstance(bars.index,pd.DatetimeIndex) or bars.index.tz is None:
        raise ValueError("Require timezone-aware bar-close index")
    if not bars.index.is_monotonic_increasing or bars.index.has_duplicates:
        raise ValueError("Require strictly chronological unique bars")
    b=bars.loc[:,["open","high","low","close"]].copy()
    b.index=b.index.tz_convert("UTC")
    if len(b)==0:
        return pd.DataFrame(columns=COLUMNS,index=b.index)
    if ((b.index.minute%minutes!=0)|(b.index.second!=0)|
            (b.index.microsecond!=0)|(b.index.nanosecond!=0)).any():
        raise ValueError("Timestamp is not aligned to a signal bar close")
    if (not np.isfinite(b.to_numpy()).all() or (b<=0).any().any()
            or (b.high<b.max(axis=1)).any() or (b.low>b.min(axis=1)).any()):
        raise ValueError("Invalid OHLC geometry")
    o,h,l,c=b.open,b.high,b.low,b.close
    prev=c.shift()
    tr=pd.concat([h-l,(h-prev).abs(),(l-prev).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/14,min_periods=14,adjust=False).mean().replace(0,np.nan)
    prior_atr=atr.shift()
    h1=_context(c,minutes,1)
    h4=_context(c,minutes,4)
    er=(c-c.shift(12)).abs()/c.diff().abs().rolling(12).sum().replace(0,np.nan)
    trend=pd.Series(np.select([(h1.eq(1)&h4.eq(1)),(h1.eq(-1)&h4.eq(-1))],
                              ["up","down"],default="range"),index=b.index)
    trend=trend.where((er>=.3)|trend.eq("range"),"range")
    fast=c.ewm(span=8,min_periods=8,adjust=False).mean()
    atrfrac=atr/c
    ranks=atrfrac.shift().rolling(96,min_periods=64)
    vlo,vhi=ranks.quantile(.25),ranks.quantile(.75)
    vol=pd.Series(np.select([atrfrac<=vlo,atrfrac>=vhi],["low","high"],default="normal"),index=b.index)
    ran=h.rolling(6).max()-l.rolling(6).min()
    compact=(ran<=2*prior_atr)&(vol!="high")
    expanding=(tr>1.5*prior_atr)&(vol!="low")
    structure=pd.Series(np.select([compact,expanding],["compression","expansion"],default="normal"),index=b.index)
    regime=trend+"/"+vol+"/"+structure
    transition=regime.ne(regime.shift())
    ready=(h1.notna()&h4.notna()&vhi.notna()&atr.notna()&er.notna())
    closepos=(c-l)/(h-l).replace(0,np.nan)
    body=c-o
    prior_hi=h.shift().rolling(12).max()
    prior_lo=l.shift().rolling(12).min()
    pivot=(h.shift()+l.shift())/2
    rows=[]
    def emit(name,long,short,go_long,go_short):
        long=long.fillna(False)
        short=short.fillna(False)
        side=pd.Series(np.select([long&~short,short&~long],[1,-1],default=0),index=b.index)
        ok=ready & ((side.eq(1)&go_long)|(side.eq(-1)&go_short))
        trigger=side.ne(0)
        selected=trigger if include_rejections else trigger&ok
        idx=b.index[selected]
        if len(idx)==0:
            return
        signed=side.loc[idx]
        conviction=((closepos.loc[idx]-.5)*signed+.5).fillna(.5).clip(0,1)
        score=(.5*conviction+.5*(body.abs()/atr).loc[idx].clip(0,1)).round(6)
        frame=pd.DataFrame(dict(strategy=name,side=signed,quality=score,stop_distance=1.25*atr.loc[idx],
            target_r=1.5,hold_bars=240//minutes,regime=regime.loc[idx],symbol=symbol,minutes=minutes,
            trigger_timeframe=f"M{minutes}",regime_transition=transition.loc[idx],trend_state=trend.loc[idx],
            volatility_state=vol.loc[idx],structure_state=structure.loc[idx],h1_direction=h1.loc[idx],
            h4_direction=h4.loc[idx],accepted=ok.loc[idx],reason=np.where(ok.loc[idx],"eligible",
            np.where(ready.loc[idx],"regime_veto","insufficient_context"))),index=idx)
        rows.append(frame)
    trend_up,trend_down=trend.eq("up"),trend.eq("down")
    # Reacceleration after the first two-bar slope increase within aligned H1/H4 drift.
    slope=(fast-fast.shift(2))/prior_atr
    emit("trend_following",(slope>.25)&(slope.shift()<=.25)&(c>h.shift()),
         (slope<-.25)&(slope.shift()>=-.25)&(c<l.shift()),trend_up,trend_down)
    # Same-side impulse pair, confirmed by the second close's location, on onset only.
    pair=(body/prior_atr>.4)&(body.shift()/prior_atr.shift()>.4)&(closepos>.75)
    neg=(body/prior_atr<-.4)&(body.shift()/prior_atr.shift()<-.4)&(closepos<.25)
    emit("momentum",pair&~pair.shift(fill_value=False),neg&~neg.shift(fill_value=False),
         (h1>0)&~compact,(h1<0)&~compact)
    emit("pullback",(l.shift()<fast.shift())&(c.shift()<fast.shift())&(c>fast)&(c>pivot),
         (h.shift()>fast.shift())&(c.shift()>fast.shift())&(c<fast)&(c<pivot),trend_up,trend_down)
    # Require breakout on preceding bar then a traded retest and a hold on current close.
    level_up,level_dn=prior_hi.shift(),prior_lo.shift()
    emit("structural_breakout",(prev>level_up)&(l<=level_up)&(c>level_up)&(body>0),
         (prev<level_dn)&(h>=level_dn)&(c<level_dn)&(body<0),h4>=0,h4<=0)
    orbhi,orblo,active=_opening_range(b,symbol,minutes)
    range_ok=((orbhi-orblo)/prior_atr).between(.75,4)
    emit("opening_range_breakout",active&(prev<=orbhi)&(c>orbhi)&(closepos>=.75),
         active&(prev>=orblo)&(c<orblo)&(closepos<=.25),
         range_ok&(h1>=0),range_ok&(h1<=0))
    mid=prev.rolling(20).median()
    emit("mean_reversion",(prev<mid.shift()-prior_atr.shift())&(c>=mid-prior_atr)&(body>0),
         (prev>mid.shift()+prior_atr.shift())&(c<=mid+prior_atr)&(body<0),
         trend.eq("range")&~expanding,trend.eq("range")&~expanding)
    inside=(h.shift()<h.shift(2))&(l.shift()>l.shift(2))
    emit("compression_breakout",inside&(c>h.shift(2)),inside&(c<l.shift(2)),
         compact.shift(fill_value=False)&(h4>=0),compact.shift(fill_value=False)&(h4<=0))
    full=body.abs()/tr.replace(0,np.nan)>.6
    emit("volatility_expansion",full&(body>0)&(c>h.shift())&(tr>1.6*prior_atr),
         full&(body<0)&(c<l.shift())&(tr>1.6*prior_atr),
         vol.eq("high")&~compact.shift(fill_value=False)&(h1>0),
         vol.eq("high")&~compact.shift(fill_value=False)&(h1<0))
    emit("liquidity_sweep",(l.shift()<level_dn)&(prev>level_dn)&(c>pivot)&(body>0),
         (h.shift()>level_up)&(prev<level_up)&(c<pivot)&(body<0),
         ~trend_down&~expanding,~trend_up&~expanding)
    sample=pd.Series((b.index.minute==0)&(b.index.hour%4==0),index=b.index)
    emit("baseline_momentum",sample&(body>0),sample&(body<0),ready,ready)
    emit("baseline_reversion",sample&(body<0),sample&(body>0),ready,ready)
    if not rows:
        return pd.DataFrame(columns=COLUMNS,index=b.index[:0])
    return pd.concat(rows).sort_index(kind="stable")[COLUMNS]
