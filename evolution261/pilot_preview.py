"""Read-only preflight for a future SOL pilot in the central demo coordinator."""
from evolution25.sizing import guardian,lot_down
from evolution26.pricing import bracket
from evolution26.feed import mt,now

def preview(signal,equity,opening,peak,used,correlated,streak,halt,free_margin):
    if signal["arm"]!="SOLUSD/pullback/M15" or signal["symbol"]!="SOLUSD":
        raise ValueError("unknown specialist")
    if mt.account_info().trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO or mt.account_info().server!="Deriv-Demo":
        raise ValueError("unauthorized account")
    q=mt.symbol_info_tick("SOLUSD");s=mt.symbol_info("SOLUSD")
    stamp=now()
    if not q or not s or s.trade_mode!=mt.SYMBOL_TRADE_MODE_FULL or not 0<=stamp-q.time_msc<30000 or not 0<q.bid<=q.ask or not 0<=stamp-signal["ms"]<180000:
        raise ValueError("invalid market or stale signal")
    plan=bracket(signal,q.bid,q.ask,s._asdict(),1)
    if not plan:raise ValueError("invalid bracket")
    side=mt.ORDER_TYPE_BUY if signal["side"]==1 else mt.ORDER_TYPE_SELL
    loss=mt.order_calc_profit(side,s.name,s.volume_min,plan["entry"],plan["stop"])
    if loss is None or loss>=0:raise ValueError("unvalued stop")
    unit=max(plan["unit"],-loss/s.volume_min+plan["fee"]+2*s.point*s.trade_contract_size)
    budget=guardian(equity,opening,peak,used,correlated,streak,.0005,.0075,halt)
    volume=lot_down(budget,unit,s.volume_min,s.volume_max,s.volume_step)
    margin=mt.order_calc_margin(side,s.name,volume,plan["entry"])
    if margin is None or not 0<margin<=free_margin:raise ValueError("margin")
    return dict(enabled=False,mode="preview_only",id=f"SOLUSD/pullback/M15/{signal['ms']}",volume=volume,risk=unit*volume,margin=margin,stop=plan["stop"],target=plan["target"])
