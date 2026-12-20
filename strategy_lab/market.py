"""Offline Strategy Lab tick replay. All inputs from Q5/Q7 are read-only."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import argparse
import json
import math
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"strategy_lab"/"results"
CACHE = OUT/"bars"
Q5 = ROOT/"data"/"experiments"/"quantum_q5"
Q7 = Q5.parent/"quantum_q7"
sys.dont_write_bytecode = True
sys.path.insert(0,str(Q7))
import replay as archive
import engine

DAY = engine.DAY
MINUTE = 60000
COSTS = (1.,1.25,1.5,2.)
START,END = archive.BOUNDS[0],archive.BOUNDS[-1]


def bars_for(symbol, minutes):
    parts=[]
    width=minutes*MINUTE
    for day in range(START//DAY,END//DAY):
        t,b,a=archive.tile(symbol,day)
        if not len(t):
            continue
        mid=(a+b)*.5
        bucket=t//width
        starts=np.r_[0,np.flatnonzero(bucket[1:]!=bucket[:-1])+1]
        ends=np.r_[starts[1:],len(t)]-1
        n=ends-starts+1
        part=pd.DataFrame(dict(open=mid[starts],high=np.maximum.reduceat(mid,starts),low=np.minimum.reduceat(mid,starts),
                               close=mid[ends],tick_volume=n,volume=n,spread=np.add.reduceat(a-b,starts)/n,bid=b[ends],ask=a[ends]),
                          index=pd.to_datetime((bucket[starts]+1)*width,unit="ms",utc=True))
        parts.append(part)
    bars=pd.concat(parts).rename_axis("close_utc")
    if not bars.index.is_monotonic_increasing or not bars.index.is_unique:
        raise ValueError("Misordered bar series")
    return bars


def build_bars(symbol):
    fifteen=bars_for(symbol,15)
    thirty=fifteen.resample("30min",label="right",closed="right").agg(
        dict(open="first",high="max",low="min",close="last",tick_volume="sum",volume="sum",bid="last",ask="last"))
    thirty["spread"]=(fifteen.spread*fifteen.tick_volume).resample("30min",label="right",closed="right").sum()/thirty.tick_volume
    thirty=thirty[thirty.tick_volume>0]
    for minutes,data in [(15,fifteen),(30,thirty)]:
        data.to_pickle(CACHE/f"{symbol}_{minutes}.pkl")
    return symbol,len(fifteen),len(thirty)


def prepare():
    CACHE.mkdir(exist_ok=True,parents=True)
    with ProcessPoolExecutor(max_workers=2) as pool:
        for result in pool.map(build_bars,archive.SPECS):
            print("bars",result,flush=True)


@lru_cache(maxsize=16)
def day_ticks(symbol,day):
    t,b,a=archive.tile(symbol,day)
    if len(t)>1:
        keep=np.r_[t[1:]!=t[:-1],True]
        t,b,a=t[keep],b[keep],a[keep]
    return t,b,a


def quote_at(symbol,t):
    for day in range(t//DAY,(t+180000)//DAY+1):
        ts,b,a=day_ticks(symbol,day)
        j=np.searchsorted(ts,t)
        if j<len(ts) and ts[j]<t+180000:
            return int(ts[j]),float(b[j]),float(a[j])
    return None


@lru_cache(maxsize=64)
def contract(symbol,cost):
    s=dict(archive.SPECS[symbol])
    # Preserve tick grid and minimum stop distance, scale debit funding only.
    for k in ("swap_long","swap_short"):
        if s[k]<0: s[k]*=cost
    return s


def track(symbol,side,fill,stop,target,deadline,cost):
    """Liquidate on the first executable tick, valuing excursions on the liquidating side."""
    favorable=adverse=None
    for day in range(fill//DAY,min(END//DAY,(deadline+7*DAY)//DAY+1)):
        ts,b,a=day_ticks(symbol,day)
        left=ts.searchsorted(fill) if day==fill//DAY else 0
        right=ts.searchsorted(deadline,side="left")+1 if day>=deadline//DAY else len(ts)
        ts,b,a=ts[left:right],b[left:right],a[left:right]
        if not len(ts): continue
        spread=(a-b)*cost
        mid=(a+b)*.5
        mark=mid-side*spread*.5
        stop_hit=side*(mark-stop)<=1e-10
        target_hit=side*(mark-target)>=-1e-10
        hits=np.flatnonzero(stop_hit|target_hit|(ts>=deadline))
        k=int(hits[0]) if len(hits) else len(mark)-1
        extrema=(mark[:k+1].min(),mark[:k+1].max())
        good,bad=extrema[::-1] if side==1 else extrema
        favorable=good if favorable is None or side*(good-favorable)>0 else favorable
        adverse=bad if adverse is None or side*(bad-adverse)<0 else adverse
        if len(hits):
            reason="SL" if stop_hit[k] else "TP" if target_hit[k] else "TIME"
            return int(ts[k]),float(mid[k]),float(spread[k]),float(mark[k]),reason,float(favorable),float(adverse)
    return None


def model_path(symbol,s,signal,quote,cost):
    spec=contract(symbol,cost)
    side=int(s["side"])
    fill,bid,ask=quote
    mid=(bid+ask)*.5
    full=(ask-bid)*cost
    tick,point=spec["trade_tick_size"],spec["point"]
    entry=round((mid+side*(full*.5+point*cost))/tick)*tick
    stop=round((entry-side*s["stop_distance"])/tick)*tick
    target=round((entry+side*s["target_r"]*abs(entry-stop))/tick)*tick
    minimum=max(tick,spec["trade_stops_level"]*point)
    if min(side*(mid-side*full*.5-stop),side*(target-(mid-side*full*.5)))<minimum-1e-10:
        return None,"invalid_stop_geometry"
    gold=mid if symbol=="XAUUSD" else float(archive.gold_history().asof(signal-engine.H))
    if not math.isfinite(gold) or gold<=0: return None,"missing_gold_cost_reference"
    fee=7.*mid*engine.scale(spec,mid)/(100*gold)*cost
    deadline=fill+int(s["hold_bars"])*int(s["minutes"])*MINUTE
    hypothetical_stop=stop-side*2*point*cost
    d=dict(fill_ms=fill,entry_price=entry,volume=1.,side=side)
    carry=max(0,-engine.funding(d,spec,deadline,hypothetical_stop))
    unit=abs(entry-hypothetical_stop)*engine.scale(spec,hypothetical_stop)+fee+carry
    path=track(symbol,side,fill,stop,target,deadline,cost)
    if not path:return None,"unresolved_at_archive_end"
    exit_ms,exit_mid,exit_spread,mark,reason,best,worst=path
    exit_slip=dict(SL=2,TIME=1,TP=0)[reason]*point*cost
    exit_price=mark-side*exit_slip
    scale=engine.scale(spec,exit_price)
    gross=side*(exit_mid-mid)*scale
    spread=(full+exit_spread)*.5*scale
    slip=(side*(entry-mid)-full*.5+exit_slip)*scale
    swap=engine.funding(d,spec,exit_ms,exit_price)
    net=side*(exit_price-entry)*scale-fee+swap
    if not math.isclose(net,gross-spread-slip-fee+swap,abs_tol=1e-7):
        raise ValueError("Unit economics failed reconciliation")
    return dict(fill_ms=fill,exit_ms=exit_ms,cost=cost,entry_price=entry,exit_price=exit_price,
                stop=stop,target=target,exit_reason=reason,unit_risk=unit,gross=gross,spread=spread,slip=slip,
                fee=fee,fee_unit=fee,swap=swap,net=net,r=net/unit,
                mae_r=min(0.,(side*(worst-entry)*engine.scale(spec,worst)-fee)/unit,net/unit),
                mfe_r=max(0.,(side*(best-entry)*engine.scale(spec,best)-fee)/unit,net/unit)),None


def backtest_symbol(symbol):
    from strategy_lab.signals import generate
    all_signals=[]
    for minutes in (15,30):
        bars=pd.read_pickle(CACHE/f"{symbol}_{minutes}.pkl")
        proposals=generate(bars,symbol,minutes,include_rejections=True).copy()
        proposals["signal_ms"]=proposals.index.as_unit("ms").asi8
        proposals["symbol"]=symbol
        proposals["minutes"]=minutes
        all_signals.append(proposals.reset_index(drop=True))
    signals=pd.concat(all_signals,ignore_index=True).sort_values(["signal_ms","minutes","strategy"])
    signals["fold"]=np.searchsorted(archive.BOUNDS,signals.signal_ms,side="right")-1
    signals=signals[signals.fold.between(0,3)].copy()
    bounds=np.array(archive.BOUNDS)
    signals=signals[(signals.signal_ms>=bounds[signals.fold]+7*DAY)&(signals.signal_ms<bounds[signals.fold+1]-7*DAY)]
    signals.to_pickle(OUT/f".signals_{symbol}.pkl")
    if signals.duplicated(["strategy","minutes","signal_ms"]).any():
        raise ValueError("Ambiguous strategy/timeframe/signal")
    paths,invalid=[],Counter()
    for s in signals[signals.accepted].to_dict("records"):
        signal=int(s["signal_ms"])
        quote=quote_at(symbol,signal)
        if quote is None:
            invalid["no_tick_within_180s"]+=1
            continue
        for cost in COSTS:
            row,reason=model_path(symbol,s,signal,quote,cost)
            if row is None:
                invalid[reason]+=1
            else:
                paths.append(dict(s,**row))
    paths=pd.DataFrame(paths)
    paths.to_pickle(OUT/f".paths_{symbol}.pkl")
    trades=[]
    for (_,_,_),g in paths.groupby(["strategy","minutes","cost"]):
        balance=10000.;last_exit=-1;streak=0
        for row in g.sort_values("signal_ms").to_dict("records"):
            if row["signal_ms"]<=last_exit:
                invalid["standalone_occupied"]+=1
                continue
            risk_budget=balance*.0025*(.75 if streak>=2 else 1.)
            spec=archive.SPECS[symbol]
            volume=engine._lot(spec,risk_budget,row["unit_risk"])
            if not volume:
                invalid["standalone_minimum_lot"]+=1
                continue
            d=dict(row,volume=volume,risk=volume*row["unit_risk"],initial_balance=balance)
            for k in ("gross","spread","slip","fee","swap","net"): d[k]*=volume
            if d["risk"]>risk_budget+1e-8: raise ValueError("Lot risk exceeded budget")
            balance+=d["net"]
            streak=streak+1 if d["net"]<0 else 0
            last_exit=d["exit_ms"]
            trades.append(d)
    pd.DataFrame(trades).to_pickle(OUT/f".trades_{symbol}.pkl")
    print("replay",symbol,len(signals),len(paths),len(trades),flush=True)
    return symbol,dict(invalid)


def backtest():
    OUT.mkdir(parents=True,exist_ok=True)
    summaries={}
    with ProcessPoolExecutor(max_workers=2) as pool:
        for symbol,summary in pool.map(backtest_symbol,archive.SPECS):
            summaries[symbol]=summary
    for temp,name in (("trades","trades"),("paths","opportunity_paths"),("signals","signals")):
        files=[OUT/f".{temp}_{s}.pkl" for s in archive.SPECS]
        joined=pd.concat([pd.read_pickle(p) for p in files],ignore_index=True).sort_values(["signal_ms","symbol","minutes","strategy"])
        joined.to_pickle(OUT/(name+".pkl"))
        for p in files:p.unlink()
    report=dict(symbols=list(archive.SPECS),bounds_ms=archive.BOUNDS,entry_embargo_days=7,cost_scenarios=COSTS,
                source="Frozen Q5 full bid/ask ticks. Bar OHLC is midpoint, timestamp is UTC bar close; no fabricated bars.",
                execution="First tick millisecond group at/after closed signal within 180s; final quote of group, executable exit-side ticks. Widen spread about midpoint, slippage one point entry, two points SL, one time exit, zero TP. Entry and brackets rounded to contract grid; deliberately stressed counterfactual spread and fill need not be on original quote grid.",
                risk="USD 10000 per standalone instrument/strategy/timeframe path; 0.25% balance risk before lot rounding, multiplied by 0.75 after two losses. Unit risk includes stop exit slippage, modeled fees and projected debit funding. Frozen min max(0.02, contract min). No historical margin availability series.",
                financing="Q7 UTC rollover and contract snapshot; negative rates scaled, credits retained. Commission modeled using causally available gold, not broker fills.",
                paths="opportunity_paths.pkl economics in USD per lot before occupancy/volume; trades.pkl monetary columns scaled by standalone volume. Negative MAE, positive MFE in units of reserved risk. No daily or aggregate risk applied to independent comparisons; use the coordinated shared-account simulation for those limits.",
                rejections=summaries)
    (OUT/"market_metadata.json").write_text(json.dumps(report,indent=2),encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--bars-only",action="store_true")
    args=parser.parse_args()
    if any(not (CACHE/f"{s}_{m}.pkl").exists() for s in archive.SPECS for m in (15,30)):prepare()
    if not args.bars_only:backtest()
