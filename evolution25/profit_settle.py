"""Label sealed Nasdaq actions using subsequent executable quotes, with no order authority."""
import math

import numpy as np
import pandas as pd

from evolution22.exits import closed_features
from evolution24.memory import ROOT, obj
from specialist_lab import observer as obs
from strategy_lab.market import archive, engine


def settle(mt, row, cp):
    ctx, meta, outcome = map(obj, (cp["context"], row["entry_meta"], row["outcome"]))
    side = obj(row["features"])["side"]
    symbol, entry = row["symbol"], row["entry_price"]
    spec = archive.SPECS[symbol]
    tick = spec["trade_tick_size"]
    minimum = max(tick, spec["trade_stops_level"] * spec["point"])
    risk = abs(entry - row["stop"])
    target = row["target"]
    seal = cp["sealed_ms"]
    ts, bid, ask = obs.ticks(mt, symbol, seal + 1, min(obs.now()-2000, row["deadline_ms"]+86400000))
    if not len(ts) or ts[0]-seal >= 180000 or ts[0] >= row["exit_ms"]:
        return {"coverage":"no_timely_executable_quote"}
    marks = bid if side == 1 else ask
    result = {"HOLD":outcome["r"]}
    def value(i, reason):
        price = marks[i] - side * spec["point"] * {"SL":2,"TP":0,"MARKET":1}[reason]
        net = side*(price-entry)*engine.scale(spec,price)-meta["fee"]+engine.funding(meta,spec,int(ts[i]),price)
        return float(net/meta["risk"])
    result["CLOSE"] = value(0,"MARKET")
    if ctx.get("volume"):
        from evolution24.models import can_half
        if can_half(ctx["volume"],ctx["volume_min"],ctx["volume_step"]):
            result["CLOSE_PARTIAL"] = .5*(result["CLOSE"]+result["HOLD"])
    signed = side*marks
    last = ts.searchsorted(row["exit_ms"],side="left")
    stop = side*row["stop"]
    extension_stop = math.ceil((side*entry + .5*risk)/tick-1e-8)*tick
    if ctx["threshold_r"]>=1 and signed[0]-extension_stop>=minimum:
        ext_target = side*round((target + side*.5*risk)/tick)*tick
        hits = np.flatnonzero((signed[1:]<=extension_stop)|(signed[1:]>=ext_target)|(ts[1:]>=row["deadline_ms"]))
        if not len(hits):
            if obs.now() < row["deadline_ms"]+86400000:return None
            result["extension_coverage"]="no_terminal_quote"
        else:
            i=int(hits[0])+1
            result["EXTEND"]=value(i,"SL" if signed[i]<=extension_stop else "TP" if signed[i]>=ext_target else "MARKET")
    path=ROOT/"specialist_lab/prospective"/(symbol+"_bars.pkl")
    if last and path.exists():
        bars=closed_features(pd.read_pickle(path))
        if bars.empty or bars.index[0].timestamp()*1000>seal or bars.index[-1].timestamp()*1000+900000<row["exit_ms"]:
            return dict(result,structure_coverage="incomplete")
        levels=np.full(last,stop)
        exhausted=False
        for stamp,bar in bars.iterrows():
            ms=int(stamp.timestamp()*1000)
            if not seal<=ms<row["exit_ms"]:continue
            i=ts.searchsorted(ms)
            if i>=last or ts[i]-ms>=180000:continue
            pivot=(bar.previous_low if side==1 else bar.previous_high)*side
            if np.isfinite(pivot) and signed[i]-pivot>=minimum:
                levels[i]=max(levels[i],math.floor(pivot/tick+1e-8)*tick)
            wick=bar.high-bar.close if side==1 else bar.close-bar.low
            width=bar.high-bar.low
            if not exhausted and width>1.5*bar.median_range and wick>.5*width and max(ctx["peak_r"],(signed[:i+1].max()-side*entry)/risk)>=.5:
                j=ts.searchsorted(ts[i],side="right")
                if j<last:result["EXHAUSTION"]=value(j,"MARKET")
                exhausted=True
        hits=np.flatnonzero(signed[1:last]<=np.maximum.accumulate(levels)[:-1])
        result["STRUCTURAL_TRAIL"]=value(int(hits[0])+1,"SL") if len(hits) else result["HOLD"]
        result.setdefault("EXHAUSTION",result["HOLD"])
    return result
