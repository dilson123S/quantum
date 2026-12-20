"""Reprice B1-NE on a single account from frozen ticks and merge marks by UTC millisecond."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from evolution.demo import LIMITS, budget
from evolution.validation import Q71, OUT

sys.dont_write_bytecode = True
sys.path.insert(0, str(Q71))
import robustness as lab

engine, replay = lab.engine, lab.replay
DAY = engine.DAY


class Book:
    def __init__(self, cost):
        self.cost = cost
        self.balance = self.equity = self.peak = self.opening = 10000.
        self.drawdown = self.daily_loss = self.peak_risk = 0.
        self.drawdown_hit = self.daily_hit = False
        self.hit_days = set()
        self.streak = self.longest = 0
        self.open = {}
        self.last_close = {}
        self.closed = []
        self.rejects = Counter()
        self.settled = None
        self.specs = {s: lab.adjusted_spec(spec,cost) for s,spec in replay.SPECS.items()}

    def mark(self, path, day):
        if len(path)==0:
            return
        peak = np.maximum.accumulate(np.maximum(path,self.peak))
        self.drawdown = max(self.drawdown, float(np.max(1-path/peak)))
        self.peak = float(peak[-1])
        self.equity = float(path[-1])
        daily_loss = float(np.max(1-path/self.opening))
        self.daily_loss = max(self.daily_loss,daily_loss)
        self.drawdown_hit |= self.drawdown >= LIMITS["drawdown"]
        if daily_loss >= LIMITS["daily_loss"]:
            self.daily_hit = True
            self.hit_days.add(int(day))

    def settle(self, until):
        """Advance within one UTC day, merging concurrent instrument P&L before risk checks."""
        day = until//DAY
        times, changes, closes = [], [], []
        for symbol,item in self.open.items():
            d, previous, reserved = item
            t,b,a = lab.market_day(symbol,day,self.cost)
            spec = self.specs[symbol]
            p = engine.advance(d,spec,t,b,a,until,previous)
            last = previous["last_ms"] if previous else d["fill_ms"]
            start = t.searchsorted(last, side="right")
            end = t.searchsorted(p["last_ms"], side="right")
            stamps, bid, ask = t[start:end],b[start:end],a[start:end]
            if len(stamps):
                keep = np.r_[stamps[:-1]!=stamps[1:],True]
                stamps,bid,ask = stamps[keep],bid[keep],ask[keep]
                value = engine.mark_values(d,spec,bid,ask)
                if p["closed"]:
                    value[-1] = p["equity"]
                old = previous["equity"] if previous else d["fill_equity"]
                times.append(stamps)
                changes.append(np.diff(np.r_[old,value]))
            elif p["closed"] and previous is None:
                times.append(np.array([d["fill_ms"]]))
                changes.append(np.array([p["equity"]-d["fill_equity"]]))
            if p["closed"]:
                closes.append((p["exit_ms"],symbol,p,d,reserved))
            else:
                item[1] = p
        if times:
            ts,delta = np.concatenate(times),np.concatenate(changes)
            ix = np.argsort(ts,kind="stable")
            ts,delta = ts[ix],delta[ix]
            starts = np.r_[0,np.flatnonzero(ts[:-1]!=ts[1:])+1]
            self.mark(self.equity+np.cumsum(np.add.reduceat(delta,starts)),day)
        for exit_ms,symbol,p,d,reserved in sorted(closes):
            self.open.pop(symbol)
            self.balance += p["net"]
            self.last_close[symbol] = exit_ms
            self.streak = self.streak+1 if p["net"] < 0 else 0
            self.longest = max(self.longest,self.streak)
            row = {k:d[k] for k in ("signal_ms","fill_ms","symbol","side","entry_price","stop","target","volume","risk","fee")}
            row.update({k:p[k] for k in ("exit_ms","exit_price","reason","gross","spread","slip","swap","net")})
            row.update(r=p["net"]/reserved,reserved_risk=reserved,cost_multiplier=self.cost)
            self.closed.append(row)
        floating = sum((p["equity"] if p else d["fill_equity"])-d["initial_balance"] for d,p,_ in self.open.values())
        assert abs(self.equity-self.balance-floating)<1e-6

    def advance(self, until):
        if self.settled is not None:
            for day in range(self.settled//DAY,until//DAY):
                self.settle((day+1)*DAY-1)
                self.opening = self.equity
                self.daily_hit = False
        self.settle(until)
        self.settled = until

    def opportunity(self,symbol,row,when):
        signal = int(row["time"])
        if self.daily_hit or self.drawdown_hit:
            return "daily_or_drawdown_halt"
        if symbol in self.open or self.last_close.get(symbol,-1)>=signal:
            return "occupied"
        t,b,a = lab.market_day(symbol,signal//DAY,self.cost)
        j=t.searchsorted(when,side="right")-1
        q = dict(time_msc=int(t[j]),bid=b[j],ask=a[j]) if j>=0 and t[j]>=signal else None
        gold = float(replay.gold_history().asof(signal-engine.H))
        account = dict(engine.new_account(),balance=self.equity,equity=self.equity,peak=self.peak)
        spec = self.specs[symbol]
        d = engine.decide(symbol,row,account,spec,q,when,gold,"B1-NE",replay.CONFIG_HASH)
        if d["status"]!="accepted":
            return d["reason"]
        used = sum(x[2] for x in self.open.values())
        try:
            available = budget(self.equity,self.opening,self.peak,used)
        except ValueError:
            return "exposure_or_loss_budget"
        available = min(available,self.equity*LIMITS["per_trade"]*(.75 if self.streak>=2 else 1.))
        stop_exit = d["stop"]-d["side"]*2*spec["point"]
        unit_stop = abs(d["entry_price"]-stop_exit)*engine.scale(spec,stop_exit)
        fee_unit = d["fee"]*self.cost/d["volume"]
        swap_debit = max(0,-engine.funding(dict(d,volume=1.),spec,d["deadline_ms"],stop_exit))
        unit = unit_stop + fee_unit + swap_debit
        vol = engine._lot(spec,available,unit)
        if not vol:
            return "minimum_lot_or_remaining_budget"
        reserved = unit*vol
        assert reserved<=available+1e-8 and (reserved+used)<=self.equity*LIMITS["aggregate"]+1e-8
        self.peak_risk = max(self.peak_risk,(reserved+used)/self.equity)
        d.update(volume=vol,risk=d["risk"]/d["volume"]*vol,fee=vol*fee_unit)
        d["fill_equity"] = float(engine.mark_values(d,spec,d["bid"],d["ask"]))
        self.open[symbol] = [d,None,reserved]
        self.mark(np.array([self.equity+d["fill_equity"]-d["initial_balance"]]),when//DAY)
        self.settle(when)
        return "accepted"


def run(cost):
    book = Book(cost)
    signals = []
    for symbol in replay.SPECS:
        data = replay.feature_book(symbol)
        for start,end in zip(replay.BOUNDS,replay.BOUNDS[1:]):
            for t,row in data[data.gate & (data.time>=start+7*DAY) & (data.time<end-7*DAY)].iterrows():
                signals.append((int(t)+30_000,symbol,row.to_dict()))
    # Stable symbol order for simultaneous signals with competing portfolio budgets.
    for when,symbol,row in sorted(signals,key=lambda x:(x[0],x[1])):
        book.advance(when)
        reason = book.opportunity(symbol,row,when)
        if reason!="accepted":
            book.rejects[reason]+=1
    book.advance(replay.BOUNDS[-1]-1)
    assert not book.open
    rows = pd.DataFrame(book.closed)
    assert abs(book.equity-10000-rows.net.sum())<1e-6
    np.testing.assert_allclose(rows.net,rows.gross-rows.spread-rows.slip-rows.fee+rows.swap,atol=1e-7)
    groups={symbol:dict(n=len(g),net_usd=float(g.net.sum())) for symbol,g in rows.groupby("symbol")}
    for symbol in replay.SPECS:
        groups.setdefault(symbol,dict(n=0,net_usd=0.))
    assert len(rows)+sum(book.rejects.values())==len(signals)
    archive = pd.read_csv(Q71/"outputs"/"robustness_closes.csv")
    archive = archive[archive.scenario==f"30s_x{cost:g}"]
    paired = rows.merge(archive,on=["symbol","signal_ms","exit_ms","side","entry_price","exit_price"],
                        validate="one_to_one",suffixes=("_shared","_archive"))
    np.testing.assert_allclose(paired.net_shared/paired.volume_shared,
                               paired.net_archive/paired.volume_archive,rtol=1e-9,atol=1e-9)
    return dict(initial_usd=10000.,final_usd=book.balance,n=len(rows),net_usd=book.balance-10000,
                mean_net_R_on_reserved_risk=rows.r.mean(),profit_factor=rows.loc[rows.net>0,"net"].sum()/-rows.loc[rows.net<0,"net"].sum(),
                max_equity_drawdown_pct=100*book.drawdown,max_daily_equity_loss_pct=100*book.daily_loss,
                peak_reserved_pct_at_entry=100*book.peak_risk,max_loss_streak=book.longest,
                daily_halt_days=len(book.hit_days),drawdown_halt=bool(book.drawdown_hit),
                matched_q71_unit_pnl_and_fill_exit=int(len(paired)),gated_signals=len(signals),
                rejections=dict(book.rejects),by_symbol=groups,
                costs_usd=rows[["spread","slip","fee","swap"]].sum().to_dict()),book.closed


def main():
    rows=[]
    scenarios={}
    with ProcessPoolExecutor(max_workers=2) as pool:
        for cost,(summary,ledger) in zip((1.,2.),pool.map(run,(1.,2.))):
            scenarios[str(cost)]=summary
            rows.extend(ledger)
    report = dict(strategy="B1-NE",source="retrospective Q5 ticks with Q7 strategy and Q7.1 cost engine",scenarios=scenarios,
        method="All gated opportunities in the four Q7 windows, one USD 10000 book. Chronological sizing uses marked equity and shared open risk. Price risk includes modeled stop slippage, fee and seven-day swap debits, with the frozen 0.02-lot floor and actual contract step. Global consecutive loss streak reduces trade risk by 25% after two losses. Concurrent marks grouped by millisecond; UTC midnight uses last available marks. Daily 1.5% and persistent 6% loss guards prevent entries and 0.75% aggregate risk and remaining daily/DD headroom constrain sizing. Valuation uses last available liquidating quote until next tick; funding recognized on close. Same-time entry ties alphabetical by instrument.",
        limitations="Historical quotes, commission, swap, slippage and funding dates are modeled; exact gap losses may exceed reserved risk. Historical margin/free-margin series unavailable and unmodeled. Does not reproduce live broker acceptance or quote availability. Windows include embargoes and were known at candidate selection.")
    (OUT/"shared_account.json").write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf8")
    pd.DataFrame(rows).to_csv(OUT/"shared_account_closes.csv",index=False)
    print(json.dumps(scenarios,indent=2))


if __name__=="__main__":
    main()
