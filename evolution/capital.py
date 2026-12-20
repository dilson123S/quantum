"""Experimental demo capital policy, activated through the existing pinned ledger."""
import json
import math
import time
from datetime import UTC,datetime
from functools import lru_cache
from statistics import correlation

PROFILE = "capital_experiment_v1"
LIMITS = dict(per_trade=.005, aggregate=.03, daily_loss=.04, drawdown=.06)
RATES = {"B": .005, "C": .0075, "D": .01, "E": .015}
CRYPTO_BASE_RATE = .0005
FAMILY_LIMIT = .015
SYMBOLS=("BTCUSD","ETHUSD","SOLUSD","XRPUSD","XAUUSD","XAGUSD","US Tech 100","US SP 500","Wall Street 30","EURUSD","GBPUSD","USDJPY")

def config(db):
    row = db.execute("select value from controls where key=?", (PROFILE,)).fetchone()
    return json.loads(row[0]) if row else None

def family(symbol):
    if symbol in ("BTCUSD","ETHUSD","SOLUSD","XRPUSD"): return "crypto"
    if symbol in ("XAUUSD","XAGUSD"): return "metals"
    if symbol in ("US SP 500","US Tech 100","Wall Street 30"): return "indices"
    if symbol in ("EURUSD","GBPUSD","USDJPY"): return "fx"
    raise ValueError("unclassified_exposure")

def reduction(streak):
    return 1. if streak < 2 else .75 if streak == 2 else .5 if streak == 3 else .25

def advisory_rate(plan,shared,equity):
    rate=.005/(1+shared/max(equity*FAMILY_LIMIT,.01))
    if plan.get("expected_r") is not None and plan["expected_r"]<0:rate*=.75
    if plan.get("uncertainty") is not None and plan["uncertainty"]>1:rate*=.75
    return rate

@lru_cache(maxsize=48)
def closed_returns(mt,symbol,bound):
    end=datetime.fromtimestamp(bound-1,UTC)
    fn=getattr(mt,"copy_rates_from",None)
    rows=fn(symbol,mt.TIMEFRAME_H1,end,160) if fn else None
    if rows is None:return {}
    result={};prev_t=prev_px=None
    for row in rows:
        t,px=int(row["time"]),float(row["close"])
        if t+3600>bound:continue
        if prev_t==t-3600 and min(px,prev_px)>0:result[t]=math.log(px/prev_px)
        prev_t,prev_px=t,px
    return result

def correlated(mt,symbol,other,bound):
    if family(symbol)==family(other):return True
    a,b=(closed_returns(mt,s,bound) for s in (symbol,other))
    times=sorted(a.keys() & b.keys())[-48:]
    if len(times)<30 or bound-times[-1]>7200:return True
    try:return abs(correlation([a[t] for t in times],[b[t] for t in times]))>=.70
    except (ValueError,ArithmeticError):return True

def available(equity, opening, peak, used, shared, streak, rate=.005):
    values=(equity,opening,peak,used,shared,rate)
    if not all(math.isfinite(x) for x in values) or min(values[:3])<=0 or min(used,shared)<0 or not 0<rate<=.015:
        raise ValueError("invalid_risk_state")
    money=min(equity*rate*reduction(streak),equity*.03-used,equity*FAMILY_LIMIT-shared,
              equity-peak*.94-used,equity-opening*.96-used)
    if money<=0:raise ValueError("projected_capital_limit")
    return money

GOLD_PLAN_PREFIX = "gold-D:"
GOLD_MAGIC = 26082514


def held_gold(db, now_ms):
    """Only unsubmitted reservations expire. A handed-off intent owns its risk."""
    return [json.loads(row[0]) for row in db.execute("""
        select packet from plans where signal glob 'gold-D:*'
        and json_extract(packet,'$.expires_ms') > ?
        and not exists(select 1 from intents where intents.signal=plans.signal)
    """, (now_ms,))]


def risk_limit(db, mt, symbol, reports, equity, day, tagged, *, held=()):
    from . import demo
    positions,orders=mt.positions_get(),mt.orders_get()
    if positions is None or orders is None:
        raise ValueError("unpriced_account_exposure")
    gold_tickets = {kind: {ticket for r in reports if r.get("gold_accounting")
                           for ticket in r[kind]} for kind in ("positions","pending_order_tickets")}
    for inventory,kind in ((positions,"positions"), (orders,"pending_order_tickets")):
        for item in inventory:
            if item.magic==demo.MAGIC:
                continue
            if (item.magic!=GOLD_MAGIC or item.symbol!="XAUUSD" or item.ticket not in gold_tickets[kind]):
                raise ValueError(f"unpriced_account_exposure ticket={item.ticket} magic={item.magic}")
    pending = {o.ticket for o in orders}
    matched = {ticket for r in reports for ticket in r.get("pending_order_tickets", ())}
    if pending != matched:
        raise ValueError("unresolved_account_exposure")
    used=shared=0.
    margin_held=0.
    for plan in held:
        if symbol==plan["symbol"]:
            raise ValueError("existing_symbol_plan")
        risk, margin = plan["risk"], plan["margin"]
        if not all(math.isfinite(x) and x>0 for x in (risk,margin)):
            raise ValueError("unpriced_account_exposure")
        used+=risk
        margin_held+=margin
        if correlated(mt,symbol,plan["symbol"],int(time.time())//3600*3600):
            shared+=risk
    for r in reports:
        if r["state"] in ("CLOSED","REJECTED") and not r.get("pending_order_tickets"):
            continue
        if r["state"]=="OPEN" or (r["state"]=="ACKNOWLEDGED" and r.get("pending_order_tickets")):
            reserved=r["packet"]["risk"]+max(0,r["unrealized_net"] or 0)
            reserved=max(reserved,r.get("gold_stop_risk",0.))
            if not math.isfinite(reserved) or reserved<=0:
                raise ValueError("unpriced_account_exposure")
            used+=reserved
            if correlated(mt,symbol,r["symbol"],int(time.time())//3600*3600):shared+=reserved
        else:
            raise ValueError("unresolved_account_exposure")
    streak=0
    for r in sorted((r for r in reports if r["state"]=="CLOSED"),key=lambda r:r["exit_time_ms"],reverse=True):
        if r["diagnostics"]["realized_net"]>=0:break
        streak+=1
    opening,peak=db.execute("select opening,(select max(peak) from equity) from equity where day=?",(day,)).fetchone()
    rate = CRYPTO_BASE_RATE if family(symbol) == "crypto" else LIMITS["per_trade"]
    budget=min(available(equity,opening,peak,used,shared,streak,rate),available(*tagged,used,shared,streak,rate))
    return budget,dict(equity=equity,rate=rate,allocated_usd=budget,aggregate_before=used,
                       family=family(symbol),family_before=shared,losing_streak=streak,margin_held=margin_held)

def geometry(mt,snap,side,sl,tp,cost):
    spec=snap["contract"]; symbol=snap["symbol"];quote=snap["quote"]
    action=mt.ORDER_TYPE_BUY if side=="BUY" else mt.ORDER_TYPE_SELL
    entry=quote["ask" if side=="BUY" else "bid"]
    # Use a larger contractual reference to avoid cent rounding at tiny volumes.
    ref=min(spec["volume_max"],max(1.,spec["volume_min"]))
    stop=mt.order_calc_profit(action,symbol,ref,entry,sl)
    target=mt.order_calc_profit(action,symbol,ref,entry,tp)
    margin=mt.order_calc_margin(action,symbol,ref,entry)
    if not all(isinstance(x,(float,int)) and math.isfinite(x) for x in (stop,target,margin,cost)) or not stop<0<target or min(cost,margin)<=0:
        raise ValueError("invalid_capital_contract")
    sign=1 if side=="BUY" else -1
    mark=quote["bid" if side=="BUY" else "ask"]
    tick=spec["trade_tick_size"]
    if min((mark-sl)*sign,(tp-mark)*sign)<max(tick,spec["trade_stops_level"]*spec["point"]) or any(abs(p/tick-round(p/tick))>1e-6 for p in (sl,tp)):
        raise ValueError("invalid_capital_protection")
    return dict(symbol=symbol,side=sign,entry=entry,stop=sl,target=tp,
                unit=-stop/ref+cost,target_net=target/ref-cost,scale=-stop/ref/abs(entry-sl),
                cost=cost,margin_unit=margin/ref,contract=spec,spread=quote["ask"]-quote["bid"],
                margin_free=snap["account"]["margin_free"],quote_ms=quote["source_ms"],
                correlated_symbols=[s for s in SYMBOLS if correlated(mt,symbol,s,quote["source_ms"]//3600000*3600)])

def capture(db,signal,arm,bar,snap,plan):
    db.execute("insert or ignore into capital_candidates values(?,?,?,?,?)",
               (signal,arm,bar,time.time_ns()//1000000,json.dumps(plan,allow_nan=False)))
