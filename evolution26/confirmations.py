"""Advisory structure probes; inputs are closed bars only."""
import numpy as np

def structure(b,side):
    w=b.tail(40)
    if len(w)<24:return {}
    h=w.high.to_numpy();l=w.low.to_numpy();c=w.close.to_numpy()
    def pivots(values,sign):
        v=sign*values[:-1]
        return [values[i] for i in range(2,len(v)-2) if v[i]>max(v[i-2:i]) and v[i]>max(v[i+1:i+3])]
    highs,lows=pivots(h,1),pivots(l,-1)
    trend=None;hh=hl=None
    if len(highs)>=2 and len(lows)>=2:
        hh=int(np.sign(highs[-1]-highs[-2]));hl=int(np.sign(lows[-1]-lows[-2]))
        trend=hh if hh==hl else 0
    br=1 if highs and c[-2]<=highs[-1]<c[-1] else -1 if lows and c[-2]>=lows[-1]>c[-1] else 0
    failed=bool(h[-1]>max(h[-21:-1]) and c[-1]<=max(h[-21:-1])) if side==1 else bool(l[-1]<min(l[-21:-1]) and c[-1]>=min(l[-21:-1]))
    return dict(high_step=hh,low_step=hl,trend=trend,break_side=br,
        break_type="CHoCH" if br and trend==-br else "BOS" if br and trend==br else None,
        failed_break=failed,support=float(min(l[-21:-1])),resistance=float(max(h[-21:-1])),
        pivot_low=float(lows[-1]) if lows else None,pivot_high=float(highs[-1]) if highs else None,
        prior_levels=[float(v) for v in (highs if side==1 else lows)],
        previous_close=float(c[-2]),immediate_momentum=float(side*(c[-1]-c[-4])),
        acceleration=float(side*((c[-1]-c[-4])-(c[-2]-c[-5]))))

def evaluate(f,raw,btc,frame=None,point=None):
    from .router import resample
    import pandas as pd
    at=pd.Timestamp(f["ms"],unit="ms",tz="UTC");side=int(f["side"])
    b=resample(raw,int(f["minutes"])).loc[:at]
    if b.empty or b.index[-1]!=at:return {}
    st=structure(b,side)
    if not st:return {}
    btc5=resample(btc,5).loc[:at].close
    btc_ok=len(btc5)>=4 and btc5.index[-1]==at and btc5.index[-4]==at-pd.Timedelta(minutes=15)
    last=b.iloc[-1];history=b.iloc[:-1].tail(20);dist=f["dist"];atr=f["atr"]
    room=side*((st["resistance"] if side==1 else st["support"])-last.close)
    wick=last.high-last.close if side==1 else last.close-last.low
    traded=(frame or {}).get("instruments",{}).get(f["symbol"],{})
    relative=traded.get("relative_btc",{}).get("15")
    btc_change=side*(btc5.iloc[-1]-btc5.iloc[-4]) if btc_ok else None
    pair=b.close.pct_change().rename("own").to_frame().join(resample(btc,int(f["minutes"])).loc[:at].close.pct_change().rename("btc")).dropna().tail(24)
    corr=float(pair.own.corr(pair.btc)) if len(pair)>=20 else None
    quote=(frame or {}).get("quotes",{}).get(f["symbol"],{})
    bid,ask=quote.get("bid"),quote.get("ask")
    spread=(ask-bid if isinstance(bid,(int,float)) and isinstance(ask,(int,float)) and
            np.isfinite(bid) and np.isfinite(ask) and 0<bid<=ask else None)
    if not quote.get("ms") or not f["ms"]-30000<=quote["ms"]<f["ms"]+180000:spread=None
    if spread is not None and (not np.isfinite(spread) or spread<0):spread=None
    # Candle spread is a distinct measurement, never an executable-quote fallback.
    quote_entry=quote.get("ask" if side==1 else "bid")
    executable_ratio=None
    if spread is not None and quote_entry and point and quote.get("tick_size"):
        from math import floor,ceil
        grid=quote["tick_size"]
        stop=(floor if side==1 else ceil)((quote_entry+side*point-side*dist)/grid)*grid
        effective=(quote_entry-stop)*side
        if effective>0:executable_ratio=spread/effective
    family=f["strategy"]
    resumption=side*(last.close-st["previous_close"])>0
    adverse_previous=side*(b.close.iloc[-2]-b.close.iloc[-3])<0
    base=b.close.iloc[:-1].tail(24).mean()
    pullback_depth=abs(b.close.iloc[-2]-base)/atr
    if family=="pullback":
        specialized=dict(trend_aligned=f["context"]*side>0,depth_within_atr=pullback_depth<1,
            counterimpulse_ended=bool(adverse_previous and resumption),resumed=bool(resumption and st["immediate_momentum"]>0),
            price_near_equilibrium=abs(last.close-base)<=atr,retest_level=base,mtf_conflict=traded.get("contradiction"))
    elif family in ("breakout","expansion"):
        ranges=np.maximum(history.high-history.low,(history.high-history.close.shift()).abs())
        specialized=dict(prior_compression=bool(ranges.tail(4).mean()<ranges.mean()),
            broke_level=side*(last.close-(st["resistance"] if side==1 else st["support"]))>0,
            accelerating=st["acceleration"]>0,failed_break=st["failed_break"],
            extended=abs(last.close-base)>2*atr,retest_level=st["resistance"] if side==1 else st["support"],
            continuation=bool(resumption and not st["failed_break"] and wick<=.65*atr))
    elif family=="mean_reversion":
        specialized=dict(equilibrium=float(base),deviation_z=f.get("z"),opposite_wick_atr=(last.close-last.low if side==1 else last.high-last.close)/atr,
            sideways=f.get("eff",1)<.28,trend_expansion_risk=f["vol"]>=1.3,reversal_confirmed=bool(resumption))
    else:
        specialized=dict(own_momentum=st["immediate_momentum"],relative_15=relative,divergent=traded.get("diverges"),
            market_breadth=(frame or {}).get("breadth"),correlation=float(corr) if corr is not None and np.isfinite(corr) else None,
            persistence=float((b.close.diff().tail(4)*side>0).mean()))
    specialized={k:(v.item() if isinstance(v,np.generic) else v) for k,v in specialized.items()}

    ema=b.close.ewm(span=24,adjust=False).mean().iloc[-2]
    depth=abs(b.close.iloc[-2]-ema)/atr if f["strategy"]=="pullback" else None
    return dict(structure=st,family=family,specialized=specialized,measurements=dict(quote_ms=quote.get("ms"),bid=quote.get("bid"),ask=quote.get("ask"),spread_price=spread,
        bar_spread_price=None if point is None else f["spread_points"]*point,tick_volume_ratio=float(last.tick_volume/max(1,history.tick_volume.median())),
        order_book_depth=None,relative_btc_15=relative,btc_correlation=corr if corr is not None and np.isfinite(corr) else None,
        pullback_depth_atr=depth,target_room_r=room/dist,wick_atr=wick/atr,spread_stop=executable_ratio,projected_sl=stop if executable_ratio is not None else None,
        volatility_ratio=f["vol"]),confirmations=dict(
        room_to_prior_extreme=bool(room>=1.6*dist),small_rejection_wick=bool(wick<=.65*atr),
        tick_activity_above_median=bool(last.tick_volume>=history.tick_volume.median()),
        shallow_pullback=None if depth is None else bool(depth<=.5),
        relative_alignment=None if relative is None or f["symbol"]=="BTCUSD" else bool(side*relative>0),
        correlated_BTC_conflict_absent=None if not btc_ok or corr is None or not np.isfinite(corr) or f["symbol"]=="BTCUSD" else not (corr>=.7 and btc_change<0),
        spread_below_tenth_stop=None if executable_ratio is None else bool(executable_ratio<=.1+1e-12),
        aligned_H4=f["context"]*side>0,positive_momentum=st["immediate_momentum"]>0,
        accelerating=st["acceleration"]>0,no_failed_break=not st["failed_break"],
        aligned_swings=None if st["trend"] is None else st["trend"]==side,
        aligned_BTC=bool(side*(btc5.iloc[-1]-btc5.iloc[-4])>0) if btc_ok else None),
        authority="shadow_only",version="confirmations-v2")

# Sealed with the natural signal. Anchors use only completed native candles.
THESIS_RULES = {
    "expansion": "broken range must hold and range expansion must continue",
    "breakout": "price must hold outside the broken range after a retest",
    "pullback": "the retracement must hold its swing and resume the prevailing trend",
    "momentum": "directional drift must persist above/below its launch close",
    "weekend_momentum": "weekend drift must persist with directional follow-through",
    "relative_strength": "directional drift and the original relative advantage must persist",
    "mean_reversion": "the turning extreme must hold on the way back to equilibrium",
    "reversal": "the reversal extreme must hold and price must follow through",
}

def entry_thesis(b, family, side, arm, bar, phase, expected_r, broken=None, reason=None):
    if family not in THESIS_RULES or side not in (-1,1) or len(b)<24:
        return None
    if int(b.index[-1].timestamp()*1000)!=bar:
        return None
    edge=b.low if side==1 else b.high
    if family in ("breakout","expansion"):
        level=broken
        anchor="broken_range"
    elif family=="pullback":
        level=(edge.iloc[-2:].min() if side==1 else edge.iloc[-2:].max())
        anchor="retracement_extreme"
    elif family in ("reversal","mean_reversion"):
        level=edge.iloc[-1]
        anchor="signal_extreme"
    else:
        level=b.close.iloc[-2]
        anchor="last_close_before_resumption"
    if level is None or not np.isfinite(level) or level<=0:return None
    mom=side*(b.close.iloc[-1]-b.close.iloc[-4])
    prev=side*(b.close.iloc[-4]-b.close.iloc[-7])
    reasons={
        "expansion":"range expansion and close through the previous extreme",
        "pullback":"H4 bias resumed after an opposing close near the rolling mean",
        "breakout":"20-bar break aligned with H4 and directional efficiency",
        "momentum":"12-bar drift aligned with H4 and directional efficiency",
        "weekend_momentum":"weekend drift aligned with H4 and directional efficiency",
        "relative_strength":"directional drift and 12-bar outperformance in the signal direction versus BTC",
        "mean_reversion":"extreme deviation in a low-efficiency range",
        "reversal":"confirmed turn from a structural extreme",
    }
    return dict(version="entry-thesis-v1",family=family,arm=arm,bar=int(bar),side=int(side),
        level=float(level),anchor=anchor,reason=reason or reasons[family],continuation=THESIS_RULES[family],
        resumption_origin=float(b.close.iloc[-2]) if family=="pullback" and side*(b.close.iloc[-1]-b.close.iloc[-2])>0 else None,
        phase=phase,momentum_price=float(mom),acceleration_price=float(mom-prev),
        expected_net_r=expected_r,signal_close=float(b.close.iloc[-1]),authority="consultative")

def timing_paths(q,f,plan,probe,spec,entry,until,bar_context):
    """Fixed shadow entry rules, original absolute protections, common expiry."""
    from .feed import FEE_RATE
    side=int(f["side"]);stop=plan["stop"];target=plan["target"];entry_px=plan["entry"]
    times=q["time_msc"];prices=q["ask" if side==1 else "bid"];marks=q["bid" if side==1 else "ask"]
    t0=int(np.searchsorted(times,entry,side="left"));expiry=entry+3600000
    if t0>=len(times) or times[-1]<expiry or times[t0]-entry>60000:return {}
    horizon=int(np.searchsorted(times,expiry))
    if np.diff(np.r_[entry,times[t0:horizon+1]]).max()>60000:return {}
    indices=np.arange(t0,min(len(q),int(np.searchsorted(times,entry+300000,side="right"))))
    structure=probe["structure"];level=structure["resistance" if side==1 else "support"]
    level=level if f["strategy"] in ("breakout","expansion") else structure["support" if side==1 else "resistance"]
    anchored_ok=side*(entry_px-stop)>0 and side*(target-entry_px)>0
    if not anchored_ok:return {name:dict(status="geometry_error",reason="invalid_original_levels",net_unit=None)
        for name in ("IMMEDIATE","CONFIRM","RETEST","BETTER_PRICE","IMPULSE_END","INVALIDATE")}
    specialized=probe.get("specialized",{})
    level=specialized.get("retest_level",level)
    result={}
    for name in ("IMMEDIATE","CONFIRM","RETEST","BETTER_PRICE","IMPULSE_END","INVALIDATE"):
        fill=None;reason="expired"
        for i in indices:
            price=entry_px if name=="IMMEDIATE" else float(prices[i])
            if name!="IMMEDIATE" and times[i]<=entry:continue
            if min(side*(price-stop),side*(target-price),side*(marks[i]-stop),side*(target-marks[i]))<=0:
                reason=("stop_crossed_before_fill" if side*(marks[i]-stop)<=0 else
                        "target_crossed_before_fill" if side*(target-marks[i])<=0 else "requested_price_outside_bracket");break
            bar=(int(times[i])-1)//300000*300000;c=bar_context(bar)
            if name!="IMMEDIATE" and not c["intact"]:reason="invalid_structure";break
            rebound=c["improving"] and c["momentum_atr"]>0
            confirmation=c["favorable"]
            if specialized:
                if f["strategy"]=="pullback":
                    confirmation=c["intact"] and rebound and side*(price-structure["previous_close"])>=0
                elif f["strategy"] in ("expansion","breakout"):
                    confirmation=c["intact"] and side*(price-level)>=0 and not c["exhaustion"]
                elif f["strategy"]=="mean_reversion":
                    confirmation=rebound and side*(price-specialized["equilibrium"])<0
                else:
                    confirmation=confirmation and specialized.get("persistence",0)>=.5
            decision=(name=="IMMEDIATE" or name=="CONFIRM" and bar>entry and confirmation
                or name=="RETEST" and abs(price-level)<=.1*f["atr"] and side*(price-entry_px)<=0
                or name=="BETTER_PRICE" and side*(entry_px-price)>=.15*abs(entry_px-stop)
                or name=="IMPULSE_END" and bar>entry and rebound or name=="INVALIDATE" and c["intact"])
            if decision and (name=="IMMEDIATE" or side*(price-entry_px)<=0):
                fill=i;break
        if fill is None:
            result[name]=dict(net_unit=0.,reason=reason,status="expired" if reason=="expired" else "invalidated",last_ms=int(times[i]));continue
        start=entry_px if name=="IMMEDIATE" else float(prices[fill])
        m=marks[fill:horizon+1]
        hits=np.flatnonzero(((m-stop)*side<=0)|((m-target)*side>=0))
        j=fill+int(hits[0]) if len(hits) else horizon
        net=(float(marks[j])-start)*side*spec.trade_contract_size-start*spec.trade_contract_size*FEE_RATE
        result[name]=dict(status="filled",net_unit=net,entry_ms=int(times[fill]),price=start,exit_ms=int(times[j]),
            reason="SL" if (marks[j]-stop)*side<=0 else "TP" if (marks[j]-target)*side>=0 else "TIME60")
    for alt in result.values():
        alt["missed_gain"]=alt["status"]!="filled" and result["IMMEDIATE"]["net_unit"]>0
        alt["avoided_loss"]=alt["status"]!="filled" and result["IMMEDIATE"]["net_unit"]<0
    return result
