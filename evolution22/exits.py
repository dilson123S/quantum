"""Advisory exit rules and paired costed replay. Run with python -m evolution22.exits."""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from strategy_lab import market

OUT = Path(__file__).resolve().parent / "results"
PREVIOUS = OUT.parents[1] / "evolution21/results"
POLICIES = ("baseline", "protect", "volatility_trail", "structure", "exhaustion",
            "regime", "early_close", "extend_target", "time_exit")


def closed_features(bars):
    """M15 OHLC midpoint bars indexed by UTC *close*, in ascending order."""
    high, low, close = bars.high, bars.low, bars.close
    change = close.diff()
    true_range = pd.concat([high-low, (high-close.shift()).abs(),
                            (low-close.shift()).abs()], axis=1).max(axis=1)
    atr = true_range.rolling(14).mean()
    trend = (close - close.shift(4)) / atr
    state = np.select([trend > .6, trend < -.6], [1, -1], default=0)
    return pd.DataFrame(dict(close=close, high=high, low=low, atr=atr,
        previous_low=low.shift().rolling(4).min(), previous_high=high.shift().rolling(4).max(),
        median_range=(high-low).shift().rolling(32).median(), change=change,
        trend=trend, previous_state=pd.Series(state, index=bars.index).shift(), state=state))


def recommend_exit(policy, *, side, entry, original_stop, stop, target, mark,
                   peak_r, elapsed_fraction, bar=None, tick_size, minimum_distance):
    """Pure advisory for a still-open trade, at first tick after a fresh M15 close.

    Inputs are price levels on the contract grid, direction +1/-1, executable bid
    (long) or ask (short), highest favorable excursion so far in initial price-risk
    units, elapsed fraction of ORIGINAL time allowance, completed M15 features
    from closed_features, and contract tick size and minimum stop distance in price.
    Existing brackets take precedence. A modified bracket applies from the NEXT tick.
    """
    if policy not in POLICIES or side not in (-1, 1):
        raise ValueError("Invalid policy or direction")
    risk = side*(entry-original_stop)
    if not all(map(math.isfinite, (risk, stop, target, mark, peak_r, elapsed_fraction,
                                   tick_size, minimum_distance))) or min(risk, tick_size) <= 0 or minimum_distance < 0:
        raise ValueError("Invalid trade inputs")
    if side*(stop-original_stop) < -1e-10:
        raise ValueError("Current stop exceeds original price risk")
    result = dict(policy=policy, action="HOLD", stop=stop, target=target, authority="shadow_only")
    if bar is None:
        return result
    progress = side*(mark-entry)/risk
    new_stop = None
    exit_now = False
    if policy == "protect" and peak_r >= 1.0:
        new_stop = entry + side*.15*risk
    elif policy == "volatility_trail" and progress >= .6 and bar["atr"] > 0:
        new_stop = mark-side*1.25*bar["atr"]
    elif policy == "structure":
        exit_now = bar["close"] < bar["previous_low"] if side == 1 else bar["close"] > bar["previous_high"]
    elif policy == "exhaustion":
        width = bar["high"]-bar["low"]
        wick = bar["high"]-bar["close"] if side == 1 else bar["close"]-bar["low"]
        exit_now = width > 1.5*bar["median_range"] and wick > .5*width and peak_r >= .5
    elif policy == "regime":
        exit_now = bar["previous_state"] != -side and bar["state"] == -side
    elif policy == "early_close":
        exit_now = progress < -.5 and side*bar["change"] < 0
    elif policy == "extend_target" and progress >= 1 and side*bar["trend"] >= 1:
        # A single extension is possible, contingent on locking a profit.
        if side*(stop-entry) < .5*risk-1e-10:
            new_stop = entry+side*.5*risk
    elif policy == "time_exit":
        exit_now = elapsed_fraction >= .5
    if exit_now:
        result["action"] = "CLOSE"
    if new_stop is not None:
        # Round toward profit for the proposed protection level.
        units = side*new_stop/tick_size
        level = side*math.ceil(units-1e-8)*tick_size
        if side*(level-stop) > 1e-10 and side*(mark-level) >= max(minimum_distance,tick_size)-1e-10:
            result.update(action="TIGHTEN", stop=level)
            if policy == "extend_target":
                extended = round((target+side*.5*risk)/tick_size)*tick_size
                result.update(action="EXTEND", target=extended)
    return result


def ticks(row):
    pieces = []
    for day in range(row.fill_ms//market.DAY, row.exit_ms//market.DAY+1):
        t,b,a = market.day_ticks(row.symbol, day)
        left=t.searchsorted(row.fill_ms)
        right=t.searchsorted(row.exit_ms, side="right")
        pieces.append((t[left:right], (b if row.side == 1 else a)[left:right]))
    t,mark = (np.concatenate(x) for x in zip(*pieces))
    if row.strategy == "B1-NE":
        _,quote = market.archive.quote_pair(row.symbol, row.signal_ms)
        keep = t > row.fill_ms
        t = np.r_[row.fill_ms, t[keep]]
        mark = np.r_[quote["bid" if row.side == 1 else "ask"], mark[keep]]
    return t,mark


def settle(row, spec, ms, mark, reason):
    slippage = 0 if reason == "TP" else 2 if reason == "SL" else 1
    price = mark-row.side*spec["point"]*slippage
    trade = dict(fill_ms=row.fill_ms, entry_price=row.entry_price, side=row.side, volume=row.volume)
    swap = market.engine.funding(trade, spec, ms, price)
    net = row.side*(price-row.entry_price)*market.engine.scale(spec,price)*row.volume-row.fee+swap
    return ms, net, reason


def compare(row, features):
    t,mark = ticks(row)
    horizon = market.engine.HORIZON if row.strategy == "B1-NE" else int(row.hold_bars*row.minutes*60000)
    deadline = row.fill_ms+horizon
    spec = market.contract(row.symbol,1.)
    times = features.index.as_unit("ms").asi8
    start = times.searchsorted(row.fill_ms,side="right")
    end = times.searchsorted(row.exit_ms,side="right")
    peak = np.maximum.accumulate(row.side*(mark-row.entry_price)/abs(row.entry_price-row.stop))
    events = {}
    for j in range(start,end):
        i = t.searchsorted(times[j])
        if i < len(t) and t[i]-times[j] < 180000:
            events[i] = features.iloc[j].to_dict()
    results = []
    for policy in POLICIES:
        stop,target = row.stop,row.target
        first = 0
        n_actions = 0
        out = None
        for i in sorted(set(events) | {len(t)-1}):
            prices = mark[first:i+1]
            stop_hit = row.side*(prices-stop) <= 1e-10
            target_hit = row.side*(prices-target) >= -1e-10
            hits = np.flatnonzero(stop_hit | target_hit | (t[first:i+1] >= deadline))
            if len(hits):
                k = hits[0]
                reason = "SL" if stop_hit[k] else "TP" if target_hit[k] else "TIME"
                out = settle(row,spec,int(t[first+k]),prices[k],reason)
                break
            if i in events:
                decision = recommend_exit(policy,side=row.side, entry=row.entry_price,original_stop=row.stop,
                    stop=stop,target=target,mark=mark[i],peak_r=peak[i],elapsed_fraction=(t[i]-row.fill_ms)/horizon,
                    bar=events[i],tick_size=spec["trade_tick_size"],
                    minimum_distance=spec["trade_stops_level"]*spec["point"])
                stop,target = decision["stop"],decision["target"]
                if decision["action"] != "HOLD":
                    n_actions += 1
                if decision["action"] == "CLOSE":
                    out = settle(row,spec,int(t[i]),mark[i],"CLOSE")
                    break
            first=i+1
        if out is None:
            if policy != "extend_target" or target == row.target or row.exit_reason != "TP":
                raise ValueError(f"Bracket did not reproduce exit for {row.arm} at {row.signal_ms}")
            later = market.track(row.symbol,row.side,int(t[-1])+1,stop,target,deadline,1.)
            if later is None:
                raise ValueError("Extended path lacks quotes")
            out = settle(row,spec,later[0],later[3],later[4])
        ms,net,reason = out
        if policy == "baseline":
            if (ms != row.exit_ms or abs(net-row.net) > 1e-6 or
                    reason != ("TIME" if row.exit_reason == "HORIZON" else row.exit_reason)):
                raise ValueError(f"Baseline mismatch {row.arm} {row.signal_ms}: {out} vs {row.exit_ms}, {row.net}")
        results.append(dict(symbol=row.symbol,arm=row.arm,signal_ms=row.signal_ms,fold=row.fold,
            giveback=bool(row.giveback_proxy),policy=policy,actions=n_actions,exit_ms=ms,reason=reason,
            baseline_exit_ms=row.exit_ms,baseline_net=row.net,net=net,delta=net-row.net))
    return results


def run():
    keys = ["arm","symbol","signal_ms"]
    trades = pd.read_pickle(PREVIOUS/"trade_diagnosis.pkl").query("book=='breadth 5'")
    candidates = pd.read_pickle(PREVIOUS/"candidates.pkl").query("cost==1")
    trades = trades.merge(candidates[keys+["hold_bars","fold"]],on=keys,validate="one_to_one")
    if len(trades) != 1312 or trades.giveback_proxy.sum() != 60:
        raise ValueError("Historical cohort changed")
    records = []
    for symbol,group in trades.groupby("symbol"):
        features = closed_features(pd.read_pickle(market.CACHE/f"{symbol}_15.pkl"))
        for row in group.sort_values("fill_ms").itertuples():
            records.extend(compare(row,features))
    out = pd.DataFrame(records)
    out["loss_avoided"] = (out.net.clip(upper=0)-out.baseline_net.clip(upper=0)).clip(lower=0)
    out["profit_forgone"] = (out.baseline_net.clip(lower=0)-out.net.clip(lower=0)).clip(lower=0)
    out["early_profit_forgone"] = out.profit_forgone.where(out.exit_ms<out.baseline_exit_ms,0.)
    out["worse_usd"] = (-out.delta).clip(lower=0)
    out["actively_changed"] = out.actions > 0
    OUT.mkdir(exist_ok=True, parents=True)
    out.to_csv(OUT/"exits_pairs.csv.gz",index=False)
    summaries = []
    for cohort,df in [("all",out),("giveback",out[out.giveback])]:
        for fold,g in [("pooled",df),*df.groupby("fold")]:
            summary = g.groupby("policy").agg(trades=("net","size"),modified=("actively_changed","sum"),
                net=("net","sum"),delta=("delta","sum"),loss_avoided=("loss_avoided","sum"),
                profit_forgone=("profit_forgone","sum"),early_profit_forgone=("early_profit_forgone","sum"),
                total_underperformance=("worse_usd","sum")).reset_index()
            summaries.append(summary.assign(cohort=cohort,fold=fold))
    pd.concat(summaries).to_csv(OUT/"exits_summary.csv",index=False)
    (OUT/"exits_method.json").write_text(json.dumps(dict(
        version="exit-2.2.0",authority="shadow_only",book="breadth 5",verified_same_tick_baselines=len(trades),
        cohort="60 archived 2.1 flags: mfe_r >= 1 and original net <= 0, never supplied as features",
        controls="Same entries, volume, fee, quote-side and exit-side slippage as 2.1, funding recomputed through exit.",
        cadence="Evaluate original brackets on every archived tick before any M15 decision; amendments effective next tick.",
        scope="Historical paired exit attribution with fixed admissions. Freed capacity and concurrent capital are not reallocated.",
        extension="Fixed extended target and tightened stop through original deadline; no increase in volume or initial price risk.",
        regime="Four-bar midpoint momentum relative to 14-bar ATR. Adverse state starts at 0.6 ATR; proxy only.",
        validation="Reused historical quarters; observational. Slippage, liquidity, broker amendments, and latency modeled.",
    ),indent=2),encoding="utf-8")
    print(pd.concat(summaries).query("cohort=='all' and fold=='pooled'").to_string(index=False))


if __name__ == "__main__":
    run()
