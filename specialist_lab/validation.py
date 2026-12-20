"""Temporal validation of the frozen specialist hypotheses against the B1-NE shared book."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import argparse
import json
import math

import numpy as np
import pandas as pd

from specialist_lab.catalog import PAIRS
from strategy_lab.portfolio import Allocation, BOUNDS, COSTS, DAY, FROZEN, MONEY, OUT as OLD, frozen, engine, archive

OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True,parents=True)
KEY = ["symbol","strategy","minutes","signal_ms"]
PAIRED = [f"{s}/M{m}/{symbol}" for (s,m),symbols in PAIRS.items() for symbol in symbols]
MOM = [arm for arm in PAIRED if arm.startswith("momentum/M15/")]
SOURCE = "underlying_spot_midpoint_tick_based_CFD_archive"
SEED = 120312


def arms(df):
    mapping={(s,m,symbol):f"{s}/M{m}/{symbol}" for (s,m),symbols in PAIRS.items() for symbol in symbols}
    small=pd.DataFrame([dict(strategy=s,minutes=m,symbol=symbol,arm=key) for (s,m,symbol),key in mapping.items()])
    return df.merge(small,on=["strategy","minutes","symbol"],validate="many_to_one")


def selections(trades):
    result={}
    for fold in (1,2,3):
        past=trades[trades.exit_ms<BOUNDS[fold]]
        evidence={}
        for arm in PAIRED:
            source=past[past.arm==arm]
            base=source[source.cost==1.]
            stress=source[source.cost==1.5]
            quarters=base.groupby("fold").net.sum()
            # Require two observed quarters; first evaluation quarter is an unallocated baseline for the selector.
            eligible=len(quarters)>=2 and len(base)>=20 and bool((quarters>0).all()) and len(stress)>0 and stress.r.mean()>0
            evidence[arm]=dict(eligible=bool(eligible),mature_base_n=len(base),training_quarters=len(quarters),
                               stress_mean_r=float(stress.r.mean()) if len(stress) else None,
                               base_quarter_net={int(k):float(v) for k,v in quarters.items()})
        chosen=sorted((a for a,x in evidence.items() if x["eligible"]),key=lambda a:(-evidence[a]["stress_mean_r"],a))[:3]
        result[fold]=dict(arms=chosen,evidence=evidence)
    return result


@lru_cache(maxsize=16)
def market_days(symbols):
    covered=set()
    for symbol in symbols:
        bars=pd.read_pickle(OLD/"bars"/f"{symbol}_15.pkl")
        # A bar closing at midnight belongs to the day just ended.
        covered.update(((bars.index.as_unit("ms").asi8-1)//DAY).tolist())
    return covered


def block_draw(daily_r,daily_n,daily_cash,reference):
    n=len(daily_cash)
    gen=np.random.default_rng(SEED)
    totals=[];deltas=[];dds=[];means=[]
    for _ in range(20):
        starts=gen.integers(0,n,(500,(n+6)//7))
        idx=((starts[:,:,None]+np.arange(7))%n).reshape(500,-1)[:,:n]
        pnl=daily_cash[idx]
        curve=np.pad(pnl.cumsum(axis=1),((0,0),(1,0)))
        totals.extend(curve[:,-1])
        deltas.extend(np.sum((daily_cash-reference)[idx],axis=1))
        dds.extend((np.maximum.accumulate(curve,axis=1)-curve).max(axis=1))
        counts=daily_n[idx].sum(axis=1)
        means.extend(np.divide(daily_r[idx].sum(axis=1),counts,out=np.full(len(counts),np.nan),where=counts>0))
    deltas=np.asarray(deltas)
    r=np.asarray(means);r=r[np.isfinite(r)]
    return dict(replications=10000,block_calendar_days=7,p_net_negative=float(np.mean(np.asarray(totals)<0)),
                terminal_p05_usd=float(np.quantile(totals,.05)),terminal_p95_usd=float(np.quantile(totals,.95)),
                realized_dd_p95_usd=float(np.quantile(dds,.95)),delta_p05_usd=float(np.quantile(deltas,.05)),
                delta_p95_usd=float(np.quantile(deltas,.95)),p_delta_negative=float(np.mean(deltas<0)),
                mean_r_p05=float(np.quantile(r,.05)) if len(r) else None,mean_r_p95=float(np.quantile(r,.95)) if len(r) else None)


def measurements(df,start,end,symbols):
    ndays=(end-start)//DAY
    days=market_days(tuple(sorted(symbols)))
    md=sum(d in days for d in range(start//DAY,end//DAY))
    active=sum(d in days for d in range(start//DAY,end//DAY) if any(a//DAY+7<=d<b//DAY-7 for a,b in zip(BOUNDS,BOUNDS[1:])))
    cash=np.zeros(ndays);rs=np.zeros(ndays);ns=np.zeros(ndays)
    q=df[(df.fill_ms>=start)&(df.exit_ms<end)] if len(df) else df
    if len(q):
        idx=(q.exit_ms.to_numpy()-start)//DAY
        for arr,values in [(cash,q.net),(rs,q.r),(ns,np.ones(len(q)))]:np.add.at(arr,idx,values)
    losses=-float(q.loc[q.net<0,"net"].sum()) if len(q) else 0.
    net=float(cash.sum());n=len(q)
    ret=dict(n=n,net_usd=net,pf=float(q.loc[q.net>0,"net"].sum()/losses) if losses else None,
             mean_r=float(q.r.mean()) if n else None,win_rate=float((q.net>0).mean()) if n else None,
             calendar_days=ndays,market_days=md,market_days_in_entry_windows=active,
             per_calendar_day=n/ndays,per_market_day=n/md if md else None,per_eligible_market_day=n/active if active else None,
             gross_usd=float(q.gross.sum()) if n else 0.,cost_usd=float(q.gross.sum()-net) if n else 0.)
    return ret,(rs,ns,cash)


def individual():
    d=arms(pd.read_pickle(OLD/"trades.pkl"))
    s=selections(d)
    table=[];mc=[]
    for (arm,cost),g in d.groupby(["arm","cost"]):
        for label,lo,hi in [("full",0,4),("walk_forward",1,4)]+[(f"fold_{i}",i,i+1) for i in range(4)]:
            v,vec=measurements(g,BOUNDS[lo],BOUNDS[hi],[g.symbol.iloc[0]])
            table.append(dict(arm=arm,cost=cost,period=label,**v))
            if label=="walk_forward":
                mc.append(dict(arm=arm,cost=cost,**block_draw(*vec,np.zeros_like(vec[-1]))))
    pd.DataFrame(table).to_csv(OUT/"specialist_individual.csv",index=False)
    pd.DataFrame(mc).to_csv(OUT/"specialist_individual_mc.csv",index=False)
    (OUT/"specialist_selection.json").write_text(json.dumps(s,indent=2,allow_nan=False),encoding="utf8")
    return s


def load_inputs(cost,filtered):
    raw=pd.read_pickle(OLD/"opportunity_paths.pkl")
    p=arms(raw)
    if filtered:
        wider=raw[(raw.strategy=="momentum")&(raw.minutes==15)&~raw.symbol.isin(PAIRS[("momentum",15)])].copy()
        wider["arm"]="momentum/M15/"+wider.symbol
        p=pd.concat([p,wider],ignore_index=True)
    p=p[(p.cost==cost)&(p.fold>=1)].copy()
    if filtered:
        gate=pd.read_pickle(OUT/"cost_gate.pkl")
        p=p.merge(gate[gate.cost==cost][KEY+["allow_cost"]],on=KEY,validate="one_to_one",how="left")
        if p.allow_cost.isna().any():raise ValueError("Missing matched cost decision")
        preds=pd.read_pickle(OUT/"models"/"predictions.pkl")
        p=p.merge(preds[KEY+["contextual_accept"]],on=KEY,validate="one_to_one",how="left")
        # Some repriced opportunities exist only under a stressed spread; unavailable 1x prediction implies abstention.
        p["contextual_accept"]=p.contextual_accept.eq(True)
    else:
        p["allow_cost"]=False;p["contextual_accept"]=False
    b1=pd.read_pickle(OLD/"portfolio_b1_paths.pkl")
    b1=b1[(b1.cost==cost)&(b1.fold>=1)].copy()
    b1=b1.assign(arm=FROZEN,allow_cost=True,contextual_accept=True)
    return pd.concat([p,b1],ignore_index=True)


def sharing(cost,filtered=False):
    picks=json.loads((OUT/"specialist_selection.json").read_text())
    paths=load_inputs(cost,filtered)
    names=(["momentum_context","all_cost_gate","momentum_universe_raw","momentum_universe_context"] if filtered else
          ["B1","all","walk_forward_selected","momentum_raw"]+["plus:"+a for a in PAIRED])
    books={k:Allocation(BOUNDS[1],BOUNDS[-1],cost) for k in names}
    snapshots=[]
    for fold in (1,2,3):
        active=picks[str(fold)]["arms"]
        scores=picks[str(fold)]["evidence"]
        frame=paths[paths.fold==fold].copy()
        frame["priority"]=frame.arm.map({a:(r["stress_mean_r"] or 0.) for a,r in scores.items()}).fillna(0.)
        frame=frame.sort_values(["fill_ms","priority","quality","arm","symbol"],ascending=[True,False,False,True,True])
        reject={k:Counter() for k in names}
        proposals=Counter()
        for b in books.values():
            b.period_peak=b.equity;b.period_dd=0.
        for row in frame.itertuples(index=False):
            if row.arm==FROZEN:
                targets=names
            elif filtered:
                targets=[]
                if row.arm in PAIRED and row.allow_cost:targets.append("all_cost_gate")
                if row.arm in MOM and row.contextual_accept:targets.append("momentum_context")
                if row.strategy=="momentum" and row.minutes==15:
                    targets.append("momentum_universe_raw")
                    if row.contextual_accept:targets.append("momentum_universe_context")
            else:
                targets=["all","plus:"+row.arm]
                if row.arm in MOM: targets.append("momentum_raw")
                if row.arm in active: targets.append("walk_forward_selected")
            for name in targets:
                book=books[name]
                book.advance(row.fill_ms)
                why=book.consider(row)
                proposals[name]+=1
                if why!="accepted":reject[name][why]+=1
        for name,b in books.items():
            b.advance(BOUNDS[fold+1]-1)
            if b.open or abs(b.equity-b.balance)>1e-5:raise ValueError("Portfolio failed reconciliation")
            snapshots.append(dict(book=name,cost=cost,fold=fold,balance=b.balance,dd_pct=100*b.drawdown,
                                  quarter_dd_pct=100*b.period_dd,daily_loss_pct=100*b.daily_loss,
                                  peak_reserved_pct=100*b.peak_risk,proposals=proposals[name],rejections=dict(reject[name])))
    ledgers=[]
    for name,b in books.items():
        ledgers.extend(dict(r,book=name) for r in b.closed)
    return snapshots,ledgers


def consolidate():
    ledgers=pd.concat([pd.read_pickle(p) for p in sorted(OUT.glob("shared_closes_*.pkl"))],ignore_index=True)
    snapshots=pd.concat([pd.read_pickle(p) for p in sorted(OUT.glob("shared_states_*.pkl"))],ignore_index=True)
    assert not snapshots.duplicated(["book","cost","fold"]).any()
    ledgers.to_pickle(OUT/"specialist_shared_closes.pkl")
    snapshots.to_json(OUT/"specialist_shared_states.json",orient="records",indent=2)
    universe=list(archive.SPECS)
    comparisons=[];mc=[];attribution=[]
    for cost,g in ledgers.groupby("cost"):
        base=g[g.book=="B1"]
        for name in snapshots[snapshots.cost==cost].book.unique():
            rows=g[g.book==name]
            for scope,lo,hi in [("walk_forward",1,4),("final",3,4)]+[(f"fold_{f}",f,f+1) for f in (1,2)]:
                v,vec=measurements(rows,BOUNDS[lo],BOUNDS[hi],universe)
                base_stats,bv=measurements(base,BOUNDS[lo],BOUNDS[hi],universe)
                state=snapshots[(snapshots.book==name)&(snapshots.cost==cost)&(snapshots.fold==hi-1)].iloc[0]
                delta=float(v["net_usd"]-base_stats["net_usd"])
                comparisons.append(dict(book=name,cost=cost,period=scope,**v,delta_vs_b1_usd=delta,
                                        delta_trades=v["n"]-base_stats["n"],tick_dd_pct=state.dd_pct if lo==1 else state.quarter_dd_pct,
                                        peak_reserved_pct_to_date=state.peak_reserved_pct))
                if scope=="walk_forward":mc.append(dict(book=name,cost=cost,**block_draw(*vec,bv[-1])))
        pairs=[("all_cost_gate","all"),("momentum_context","momentum_raw"),
               ("momentum_universe_context","momentum_universe_raw")]
        for treated,control in pairs:
            if treated not in set(g.book) or control not in set(g.book):
                continue
            for label,first in [("walk_forward",1),("final",3)]:
                tv,tvec=measurements(g[g.book==treated],BOUNDS[first],BOUNDS[-1],universe)
                cv,cvec=measurements(g[g.book==control],BOUNDS[first],BOUNDS[-1],universe)
                attribution.append(dict(treatment=treated,control=control,cost=cost,period=label,
                                        net_incremental_usd=tv["net_usd"]-cv["net_usd"],
                                        trades_incremental=tv["n"]-cv["n"],**block_draw(*tvec,cvec[-1])))
    pd.DataFrame(comparisons).to_csv(OUT/"specialist_shared.csv",index=False)
    pd.DataFrame(mc).to_csv(OUT/"specialist_shared_mc.csv",index=False)
    if attribution: pd.DataFrame(attribution).to_csv(OUT/"specialist_shared_attribution.csv",index=False)
    method=dict(universe=PAIRED,initial_shared_usd=10000,market_day_definition="UTC date with at least one Q5 tick for the arm, or any of the eight symbols for shared books. Includes short sessions. market_days_in_entry_windows also removes seven days at each edge of each quarter.",
                history="Reused frozen tick paths, 2025Q4 to 2026Q3, no independent OOS. All thirteen hypotheses were inspired by results involving the final quarter.",
                standalone="Separate 1.1 accounts initialized in 2025Q4, with balances and loss streaks carried. 2026Q1-Q3 individual results show the realized subset from those paths.",
                shared="1.1 coordinator, same US$10000 initial book on 2026-01-01. Candidates may displace B1 signals. Costs repriced for each path. 0.25% per trade with two-loss reduction, 0.75% aggregate, 0.50% fixed family, 1.50% daily, 6% drawdown. Executable-side mark-to-market at tick precision. Initial higher-risk fills or real broker margin/rejections are unobserved.",
                walk_forward="On Jan 1, Apr 1 and Jul 1, use strictly matured past trades. Eligible only with 20 closes, at least two observed profitable prior quarters and positive mean R at 150% cost. Select up to three by stressed training mean R. Ties in shared book resolved by prior stressed R, then quality and lexicographic arm/symbol.",
                simulations="10000 circular seven-calendar-day block draws of realized closed cash and net R across all instruments. Same blocks for treated and counterfactual. Chronological account simulations enforce halts; bootstrap conditional on realized book and does not rerun risk allocation or estimate intraday DD.",
                research_scope="Independent-sample causal attribution unavailable. Incremental contrasts are paired replay-policy differences.")
    (OUT/"specialist_validation_method.json").write_text(json.dumps(method,indent=2),encoding="utf8")


def work(arg):
    cost,filtered=arg
    snaps,rows=sharing(cost,filtered)
    tag=("filters" if filtered else "technical")+f"_{cost:g}"
    pd.DataFrame(rows).to_pickle(OUT/f"shared_closes_{tag}.pkl")
    pd.DataFrame(snaps).to_pickle(OUT/f"shared_states_{tag}.pkl")
    print(tag,len(rows),flush=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--filtered",action="store_true")
    p.add_argument("--consolidate",action="store_true")
    args=p.parse_args()
    if args.consolidate:
        consolidate();return
    if not args.filtered:individual()
    with ProcessPoolExecutor(max_workers=2) as pool:
        list(pool.map(work,[(c,args.filtered) for c in COSTS]))
    consolidate()


if __name__=="__main__":
    main()
