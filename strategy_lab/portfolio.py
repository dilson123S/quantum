"""Offline global allocation. Uses tick paths for settlement and only pre-decision fields for ranking/sizing."""
from collections import Counter
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .market import archive, engine, DAY, OUT
from evolution.demo import LIMITS, budget

Q71 = Path(archive.D).parent/"quantum_q71"
sys.path.insert(0,str(Q71))
import robustness as frozen

BOUNDS = archive.BOUNDS
COSTS = (1.,1.25,1.5,2.)
FROZEN = "B1-NE/60"
GROUP_CAP = .005
GROUPS = {key: group for group, keys in {
    "US indices": ("US SP 500","US Tech 100","Wall Street 30"),
    "USD FX": ("EURUSD","GBPUSD","USDJPY"), "metals": ("XAUUSD","XAGUSD"),
}.items() for key in keys}
MONEY = ["net","gross","spread","slip","fee","swap"]


def frozen_paths():
    cache = OUT/"portfolio_b1_paths.pkl"
    if cache.exists():
        return pd.read_pickle(cache)
    rows=[]
    for symbol,spec in archive.SPECS.items():
        features=archive.feature_book(symbol)
        for fold,(start,end) in enumerate(zip(BOUNDS,BOUNDS[1:])):
            active=features[features.gate & (features.time>=start+7*DAY) & (features.time<end-7*DAY)]
            for t,f in active.iterrows():
                t=int(t)
                _,q=archive.quote_pair(symbol,t)
                if q is None: continue
                for cost in COSTS:
                    contract=frozen.adjusted_spec(spec,cost)
                    bid,ask=frozen.widen(q["bid"],q["ask"],cost)
                    quote=dict(q,bid=bid,ask=ask)
                    gold=float(archive.gold_history().asof(t-engine.H))
                    # Neutral high capital exposes technical paths; the shared book sizes each independently.
                    acct=dict(engine.new_account(),balance=1e7,equity=1e7,peak=1e7)
                    d=engine.decide(symbol,f,acct,contract,quote,t+30000,gold,"B1-NE",archive.CONFIG_HASH)
                    if d["status"]!="accepted": continue
                    d["fee"] *= cost/d["volume"]
                    d["volume"]=1.
                    d["fill_equity"]=float(engine.mark_values(d,contract,bid,ask))
                    stop=d["stop"]-d["side"]*2*contract["point"]
                    reserve=abs(d["entry_price"]-stop)*engine.scale(contract,stop)+d["fee"]
                    reserve+=max(0.,-engine.funding(d,contract,d["deadline_ms"],stop))
                    p=None
                    for day in range(t//DAY,min(end-1,d["deadline_ms"]+4*DAY)//DAY+1):
                        ts,b,a=frozen.market_day(symbol,day,cost)
                        p=engine.advance(d,contract,ts,b,a,end-1,p)
                        if p["closed"]: break
                    if not p["closed"]: raise ValueError("Incomplete frozen path")
                    row={k:d[k] for k in ("side","signal_ms","fill_ms","entry_price","stop","target","fee","regime")}
                    row.update({k:p[k] for k in ("exit_ms","exit_price","net","gross","spread","slip","swap")})
                    rows.append(dict(row,strategy="B1-NE",symbol=symbol,minutes=60,cost=cost,fold=fold,
                                     unit_risk=reserve,quality=float(f.er),exit_reason=p["reason"],volume=1.))
    df=pd.DataFrame(rows)
    df.to_pickle(cache)
    return df


def make_arms(frame):
    out=frame.copy()
    out["arm"]=out.strategy+"/"+out.minutes.astype(int).astype(str)
    return out


def train_selection(trades, cut):
    scored={}
    # Every decision and its label must be strictly prior to the rebalance.
    train=trades[(trades.signal_ms<cut)&(trades.exit_ms<cut)]
    for arm,g in train.groupby("arm"):
        base=g[g.cost==1.]
        stress=g[g.cost==1.5]
        if not len(base) or not len(stress): continue
        base_mean=float(base.r.mean())
        score=float(stress.r.mean())
        parts=base.groupby("fold").net.sum()
        eligible=(len(base)>=20 and len(parts)>=2 and (parts>0).all() and score>0 and base_mean>0
                  and not any(k in arm.lower() for k in ("baseline","reference","benchmark")))
        scored[arm]=dict(eligible=bool(eligible),n=len(base),base_R=base_mean,stress_R=score,
                         positive_training_quarters=int((parts>0).sum()),quarter_count=len(parts))
    ranked=sorted((a for a in scored if scored[a]["eligible"] and a!=FROZEN),
                  key=lambda a:(-scored[a]["stress_R"],a))
    chosen=[]; families=set()
    for arm in ranked:
        family=arm.rsplit("/",1)[0]
        if family not in families:
            chosen.append(arm); families.add(family)
        if len(chosen)==3: break
    chosen=[FROZEN]+chosen
    return {"cutoff_ms":int(cut),"selected":chosen,
            "scores":{a:scored.get(a,{}).get("stress_R",0.) for a in chosen},"evidence":scored}


class Allocation:
    def __init__(self,start,end,cost,*,initial=10000.,arm_limits=None):
        self.start,self.end,self.cost=start,end,cost
        self.balance=self.equity=self.opening=self.peak=float(initial)
        self.arm_limits=dict(arm_limits or {})
        self.drawdown=self.daily_loss=self.peak_risk=self.peak_group=0.
        self.period_peak=self.equity;self.period_dd=0.
        self.day_blocked=self.dd_blocked=False
        self.last=start-1; self.losses=0; self.max_open=0
        self.open={}; self.closed=[]; self.rejections=[]; self.last_close={}
        self.seen=set(); self.daily_days=set()

    def mark(self,values,day):
        if len(values)==0:return
        peaks=np.maximum.accumulate(np.maximum(self.peak,values))
        period_peaks=np.maximum.accumulate(np.maximum(self.period_peak,values))
        self.period_dd=max(self.period_dd,float(np.max(1-values/period_peaks)))
        self.period_peak=float(period_peaks[-1])
        self.drawdown=max(self.drawdown,float(np.max(1-values/peaks)))
        self.daily_loss=max(self.daily_loss,float(np.max(1-values/self.opening)))
        self.peak=float(peaks[-1]);self.equity=float(values[-1])
        self.dd_blocked |= self.drawdown>=LIMITS["drawdown"]
        if np.any(values<=self.opening*(1-LIMITS["daily_loss"])):
            self.daily_days.add(day);self.day_blocked=True

    def advance_day(self,until):
        day=until//DAY
        times=[];deltas=[];closing=[]
        for symbol,item in self.open.items():
            row=item["row"];exit_ms=row.exit_ms
            ts,b,a=frozen.market_day(symbol,day,self.cost)
            lo=ts.searchsorted(max(self.last,row.fill_ms),side="right")
            hi=ts.searchsorted(min(until,exit_ms),side="right")
            stamps=ts[lo:hi]; prices=(b if row.side==1 else a)[lo:hi]
            if len(stamps):
                keep=np.r_[stamps[:-1]!=stamps[1:],True]
                stamps=stamps[keep]; prices=prices[keep]
            pnl=row.side*(prices-row.entry_price)*engine.scale(archive.SPECS[symbol],prices)*item["volume"]-row.fee*item["volume"]
            if exit_ms<=until:
                stamps=np.r_[stamps,exit_ms];pnl=np.r_[pnl,row.net*item["volume"]]
                closing.append((exit_ms,symbol))
            if len(stamps):
                times.append(stamps);deltas.append(np.diff(np.r_[item["mark"],pnl]))
                item["mark"]=float(pnl[-1])
        if times:
            ts=np.concatenate(times); ds=np.concatenate(deltas)
            idx=np.argsort(ts,kind="stable");ts,ds=ts[idx],ds[idx]
            idx=np.r_[0,np.flatnonzero(ts[1:]!=ts[:-1])+1]
            self.mark(self.equity+np.cumsum(np.add.reduceat(ds,idx)),day)
        for at,symbol in sorted(closing):
            item=self.open.pop(symbol);r=item["row"];v=item["volume"]
            ledger={k:getattr(r,k) for k in ("arm","strategy","symbol","minutes","cost","signal_ms","fill_ms",
                                             "exit_ms","side","entry_price","stop","target","exit_reason","regime")}
            ledger.update({k:getattr(r,k)*v for k in MONEY})
            ledger.update(volume=v,reserved=item["reserved"],r=ledger["net"]/item["reserved"])
            self.balance+=ledger["net"];self.last_close[symbol]=at
            self.losses=self.losses+1 if ledger["net"]<0 else 0
            self.closed.append(ledger)
        self.last=until

    def advance(self,until):
        if until<self.last:raise ValueError("Out-of-order events")
        for day in range(self.last//DAY,until//DAY):
            self.advance_day((day+1)*DAY-1)
            self.opening=self.equity;self.day_blocked=False
        self.advance_day(until)

    def consider(self,row):
        key=(row.arm,row.symbol,row.signal_ms)
        if key in self.seen: return "duplicate_signal"
        self.seen.add(key)
        if self.day_blocked or self.dd_blocked: return "loss_halt"
        if row.symbol in self.open:
            return "same_symbol_duplicate_exposure" if self.open[row.symbol]["row"].side==row.side else "opposite_signal"
        if self.last_close.get(row.symbol,-1)>=row.signal_ms:return "occupied_at_signal"
        used=sum(i["reserved"]+max(0.,i["mark"]) for i in self.open.values())
        group=GROUPS[row.symbol]
        grouped=sum(i["reserved"]+max(0.,i["mark"]) for s,i in self.open.items() if GROUPS[s]==group)
        try: amount=budget(self.equity,self.opening,self.peak,used,self.losses)
        except ValueError:return "global_risk_budget"
        if row.arm in self.arm_limits:
            amount=min(amount,self.equity*self.arm_limits[row.arm]*(.75 if self.losses>=2 else 1.))
        group_room=self.equity*GROUP_CAP-grouped
        spec=archive.SPECS[row.symbol]
        volume=engine._lot(spec,min(amount,group_room),row.unit_risk)
        if not volume:return "correlated_exposure_cap" if group_room<amount else "minimum_lot_or_global_headroom"
        reserve=row.unit_risk*volume
        assert used+reserve<=self.equity*LIMITS["aggregate"]+1e-7
        assert grouped+reserve<=self.equity*GROUP_CAP+1e-7 and reserve<=amount+1e-7
        self.peak_risk=max(self.peak_risk,(used+reserve)/self.equity)
        self.peak_group=max(self.peak_group,(grouped+reserve)/self.equity)
        ts,b,a=frozen.market_day(row.symbol,row.fill_ms//DAY,self.cost)
        j=ts.searchsorted(row.fill_ms,side="right")-1
        if j<0 or ts[j]<row.signal_ms:return "causal_quote_missing"
        px=b[j] if row.side==1 else a[j]
        mark=row.side*(px-row.entry_price)*engine.scale(spec,px)*volume-row.fee*volume
        self.open[row.symbol]={"row":row,"volume":volume,"reserved":reserve,"mark":mark}
        self.mark(np.array([self.equity+mark]),row.fill_ms//DAY)
        self.max_open=max(self.max_open,len(self.open))
        return "accepted"


def period_stats(rows,start,end):
    cal=pd.date_range(pd.Timestamp(start,unit="ms",tz="UTC"),pd.Timestamp(end,unit="ms",tz="UTC"),
                      inclusive="left",freq="D")
    counts=pd.Series(0,index=cal,dtype=int)
    if len(rows):
        entries=pd.to_datetime(rows.fill_ms,unit="ms",utc=True).dt.floor("D")
        counts=entries.value_counts().reindex(cal,fill_value=0).astype(int)
    n=len(rows)
    net=float(rows.net.sum()) if n else 0.
    loss=-float(rows.loc[rows.net<0,"net"].sum()) if n else 0.
    simultaneous=0
    if n:
        changes=pd.concat([pd.Series(1,index=rows.fill_ms.to_numpy()),pd.Series(-1,index=rows.exit_ms.to_numpy())])
        simultaneous=int(changes.groupby(level=0).sum().sort_index().cumsum().max())
    return dict(n=n,net_usd=net,expectancy_usd=net/n if n else None,
                maximum_simultaneous=simultaneous,
                expectancy_r=float(rows.r.mean()) if n else None,
                net_over_reserved_risk=float(net/rows.reserved.sum()) if n else None,
                profit_factor=float(rows.loc[rows.net>0,"net"].sum()/loss) if loss else None,
                frequency=dict(calendar_days=len(cal),per_calendar_day=n/len(cal),
                    per_7d=n*7/len(cal),per_calendar_month=n/len(set(cal.strftime("%Y-%m"))),
                    distribution={str(k):int(v) for k,v in counts.value_counts().sort_index().items()},
                    zero_days=int((counts==0).sum()),days_ge_3=int((counts>=3).sum()),
                    days_ge_5=int((counts>=5).sum()),days_ge_10=int((counts>=10).sum()),
                    by_month={str(k):int(v) for k,v in counts.groupby(cal.strftime("%Y-%m")).sum().items()},
                    by_iso_week={str(k):int(v) for k,v in counts.groupby(cal.strftime("%G-W%V")).sum().items()}),
                costs={k:float(rows[k].sum()) if n else 0. for k in MONEY[2:]})


def replay_book(paths,selections,cost,mode,first_fold=2):
    book=Allocation(BOUNDS[first_fold],BOUNDS[-1],cost)
    reports=[]
    for i,choice in enumerate(selections,first_fold):
        start,end=BOUNDS[i:i+2]
        chosen=choice["selected"] if mode=="combined" else [FROZEN]
        if mode=="diagnostic":
            pool=[(a,d) for a,d in choice["evidence"].items() if a!=FROZEN and d["n"]>=20
                  and not any(k in a.lower() for k in ("baseline","reference","benchmark"))]
            if pool:
                chosen=chosen+[min(pool,key=lambda p:(-p[1]["stress_R"],p[0]))[0]]
        proposals=paths[(paths.cost==cost)&paths.arm.isin(chosen)&(paths.signal_ms>=start)&(paths.signal_ms<end)].copy()
        proposals["estimated_r"]=proposals.arm.map({a:m["stress_R"] for a,m in choice["evidence"].items()}).fillna(0.)
        proposals.sort_values(["fill_ms","estimated_r","quality","arm","symbol"],
                              ascending=[True,False,False,True,True],kind="stable",inplace=True)
        start_cash=book.balance
        book.period_peak=start_cash;book.period_dd=0.
        first=len(book.closed)
        # Calendar quarters contain entry embargoes on both ends; every prior position must be mature.
        if book.open: raise ValueError("Unsettled portfolio at evaluation boundary")
        before=len(book.rejections)
        old_peak=book.peak
        for row in proposals.itertuples(index=False):
            book.advance(row.fill_ms)
            reason=book.consider(row)
            if reason!="accepted":
                book.rejections.append(dict(arm=row.arm,symbol=row.symbol,minutes=row.minutes,signal_ms=row.signal_ms,
                    fill_ms=row.fill_ms,cost=cost,reason=reason,competing_arm=(book.open[row.symbol]["row"].arm
                    if row.symbol in book.open else None),estimated_r=row.estimated_r,quality=row.quality,mode=mode))
        book.advance(end-1)
        if book.open: raise ValueError("Unresolved trade at quarter boundary")
        rows=pd.DataFrame(book.closed[first:])
        assert abs(book.equity-book.balance)<1e-5
        if len(rows): np.testing.assert_allclose(rows.net,rows.gross-rows.spread-rows.slip-rows.fee+rows.swap,atol=1e-6)
        assert len(proposals)==len(rows)+len(book.rejections)-before
        summary=period_stats(rows,start,end)
        per_arm={arm:period_stats(rows[rows.arm==arm] if len(rows) else rows,start,end) for arm in chosen}
        for stats in per_arm.values():
            stats["share_of_period_net_pct"]=100*stats["net_usd"]/summary["net_usd"] if summary["net_usd"] else None
        cal=pd.date_range(pd.Timestamp(start,unit="ms",tz="UTC"),pd.Timestamp(end,unit="ms",tz="UTC"),inclusive="left",freq="D")
        daily=pd.DataFrame(0.,index=cal,columns=chosen)
        if len(rows):
            realized=rows.assign(day=pd.to_datetime(rows.exit_ms,unit="ms",utc=True).dt.floor("D"))
            daily.update(realized.pivot_table(index="day",columns="arm",values="net",aggfunc="sum"))
        corr=json.loads(daily.corr().to_json())
        reports.append(dict(scope="walk_forward" if i==2 else "final",start_ms=start,end_ms=end,
                selected=chosen,summary=summary,by_arm=per_arm,realized_daily_pnl_correlations=corr,
                opening_cash=start_cash,ending_cash=book.balance,opening_high_watermark=old_peak,
                period_tick_equity_drawdown_pct=100*book.period_dd,
                cumulative_tick_equity_drawdown_pct=100*book.drawdown,maximum_daily_loss_to_date_pct=100*book.daily_loss,
                maximum_reserved_pct_at_entry_to_date=100*book.peak_risk,
                maximum_correlated_pct_at_entry_to_date=100*book.peak_group,maximum_concurrent_to_date=book.max_open,
                signals=len(proposals),rejections=dict(Counter(x["reason"] for x in book.rejections[before:])),
                drawdown_latched=book.dd_blocked,daily_halt_days_in_quarter=sum(start//DAY<=d<end//DAY for d in book.daily_days)))
    return reports,[dict(r,mode=mode) for r in book.closed],book.rejections


def run():
    b1=make_arms(frozen_paths())
    independent=pd.read_pickle(OUT/"trades.pkl")
    source=pd.read_csv(Q71/"outputs/robustness_closes.csv")
    source=source[source.scenario.isin([f"30s_x{c:g}" for c in COSTS])].copy()
    source["cost"]=source.scenario.str.split("x").str[-1].astype(float)
    paired=source.merge(b1,on=["symbol","signal_ms","cost"],suffixes=("_archive","_lab"),validate="one_to_one")
    if len(paired)!=len(source) or not paired.exit_ms_archive.eq(paired.exit_ms_lab).all():
        raise ValueError("Frozen source reconciliation failed")
    net_error=(paired.net_archive/paired.volume_archive-paired.net_lab).abs().max()
    if net_error>1e-7:raise ValueError("Frozen net per lot changed")
    source=source.merge(b1[["symbol","signal_ms","cost","unit_risk"]],on=["symbol","signal_ms","cost"],validate="one_to_one")
    source["r"]=source.net/(source.unit_risk*source.volume)
    source=source.assign(strategy="B1-NE",minutes=60)
    train=make_arms(pd.concat([independent,source],ignore_index=True))
    columns=["arm","strategy","minutes","quality","symbol","signal_ms","fill_ms","exit_ms","side",
             "entry_price","stop","target","cost","exit_reason","unit_risk","regime",*MONEY]
    new=make_arms(pd.read_pickle(OUT/"opportunity_paths.pkl"))[columns]
    all_paths=pd.concat([b1[columns],new],ignore_index=True)
    if all_paths.duplicated(["arm","symbol","signal_ms","cost"]).any():raise ValueError("Duplicate proposal")
    if (all_paths.unit_risk<=0).any() or not np.isfinite(all_paths[["unit_risk","net","quality"]]).all().all():
        raise ValueError("Invalid risk or signal input")
    selections=[train_selection(train,c) for c in BOUNDS[2:4]]
    output={"selection":selections,"scenarios":{},"limits":dict(LIMITS,correlated_group=GROUP_CAP),
            "frozen_parity":{"archived_exits_matched":len(paired),"max_net_error_usd_per_lot":float(net_error)},
            "groups":GROUPS,"initial_usd":10000.,"method":"Two chronological rebalances on April 1 and July 1. "
            "Training uses trades closed before each cutoff, 20 or more base closes, positive base P/L in every training quarter "
            "and positive mean R at 150% modeled costs. Keep the highest 150% mean R per strategy family, maximum three new arms, "
            "alongside frozen B1-NE. References excluded. Prior mean stressed R, signal quality and arm/symbol labels "
            "break simultaneous fill-time ties. Contradictory/duplicate same-instrument signals cannot stack. "
            "If any quarter has no eligible new arm, the diagnostic book also runs the strongest nonreference arm with 20 "
            "training closes by prior 150%-cost mean R, even if that score is negative. Diagnostic inclusion grants no eligibility. "
            "USD 10,000 continuous shared book across evaluation quarters; global marked tick equity, per-trade 0.25%, shared 0.75%, "
            "gross 0.5% within each conservative fixed asset group, global 2-loss risk reduction, daily 1.5% and permanent 6% DD latch. "
            "Funding recognized at exit; initial and concurrent floating values use executable-side ticks. No hindsight marks used for admission.",
            "limitations":"Retrospective archive; no independently sealed OOS. Fixed asset groups are concentration proxies, not dynamic correlations. "
            "Historical broker margin changes, order book liquidity, live acceptance and slippage are unobserved; modeled bracket gaps may exceed reserve. "
            "Embargoes and weekends count as zero days. Daily P/L correlations use realized allocated trade P/L on the full calendar."}
    closed=[];rejected=[]
    for cost in COSTS:
        output["scenarios"][str(cost)]={}
        modes=["baseline","combined"]
        if any(len(s["selected"])==1 for s in selections): modes.append("diagnostic")
        for mode in modes:
            summaries,ledger,skips=replay_book(all_paths,selections,cost,mode)
            output["scenarios"][str(cost)][mode]=summaries
            closed.extend(ledger);rejected.extend(skips)
    pd.DataFrame(closed).to_csv(OUT/"portfolio_closes.csv",index=False)
    pd.DataFrame(rejected).to_csv(OUT/"portfolio_rejections.csv",index=False)
    (OUT/"portfolio.json").write_text(json.dumps(output,indent=2,allow_nan=False,ensure_ascii=False),encoding="utf8")
    print("portfolio",len(closed),len(rejected),[x["selected"] for x in selections])


def fresh_final_diagnostic():
    """Independent evaluation account for the preselected final-quarter diagnostic arm."""
    prior=json.loads((OUT/"portfolio.json").read_text(encoding="utf8"))["selection"][-1]
    paths=pd.concat([make_arms(frozen_paths()),make_arms(pd.read_pickle(OUT/"opportunity_paths.pkl"))],ignore_index=True)
    results={"initial_usd":10000.,"evaluation":"Separate diagnostic account initialized July 1, before its first decision. "
             "The primary April-start book keeps its drawdown history.","scenarios":{}}
    for c in COSTS:
        results["scenarios"][str(c)]={m:replay_book(paths,[prior],c,m,first_fold=3)[0][0] for m in ("baseline","diagnostic")}
    (OUT/"portfolio_final_diagnostic.json").write_text(json.dumps(results,indent=2,allow_nan=False),encoding="utf8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--frozen-paths-only",action="store_true")
    parser.add_argument("--final-diagnostic",action="store_true")
    args=parser.parse_args()
    if args.frozen_paths_only: print(len(frozen_paths()))
    elif args.final_diagnostic: fresh_final_diagnostic()
    else: run()
