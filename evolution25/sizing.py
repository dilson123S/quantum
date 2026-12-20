"""Advisory contractual sizing, without any order transport."""
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_FLOOR
import math

import numpy as np
import pandas as pd


def risk_rate(arm, quality, volatility_r, context_expected_net_r, uncertainty_r, used_fraction, eligible=True):
    """Frozen Capital Lab rate, before the separate Guardian streak reduction."""
    low, high = (.0015,.005) if arm=="B1-NE/60" else (.001,.0025)
    inputs=(quality,volatility_r,context_expected_net_r,uncertainty_r,used_fraction)
    if not eligible or not all(x is not None and math.isfinite(x) for x in inputs):
        return low
    if min(volatility_r,uncertainty_r,used_fraction)<0:
        raise ValueError("invalid_risk_context")
    scores=(np.clip(quality,0,1),1/(1+volatility_r),np.clip(.5+context_expected_net_r/2,0,1),
            1/(1+uncertainty_r),np.clip(1-used_fraction,0,1))
    return float(low+(high-low)*np.mean(scores))


def enhanced_rate(arm,quality,volatility_r,context_expected_net_r,uncertainty_r,used_fraction,
                  eligible,expected_net_r,correlation,additional_cost_r):
    rate=risk_rate(arm,quality,volatility_r,context_expected_net_r,uncertainty_r,used_fraction,eligible)
    floor=.0015 if arm=="B1-NE/60" else .001
    if any(v is None or not math.isfinite(v) for v in (expected_net_r,correlation,additional_cost_r)):
        return floor
    reward=np.clip(expected_net_r/(1+max(0,uncertainty_r))+.5,0,1)
    concentration=1-abs(np.clip(correlation,-1,1))*np.clip(used_fraction,0,1)
    return float(floor+(rate-floor)*reward*concentration/(1+max(0,additional_cost_r)))


@dataclass(frozen=True)
class Costs:
    executable_loss: float
    commission: float
    financing: float
    slippage: float
    widening: float
    extraordinary: float

    @property
    def total(self):
        values=asdict(self).values()
        if not all(math.isfinite(x) and x>=0 for x in values) or self.executable_loss<=0:
            raise ValueError("unpriced_cost")
        return math.fsum(values)


def cost_reserve(executable_loss,commission=0.,financing=0.,slippage=0.,widening=0.,extraordinary=0.):
    return Costs(executable_loss,commission,financing,slippage,widening,extraordinary).total


def historical_reserves(frame):
    """Add only future-widening proxy above currently observable full spread.
    Segment prior observations by symbol/side/session/regime and stress level; updates
    after each simultaneous signal batch. Spread is executable quote width in USD per lot.
    """
    from strategy_lab.market import archive,engine
    history=defaultdict(lambda:deque(maxlen=90))
    out=pd.Series(index=frame.index,dtype=float)
    if not frame.index.is_unique:raise ValueError("nonunique_index")
    for stamp,g in frame.sort_values("signal_ms").groupby("signal_ms",sort=True):
        updates={}
        for r in g.itertuples():
            key=(r.symbol,int(r.side),getattr(r,"session","unknown"),getattr(r,"regime","unknown"),float(r.cost))
            first,poll=archive.quote_pair(r.symbol,int(stamp))
            q=poll if r.arm=="B1-NE/60" else first
            width=None
            if q and stamp<=q['time_msc']<=r.fill_ms and q['ask']>=q['bid']>0:
                width=(q['ask']-q['bid'])*r.cost*engine.scale(archive.SPECS[r.symbol],r.entry_price)
            current=width if width is not None else 0.
            extra=.5*max(0.,float(np.quantile(history[key],.90))-current) if len(history[key])>=12 and width is not None else 0.
            out.at[r.Index]=cost_reserve(r.unit_risk,widening=extra)
            if width is not None:updates[key]=width
        for key,width in updates.items():history[key].append(width)
    return out


def lot_down(budget,unit,minimum,maximum,step):
    if not all(math.isfinite(x) and x>0 for x in (budget,unit,minimum,maximum,step)) or minimum>maximum:
        raise ValueError("invalid_budget_or_contract")
    money,unit,mn,mx,step=map(lambda x:Decimal(str(x)),(budget,unit,minimum,maximum,step))
    raw=min(money/unit,mx)
    if raw<mn:raise ValueError("minimum_lot_exceeds_budget")
    return float(mn+((raw-mn)/step).to_integral_value(rounding=ROUND_FLOOR)*step)


def guardian(equity,opening,peak,used,family_used,losses,rate,aggregate,halted=False):
    if halted or not all(math.isfinite(x) for x in (equity,opening,peak,used,family_used,losses,rate,aggregate)):
        raise ValueError("risk_guardian_unavailable")
    if min(equity,opening,peak)<=0 or min(used,family_used,losses)<0 or not 0<rate<=.005 or not 0<aggregate<=.015:
        raise ValueError("risk_guardian_limits")
    available=min(equity*rate*(.75 if losses>=2 else 1.),equity*aggregate-used,equity*.005-family_used,
                  equity-opening*.985-used,equity-peak*.94-used)
    if available<=0:raise ValueError("risk_guardian_halt")
    return available


def packet(mt,symbol,side,sl,tp,budget,extras,now_ms,signal_ms):
    """Read-only MT5 proposal. Caller must also pin the authorized login before use."""
    acct=mt.account_info();s=mt.symbol_info(symbol);q=mt.symbol_info_tick(symbol)
    if not acct or acct.server!="Deriv-Demo" or acct.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO or acct.currency!="USD":
        raise ValueError("invalid_demo_identity")
    if not s or not q or not signal_ms<=q.time_msc<=now_ms<signal_ms+180000 or not 0<q.bid<=q.ask:
        raise ValueError("invalid_quote_or_contract")
    if not math.isfinite(s.trade_contract_size) or s.trade_contract_size<=0 or side not in (-1,1):
        raise ValueError("invalid_contract")
    px=q.ask if side==1 else q.bid
    mark=q.bid if side==1 else q.ask
    dist=max(s.trade_stops_level*s.point,s.trade_tick_size)
    if not all(math.isfinite(v) and v>0 and abs(v/s.trade_tick_size-round(v/s.trade_tick_size))<1e-6 for v in (sl,tp)) or min(side*(mark-sl),side*(tp-mark),side*(tp-px))<dist-1e-10:
        raise ValueError("invalid_protections")
    action=mt.ORDER_TYPE_BUY if side==1 else mt.ORDER_TYPE_SELL
    def loss(v):
        p=mt.order_calc_profit(action,symbol,v,px,sl)
        if p is None or not math.isfinite(p) or p>=0:raise ValueError("stop_value_unavailable")
        return -p
    costs=Costs(loss(s.volume_min)/s.volume_min,**extras)
    vol=lot_down(budget,costs.total,s.volume_min,s.volume_max,s.volume_step)
    risk=loss(vol)+(costs.total-costs.executable_loss)*vol
    margin=mt.order_calc_margin(action,symbol,vol,px)
    if not math.isfinite(risk) or risk>budget+1e-8 or margin is None or not 0<margin<=acct.margin_free:
        raise ValueError("final_budget_or_margin")
    return dict(symbol=symbol,side=side,volume=vol,risk=risk,budget=budget,margin=margin,stop_loss=sl,take_profit=tp,
                requested_price=px,quote_ms=q.time_msc,signal_ms=signal_ms,unit_costs=asdict(costs),contract_size=s.trade_contract_size,
                minimum=s.volume_min,maximum=s.volume_max,step=s.volume_step,authority="shadow_only")
