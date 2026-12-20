"""Price sealed alternative advice at the first subsequent tick, after the reference path matures."""
from types import SimpleNamespace

import numpy as np
import pandas as pd

from evolution22.exits import closed_features
from specialist_lab import observer as obs
from strategy_lab.market import archive, engine
from strategy_lab.portfolio import MONEY
from .memory import B1, NASDAQ, ROOT, obj
from .trajectories import policy_paths


def context_triggers(symbol,side,ts):
    path=ROOT/"specialist_lab/prospective"/(symbol+"_bars.pkl")
    if not path.exists():return {}
    bars=closed_features(pd.read_pickle(path))
    clocks=bars.index.as_unit("ms").asi8
    if not len(clocks) or clocks[0]>ts[0] or clocks[-1]+900000<ts[-1]:
        return {}
    subset=bars.loc[(clocks>=ts[0])&(clocks<=ts[-1])]
    stamps=subset.index.as_unit("ms").asi8
    ix=ts.searchsorted(stamps)
    valid=(ts[ix]-stamps<180000)&(ix<len(ts)-1)
    broken=subset.close<subset.previous_low if side==1 else subset.close>subset.previous_high
    turned=(subset.previous_state!=-side)&(subset.state==-side)
    return {"INVALIDATION":ix[valid&broken.to_numpy()],"DETERIORATION":ix[valid&turned.to_numpy()]}


def sampled_curve(mt,row,meta,side):
    curve=[]
    start=meta["source_ms"]; end=row["exit_ms"]
    width=86400000;diff=abs(row["entry_price"]-row["stop"])
    while start<=end:
        stop=min(end,(start//width+1)*width-1)
        ticks,bid,ask=obs.ticks(mt,row["symbol"],start,stop)
        if len(ticks):
            moves=side*((bid if side==1 else ask)-row["entry_price"])/diff
            indices=np.unique(np.r_[np.linspace(0,len(ticks)-1,min(24,len(ticks)),dtype=int),
                                    np.argmax(moves),np.argmin(moves)])
            curve.extend(dict(ms=int(ticks[i]),r=float(moves[i])) for i in indices)
        start=stop+1
    return curve


def review_path(mt,db,row):
    f=obj(row["features"]);pred=obj(row["prediction"]);o=obj(row["outcome"]);meta=obj(row["entry_meta"])
    arm=row["strategy"];sym=row["symbol"];side=f["side"];risk=meta["risk"]
    report=dict(origin="prospective_hypothetical",unit="per_reference_lot",source_action=row["decision"],
                entry_prediction=pred.get("action"),reference_net_r=o["r"],checkpoints=[],entry={},
                feasibility="requiere presupuesto, margen y admisión en cartera para sumar USD")
    report["trajectory"]=sampled_curve(mt,row,meta,side)
    report["entry"]={"IMMEDIATE":o["r"],"REJECT":0.}
    checkpoints=db.execute("SELECT * FROM exit_predictions WHERE id=? ORDER BY sealed_ms",(row["id"],)).fetchall()
    if arm!=B1 and not checkpoints:return report
    # Entry waits expire after 15 minutes. The existing bracket and expiry then give the
    # same terminal tick whenever the new trigger precedes the original exit.
    end=min(row["exit_ms"]-1,row["signal_ms"]+900000) if arm==B1 else row["exit_ms"]
    ts,b,a=obs.ticks(mt,sym,meta["source_ms"],end)
    if not len(ts):return dict(report,coverage="missing_ticks")
    spec=archive.SPECS[sym];point=spec["point"];grid=spec["trade_tick_size"]
    initial=meta["entry_price"];dist=abs(initial-row["stop"])
    if arm==B1:
        entries=np.round(((a if side==1 else b)+side*point)/grid)*grid
        offset=(entries-initial)*side/dist
        for action,cut in (("WAIT_CONFIRM",.1),("WAIT_PULLBACK",-.15),("BETTER_PRICE",-.25)):
            hit=(offset>=cut if cut>0 else offset<=cut)&(ts>row["entry_ms"])
            indices=np.flatnonzero(hit)
            if not len(indices):
                report["entry"][action]=dict(state="expired_or_no_tick",net_r=None)
                continue
            i=indices[0];price=entries[i];mid=(a[i]+b[i])*.5
            if min(side*(price-row["stop"]),side*(row["target"]-price))<max(grid,point*spec["trade_stops_level"]):
                report["entry"][action]=dict(state="invalid_geometry");continue
            # Hold the gold fee reference fixed to the value known at the original decision.
            fee=meta["fee"]*mid*engine.scale(spec,mid)/(meta["mid"]*engine.scale(spec,meta["mid"]))
            alt=dict(side=side,volume=1.,entry_price=price,fill_ms=int(ts[i]))
            adverse=row["stop"]-2*side*point
            reserve=abs(price-adverse)*engine.scale(spec,adverse)+fee+max(0.,-engine.funding(alt,spec,row["deadline_ms"],adverse))
            swap=engine.funding(alt,spec,row["exit_ms"],o["exit_price"])
            net=side*(o["exit_price"]-price)*engine.scale(spec,o["exit_price"])-fee+swap
            report["entry"][action]=dict(state="hypothetical_price",net_r=net/reserve,unit_risk=reserve,trigger_ms=int(ts[i]))
        return report
    if ts[-1]!=row["exit_ms"]:
        return dict(report,coverage="exit_tick_missing")
    # Use the exact recorded fill midpoint and spread, including when several ticks share the timestamp.
    ts=np.r_[meta["source_ms"],ts]; b=np.r_[meta["mid"]-meta["spread"]*.5,b]; a=np.r_[meta["mid"]+meta["spread"]*.5,a]
    marks=b if side==1 else a
    view=SimpleNamespace(symbol=sym,side=side,cost=1.,entry_price=initial,stop=row["stop"],
                         fill_ms=row["entry_ms"],fee=meta["fee"])
    events=context_triggers(sym,side,ts)
    original={k:o[k] for k in (*MONEY,"exit_ms","exit_reason","exit_price")}
    for cp in checkpoints:
        pred=obj(cp["prediction"])
        if not pred.get("eligible"):continue
        i=ts.searchsorted(cp["sealed_ms"],side="right")
        if i>=len(ts)-1 or ts[i]-cp["sealed_ms"]>=180000:continue
        choices=policy_paths(view,ts,b,a,marks,i,events,original)
        # These are unit hypothetical paths. Actual allocated volume is unknown.
        choices.pop("CLOSE_PARTIAL",None)
        report["checkpoints"].append(dict(level=cp["level"],sealed_ms=cp["sealed_ms"],first_executable_ms=int(ts[i]),
            recommendation=pred["action"],net_r_by_action={k:v["net"]/risk for k,v in choices.items()}))
    return report
