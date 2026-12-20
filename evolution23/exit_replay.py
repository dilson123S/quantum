"""Rebuild six paired tick policies for the three operational arms, then rerun admission."""
import json

import numpy as np
import pandas as pd

from evolution21.data import IDS, OUT as DATA
from evolution22.exits import closed_features, recommend_exit
from evolution22.portfolio import CAPITAL, LAB
from specialist_lab.validation import Allocation, BOUNDS, block_draw, measurements
from strategy_lab import market
from strategy_lab.portfolio import frozen, MONEY
from .exit_selector import CORE, OUT, MODEL, POLICIES, context, fit, select


def quotes(row):
    chunks = []
    for day in range(row.fill_ms//market.DAY,row.exit_ms//market.DAY+1):
        ts,b,a = market.day_ticks(row.symbol,day)
        lo,hi = ts.searchsorted(row.fill_ms),ts.searchsorted(row.exit_ms,side="right")
        chunks.append((ts[lo:hi], b[lo:hi], a[lo:hi]))
    ts,b,a = (np.concatenate(x) for x in zip(*chunks))
    if row.strategy == "B1-NE":
        _, poll = market.archive.quote_pair(row.symbol,row.signal_ms)
        j = ts.searchsorted(row.fill_ms,side="right")
        ts,b,a = np.r_[row.fill_ms,ts[j:]],np.r_[poll["bid"],b[j:]],np.r_[poll["ask"],a[j:]]
    b,a = frozen.widen(b,a,row.cost)
    assert ts[0] == row.fill_ms and ts[-1] == row.exit_ms
    return ts,b,a


def alternatives(row, features, times):
    ts,b,a = quotes(row)
    risk = abs(row.entry_price-row.stop)
    marks = b if row.side==1 else a
    peak = np.maximum.accumulate(np.maximum(0,row.side*(marks-row.entry_price)/risk))
    spec = market.contract(row.symbol,row.cost)
    slip_point = spec["point"]*row.cost
    horizon = market.engine.HORIZON if row.strategy=="B1-NE" else int(row.minutes*row.hold_bars*60000)
    if row.strategy=="B1-NE":
        spec = frozen.adjusted_spec(market.archive.SPECS[row.symbol],row.cost)
    first = times.searchsorted(row.fill_ms,side="right")
    last = times.searchsorted(row.exit_ms,side="right")
    events = {}
    for j in range(first,last):
        i = ts.searchsorted(times[j])
        if i<len(ts) and ts[i]-times[j]<180000:
            events[i] = features.iloc[j]
    vector = context(features.iloc[first-1] if first else None,row.side,risk)
    original = {k:getattr(row,k) for k in ["exit_ms","exit_reason","exit_price",*MONEY]}
    paths = {}
    for policy in POLICIES:
        stop = row.stop
        start = 0
        for i in sorted(set(events)|{len(ts)-1}):
            prices = marks[start:i+1]
            sl = row.side*(prices-stop)<=1e-10
            tp = row.side*(prices-row.target)>=-1e-10
            hits = np.flatnonzero(sl|tp|(ts[start:i+1]>=row.fill_ms+horizon))
            if len(hits):
                k = int(hits[0])
                reason = "SL" if sl[k] else "TP" if tp[k] else "HORIZON" if row.strategy=="B1-NE" else "TIME"
                index = start+k
                break
            if i in events:
                decision = recommend_exit(policy,side=row.side,entry=row.entry_price,original_stop=row.stop,
                    stop=stop,target=row.target,mark=marks[i],peak_r=peak[i],elapsed_fraction=(ts[i]-row.fill_ms)/horizon,
                    bar=events[i],tick_size=spec["trade_tick_size"],minimum_distance=spec["trade_stops_level"]*spec["point"])
                stop = decision["stop"]
                if decision["action"] == "CLOSE":
                    index,reason = i,"CLOSE"
                    break
            start=i+1
        else:
            raise ValueError("Unresolved path "+str((row.arm,row.signal_ms)))
        ms = int(ts[index])
        slip = (2 if reason=="SL" else 0 if reason=="TP" else 1)*slip_point
        price = marks[index]-row.side*slip
        scale = market.engine.scale(spec,price)
        entry_mid = (a[0]+b[0])/2
        gross = row.side*((a[index]+b[index])/2-entry_mid)*scale
        spread = ((a[0]-b[0])+(a[index]-b[index]))/2*scale
        slippage = (row.side*(row.entry_price-entry_mid)-(a[0]-b[0])/2+slip)*scale
        trade = dict(side=row.side,volume=1.,fill_ms=row.fill_ms,entry_price=row.entry_price)
        swap = market.engine.funding(trade,spec,ms,price)
        net = row.side*(price-row.entry_price)*scale-row.fee+swap
        assert np.isclose(net,gross-spread-slippage-row.fee+swap)
        result = dict(exit_ms=ms,exit_reason=reason,exit_price=price,gross=gross,net=net,
                      slip=slippage,spread=spread,fee=row.fee,swap=swap)
        if policy=="baseline":
            assert (ms,reason)==(row.exit_ms,row.exit_reason) and all(np.isclose(result[k], original[k],atol=1e-6) for k in MONEY), (row, result)
        paths[policy] = result
    return vector, paths


def make_paths(data):
    records=[]
    for symbol,g in data.groupby("symbol"):
        features=closed_features(pd.read_pickle(market.CACHE/f"{symbol}_15.pkl"))
        times=features.index.as_unit("ms").asi8
        for row in g.sort_values(["fill_ms","cost"]).itertuples():
            vector, paths=alternatives(row,features,times)
            records.append(dict(arm=row.arm,symbol=symbol,signal_ms=row.signal_ms,fold=row.fold,cost=row.cost,
                baseline_exit_ms=row.exit_ms,vector=vector,paths=paths,
                **{p:(v["net"]-row.net)/row.unit_risk for p,v in paths.items()}))
        print("paired",symbol,len(g),flush=True)
    return pd.DataFrame(records)


def allocate(series,cost):
    limits={a:.001 for a in CORE[1:]}
    book=Allocation(BOUNDS[1],BOUNDS[-1],cost,initial=CAPITAL,arm_limits=limits)
    for row in series.sort_values(["fill_ms","prior","quality","arm","symbol"],ascending=[True,False,False,True,True]).itertuples():
        book.advance(row.fill_ms)
        book.consider(row)
    book.advance(BOUNDS[-1]-1)
    assert not book.open
    ledger=pd.DataFrame(book.closed).merge(series[IDS+["fold","policy"]],on=IDS,validate="one_to_one")
    return ledger,book.drawdown*100


def main():
    OUT.mkdir(exist_ok=True)
    data=pd.read_pickle(DATA/"candidates.pkl").query("arm in @CORE and cost in [1.,1.5,2.]").copy()
    pairs=make_paths(data)
    pairs.to_pickle(OUT/"exit_pairs.pkl")
    nominal=pairs[pairs.cost==1]
    folds={i:fit(nominal,BOUNDS[i]) for i in range(1,4)}
    deployment=fit(nominal,BOUNDS[-1])
    (OUT/"exit_folds.json").write_text(json.dumps(folds,indent=2))
    prior=json.loads((LAB/"specialist_selection.json").read_text())
    metrics,ledgers=[],[]
    for cost,g in data[data.fold>=1].groupby("cost"):
        g=g.merge(pairs[pairs.cost==cost][IDS+["paths","vector"]],on=IDS,validate="one_to_one")
        g["prior"]=[prior[str(f)]["evidence"].get(a,{}).get("stress_mean_r") or 0. for f,a in zip(g.fold,g.arm)]
        g["policy"]="baseline"
        base,dd_base=allocate(g,cost)
        ref=pd.read_pickle(DATA.parent.parent/"evolution22/results/portfolio_fills.pkl").query("cost==@cost and policy=='core'")
        assert set(map(tuple,ref[IDS].to_numpy()))==set(map(tuple,base[IDS].to_numpy())) and np.isclose(base.net.sum(),ref.net.sum())
        g["policy"]=[select(folds[r.fold],r.arm,r.vector)[0] for r in g.itertuples()]
        updates=pd.DataFrame([r.paths[r.policy] for r in g.itertuples()],index=g.index)
        g[updates.columns]=updates
        managed,dd=allocate(g,cost)
        bench,ref_vec=measurements(base,BOUNDS[1],BOUNDS[-1],tuple(market.archive.SPECS))
        stats,vec=measurements(managed,BOUNDS[1],BOUNDS[-1],tuple(market.archive.SPECS))
        paired=base.set_index(IDS)[["net","volume","exit_ms"]].join(managed.set_index(IDS)[["net","volume","exit_ms"]],how="outer",lsuffix="_base",rsuffix="_managed")
        shared=paired.dropna()
        # Compare same number of baseline lots; show resizing independently.
        normalized=shared.net_managed/shared.volume_managed*shared.volume_base
        sacrificed=(shared.net_base.clip(lower=0)-normalized.clip(lower=0)).clip(lower=0)
        lost=paired.loc[paired.net_managed.isna(),"net_base"]
        new=paired.loc[paired.net_base.isna(),"net_managed"]
        delta=stats["net_usd"]-bench["net_usd"]
        cash_effect=normalized-shared.net_base
        resizing=(shared.net_managed-normalized).sum()
        assert np.isclose(delta,cash_effect.sum()+resizing+new.sum()-lost.sum())
        metrics.append(dict(cost=cost,**stats,dd_pct=dd,base_dd_pct=dd_base,base_n=len(base),base_net=bench["net_usd"],delta_usd=delta,
            fixed_lot_exit_effect=cash_effect.sum(),resizing_usd=resizing,matched=len(shared),missed_n=len(lost),new_n=len(new),
            new_net_usd=new.sum(),missed_net_usd=lost.sum(),winner_profit_forgone=sacrificed.sum(),
            early_profit_forgone=sacrificed[shared.exit_ms_managed<shared.exit_ms_base].sum(),
            losses_avoided=(normalized.clip(upper=0)-shared.net_base.clip(upper=0)).clip(lower=0).sum(),
            **block_draw(*vec,ref_vec[-1])))
        ledgers.extend([base.assign(book="original"),managed.assign(book="selector")])
        print("allocation",cost,delta,flush=True)
    ledger=pd.concat(ledgers,ignore_index=True)
    ledger.to_csv(OUT/"exit_fills.csv.gz",index=False)
    ledger.groupby(["cost","book","fold"]).net.agg(["size","sum"]).to_csv(OUT/"exit_quarters.csv")
    pd.DataFrame(metrics).to_csv(OUT/"exit_metrics.csv",index=False)
    tmp=MODEL.with_suffix(".tmp")
    tmp.write_text(json.dumps(deployment,indent=2),encoding="utf8")
    tmp.replace(MODEL)


if __name__=="__main__":
    main()
