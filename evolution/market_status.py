"""Per-symbol display checks; actual tickets are revalidated by demo_live."""
import math
import json
from datetime import datetime, timezone
from functools import lru_cache
import sys
import time
from . import demo
from .memory import Q71, now_ms, utc, replay

@lru_cache(maxsize=1)
def session_calendar():
    path = Q71.parent / "quantum_q72" / "Q72_BROKER_CALENDAR_EVIDENCE.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if data.get("account_server") == "Deriv-Demo" else {}

def stale_status(symbol, at_ms, calendar=None):
    calendar = session_calendar() if calendar is None else calendar
    spec = calendar.get("symbols", {}).get(symbol, {})
    for interval in spec.get("confirmed_dated_intervals", []):
        if interval.get("source") and interval["start_ms"] <= at_ms < interval["end_ms"]:
            return "market_closed_holiday" if interval["status"] == "closed" else "stale_quote"
    week = spec.get("weekly_structure")
    if not week or week.get("timezone") != "GMT":
        return "stale_quote"
    at = datetime.fromtimestamp(at_ms / 1000, timezone.utc)
    day, minute = at.weekday(), at.strftime("%H:%M")
    if day == 5 or day == 4 and minute >= week["friday_closes"] or day == 6 and minute < week["sunday_opens"]:
        return "market_closed_weekend"
    if day < 4 and week["daily_pause_from"] <= minute < week["daily_pause_to"]:
        return "market_closed_daily_break"
    return "stale_quote_session_unverified"

def quote_diagnostic(symbol, error, stamp):
    if isinstance(error, str) and error.startswith(f"{symbol}/stale_quote/market_ms="):
        return stale_status(symbol, stamp)
    return None

def scan(mt,pin):
    sys.path.insert(0,str(Q71))
    from clock_probe import read_clock
    start,mono=time.time_ns(),time.monotonic_ns()
    refs=[read_clock(host) for host in ("time.windows.com","time.cloudflare.com")]
    result={}
    for s in replay.SPECS:
        a=mt.account_info()
        reasons=demo.account_checks(mt,a,mt.terminal_info(),pin)
        if reasons:
            result[s]=dict(utc=utc(now_ms()),blockers=reasons)
            continue
        contract=mt.symbol_info(s)
        q=mt.symbol_info_tick(s)
        stamp=time.time_ns()
        drift=(stamp-start-(time.monotonic_ns()-mono))/1e6
        temporal=demo.clock_ok(q,stamp/1e6,refs,drift)
        if temporal: reasons.append(stale_status(s, stamp//1000000) if temporal=="stale_quote" else temporal)
        if not contract or not contract.visible or contract.trade_mode!=mt.SYMBOL_TRADE_MODE_FULL:
            reasons.append("symbol_not_tradeable")
        margin=None
        if contract and q:
            margin=mt.order_calc_margin(mt.ORDER_TYPE_BUY,s,contract.volume_min,q.ask)
            if margin is None or not math.isfinite(margin) or not 0<margin<=a.margin_free: reasons.append("minimum_buy_margin_unverified")
        inv=demo.inventory(mt,s)
        reasons.extend(i for i in inv["blockers"] if i!="unexpected_evolution_inventory")
        result[s]=dict(utc=utc(stamp//1000000),blockers=reasons,visible=bool(contract and contract.visible),
                       age_ms=stamp/1e6-q.time_msc if q else None,minimum_buy_margin=margin)
    return result
