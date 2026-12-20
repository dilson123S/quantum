"""Private historical tick paths. There is no broker transport in this module."""
from functools import lru_cache
import numpy as np
import pandas as pd

from evolution22.exits import closed_features
from evolution23.exit_replay import quotes
from strategy_lab import market
from strategy_lab.portfolio import MONEY
from strategy_lab.signals import _context

LEVELS = (.25, .5, .75, 1.)
NASDAQ = "mean_reversion/M30/US Tech 100"
IDS = ["arm", "symbol", "signal_ms"]
PRICE_ACTIONS = ("HOLD", "CLOSE", "CLOSE_PARTIAL", "PROTECT", "TRAIL", "INVALIDATION", "DETERIORATION")


@lru_cache(12)
def features(symbol):
    bars = pd.read_pickle(market.CACHE / f"{symbol}_15.pkl")
    f = closed_features(bars)
    f["h1"] = _context(bars.close, 15, 1)
    f["h4"] = _context(bars.close, 15, 4)
    f["rel_return"] = bars.close.pct_change(4, fill_method=None) - pd.read_pickle(
        market.CACHE / "US SP 500_15.pkl").close.pct_change(4, fill_method=None).reindex(bars.index)
    reference = pd.read_pickle(market.CACHE / "US SP 500_15.pkl").close.pct_change(fill_method=None)
    f["peer_correlation"] = bars.close.pct_change(fill_method=None).rolling(32).corr(reference)
    return f, f.index.as_unit("ms").asi8


def clean_number(v):
    return float(v) if v is not None and np.isfinite(v) else None


def row_context(row):
    f, times = features(row.symbol)
    j = times.searchsorted(row.signal_ms, side="right") - 1
    d = {k: getattr(row, k) for k in ["arm", "symbol", "signal_ms", "strategy", "side", "quality",
                                            "fold", "regime", "session", "cost"]}
    d["decision_ms"] = int(row.fill_ms)
    if row.strategy == "B1-NE":
        _, q = market.archive.quote_pair(row.symbol, row.signal_ms)
        spread = (q["ask"] - q["bid"]) * row.cost
    else:
        spread = row.spread_stop * row.stop_distance * row.cost
    risk = abs(row.entry_price - row.stop)
    d["spread_stop"] = clean_number(spread / risk)
    if j < 0:
        return d
    bar = f.iloc[j]
    atr = clean_number(bar.atr)
    ref = bar.previous_high if row.side == 1 else bar.previous_low
    d.update(bar_close_ms=int(times[j]), h1_direction=clean_number(bar.h1),
             h4_direction=clean_number(bar.h4), rel_return=clean_number(bar.rel_return),
             momentum=clean_number(row.side * bar.trend), volatility_r=clean_number(bar.atr / risk),
             distance_to_level_r=clean_number(row.side * (ref - bar.close) / risk),
             peer_correlation=clean_number(bar.peer_correlation), atr=atr)
    return d


def money_at(row, ts, bid, ask, i, reason):
    spec = market.contract(row.symbol, row.cost)
    side = row.side
    mid0 = (bid[0] + ask[0]) * .5
    mid = (bid[i] + ask[i]) * .5
    mark = bid[i] if side == 1 else ask[i]
    slip = (2 if reason == "SL" else 1) * spec["point"] * row.cost
    price = mark - side * slip
    scale = market.engine.scale(spec, price)
    swap = market.engine.funding(dict(side=side, volume=1., fill_ms=row.fill_ms,
                                      entry_price=row.entry_price), spec, int(ts[i]), price)
    gross = side * (mid - mid0) * scale
    spread = ((ask[i] - bid[i]) + (ask[0] - bid[0])) * .5 * scale
    slippage = (side * (row.entry_price - mid0) - (ask[0] - bid[0]) * .5 + slip) * scale
    return dict(exit_ms=int(ts[i]), exit_reason=reason, exit_price=float(price), gross=float(gross),
                spread=float(spread), slip=float(slippage), fee=row.fee, swap=float(swap),
                net=float(gross - spread - slippage - row.fee + swap))


def first_index(mask):
    hits = np.flatnonzero(mask)
    return int(hits[0]) if len(hits) else None


def policy_paths(row, ts, bid, ask, marks, i, bar_events, original):
    # This section uses subsequent quotes for outcome labels exclusively.
    risk = abs(row.entry_price - row.stop)
    spec = market.contract(row.symbol, row.cost)
    tick = spec["trade_tick_size"]
    mindist = max(spec["trade_stops_level"] * spec["point"], tick)
    close = money_at(row, ts, bid, ask, i, "CLOSE")
    result = dict(HOLD=original, CLOSE=close)
    result["CLOSE_PARTIAL"] = dict(original, **{k: (close[k]+original[k])*.5 for k in MONEY},
                                    exit_reason="CLOSE_PARTIAL")
    # Apply protective changes on the following quote. All levels stay on-grid,
    # meet initial broker distance, and may only improve the existing stop.
    signed = row.side * marks
    tail = signed[i:]
    entry = row.side * row.entry_price
    stop = row.side * row.stop
    protect = np.ceil((entry + .10*risk)/tick - 1e-8)*tick
    for action in ("PROTECT", "TRAIL"):
        if action == "PROTECT":
            if protect <= stop or tail[0] - protect < mindist - 1e-10:
                continue
            levels = protect
        else:
            levels = np.floor((tail[:-1] - max(.45*risk, mindist))/tick + 1e-8) * tick
            levels = np.maximum.accumulate(np.maximum(stop, levels))
        hit = first_index(tail[1:] <= levels + 1e-10)
        k = None if hit is None else i + 1 + hit
        result[action] = money_at(row, ts, bid, ask, k, "SL") if k is not None else original
    for action, indices in bar_events.items():
        loc = indices.searchsorted(i)
        k = int(indices[loc]) if loc < len(indices) else None
        result[action] = money_at(row, ts, bid, ask, k, action) if k is not None else original
    return result


def context_events(row, ts):
    f, times = features(row.symbol)
    lo, hi = times.searchsorted([row.fill_ms, row.exit_ms])
    sub = f.iloc[lo:hi]
    idx = ts.searchsorted(times[lo:hi])
    valid = (idx < len(ts)-1) & (ts[idx]-times[lo:hi] < 180000)
    broken = sub.close < sub.previous_low if row.side == 1 else sub.close > sub.previous_high
    changed = (sub.previous_state != -row.side) & (sub.state == -row.side)
    return {"INVALIDATION": idx[valid & broken.to_numpy()], "DETERIORATION": idx[valid & changed.to_numpy()]}


def reconstruct(row, context):
    ts, bid, ask = quotes(row)
    marks = bid if row.side == 1 else ask
    price_risk = abs(row.entry_price - row.stop)
    progress = row.side * (marks-row.entry_price) / price_risk
    peak, trough = np.maximum.accumulate(progress), np.minimum.accumulate(progress)
    original = {k: getattr(row, k) for k in ["exit_ms", "exit_reason", "exit_price", *MONEY]}
    hits = {level: first_index(progress >= level) for level in LEVELS}
    snaps = []
    if row.arm == NASDAQ:
        bar_events = context_events(row, ts)
        for i in sorted({i for i in hits.values() if i is not None and 0 < i < len(ts)-1}):
            paths = policy_paths(row, ts, bid, ask, marks, i, bar_events, original)
            level = max(level for level, hit in hits.items() if hit == i)
            close = paths["CLOSE"]
            future = progress[i+1:]
            # Event labels refer to first +/-0.25R move from this observation before terminal close.
            up = first_index(future >= progress[i]+.25)
            down = first_index(future <= progress[i]-.25)
            snaps.append(dict(context, decision_ms=int(ts[i]), exit_ms=int(row.exit_ms),
                 threshold_r=level, progress_r=float(progress[i]), peak_r=max(0.,float(peak[i])),
                 trough_r=min(0.,float(trough[i])), elapsed_minutes=(ts[i]-row.fill_ms)/60000.,
                 available_net_r=close["net"]/row.unit_risk, spread_stop=(ask[i]-bid[i])/price_risk,
                 additional_cost_r=(close["slip"]+close["spread"]+close["fee"]-close["swap"])/row.unit_risk,
                 paths=paths, values={k:v["net"]/row.unit_risk for k,v in paths.items()},
                 continuation=int(up is not None and (down is None or up<down)),
                 retracement=int(down is not None and (up is None or down<up))))
    if row.cost != 1:
        return snaps, None
    points = np.unique(np.r_[np.linspace(0,len(ts)-1,36,dtype=int), np.argmin(progress),
                             np.argmax(progress), [i for i in hits.values() if i is not None]]).astype(int)
    f,times = features(row.symbol)
    lo,hi = times.searchsorted([row.fill_ms,row.exit_ms],side="right")
    changes = int(np.sum(f.state.iloc[lo:hi] != f.previous_state.iloc[lo:hi]))
    net_r = float(row.net / row.unit_risk)
    facts = dict(fill_ms=int(row.fill_ms), exit_ms=int(row.exit_ms), exit_reason=row.exit_reason,
                 entry_price=row.entry_price, stop=row.stop, target=row.target, exit_price=row.exit_price,
                 side=int(row.side), price_mfe_r=max(0.,float(peak[-1])), price_mae_r=min(0.,float(trough[-1])),
                 ticks=len(ts), closed_bar_regime_changes=changes, time_to_level_minutes={
                 str(l): (float(ts[i]-row.fill_ms)/60000. if i is not None else None) for l,i in hits.items()},
                 costs_per_lot={k:float(original[k]) for k in ("spread","slip","fee","swap")},
                 macro_verified_events=None, execution_incidents=None)
    hypothesis=[]
    if net_r<0:
        if facts["price_mfe_r"] >= .5: hypothesis.extend(["Beneficio flotante desaprovechado", "Posible salida tardía"])
        if facts["price_mfe_r"] < .25 and row.strategy in ("B1-NE","session_expansion"):
            hypothesis.extend(["Posible falsa ruptura", "Posible ausencia de confirmación"])
        if changes: hypothesis.append("Posible cambio de régimen durante la posición")
        if context.get("h1_direction") == -row.side and context.get("h4_direction") == -row.side:
            hypothesis.append("Posible contexto desfavorable")
        if not hypothesis: hypothesis.append("Causa indeterminada")
    return snaps, dict(context, net_r=net_r, facts=facts, hypotheses=hypothesis,
        demonstrated_causes=[], trajectory=[{"ms":int(ts[i]),"r":float(progress[i])} for i in points],
        alternatives=[{"decision_ms":s["decision_ms"],"action":k,"net_r":float(v)}
                      for s in snaps for k,v in s["values"].items()])
