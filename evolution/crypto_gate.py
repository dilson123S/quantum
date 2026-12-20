"""Read-only MT5 order checks, with an explicit switch to arm passing specialists."""
import argparse
from contextlib import closing
import json
import sys
from datetime import UTC,datetime
import MetaTrader5 as mt
from . import demo
from .crypto_demo import CRYPTO, protections,size_crypto, SOURCE, readonly, now_ms
from .demo_live import open_live, authority, filling, FLAGS, reconcile_demo
from .memory import Q71
sys.path.insert(0,str(Q71))
from clock_probe import read_clock

def check(ledger,symbol,signal=None,*,experimental=False):
    from . import capital
    auth=authority(ledger,mt)
    snap=demo.broker_snapshot(mt,symbol,auth["login"],read_clock)
    issues=set(snap["blockers"])-{"unexpected_evolution_inventory","unexpected_evolution_broker_history"}
    if issues:raise ValueError(",".join(sorted(issues)))
    reports=reconcile_demo(ledger,mt)
    if any(r["state"] not in ("CLOSED","REJECTED") and
           (r["state"]!="OPEN" or r["symbol"]==symbol) for r in reports):
        raise ValueError("inventory_requires_review")
    demo.check_loss_latches(ledger,datetime.now(UTC).date().isoformat())
    if ledger.execute("select 1 from controls where key in ('stop','flatten')").fetchone():
        raise ValueError("stop_latched")
    # Use frozen structural stop geometry on closed bars for read-only contract probes.
    import pandas as pd
    rates=mt.copy_rates_from_pos(symbol,mt.TIMEFRAME_M15,1,24)
    if rates is None or len(rates)!=24:raise ValueError("missing_closed_M15")
    bars=pd.DataFrame(rates)
    if not 0<=now_ms()-(int(bars.time.iloc[-1])+900)*1000<900000:raise ValueError("stale_M15")
    prev=bars.close.shift()
    atr=pd.concat([bars.high-bars.low,(bars.high-prev).abs(),(bars.low-prev).abs()],axis=1).max(axis=1).tail(16).mean()
    checked={}
    for side in (("BUY","SELL") if signal is None else ("BUY" if signal["side"]==1 else "SELL",)):
        swing=(bars.close.iloc[-1]-bars.low.tail(4).min() if side=="BUY" else bars.high.tail(4).max()-bars.close.iloc[-1])
        dist=max(1.25*atr,swing) if signal is None else signal["dist"]
        sl,tp,cost=protections(mt,snap,side,dist,now_ms())
        packet=size_crypto(mt,snap,side,sl,tp,cost,snap["account"]["equity"]*(.005 if experimental or capital.config(ledger) else .0005))
        req=dict(action=mt.TRADE_ACTION_DEAL,symbol=symbol,volume=packet["volume"],
            type=mt.ORDER_TYPE_BUY if side=="BUY" else mt.ORDER_TYPE_SELL,price=packet["requested_price"],
            sl=sl,tp=tp,deviation=0,magic=demo.MAGIC,type_time=mt.ORDER_TIME_GTC,type_filling=filling(mt,symbol))
        result=mt.order_check(req)
        if result is None or result.retcode:raise ValueError(str(mt.last_error() if result is None else result.comment))
        checked[side]=dict(volume=packet["volume"],risk=packet["risk"],margin=packet["margin"],retcode=result.retcode)
    return checked

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--arm",action="store_true");args=ap.parse_args()
    if not mt.initialize():raise RuntimeError(mt.last_error())
    try:
        with closing(open_live()) as ledger, closing(readonly(SOURCE)) as src:
            for symbol in dict.fromkeys(CRYPTO.values()):
                arm=symbol+"/pullback/M15"
                try:
                    details=check(ledger,symbol)
                    if args.arm:
                        auth=authority(ledger,mt)
                        with ledger:
                            ledger.execute("insert or ignore into controls values(?,?)",("crypto_since_"+symbol,str(now_ms())))
                            ledger.execute("insert or ignore into controls values(?,?)",(FLAGS[arm],auth["login"]))
                    print(symbol,details,"arm_requested",args.arm)
                except ValueError as exc:
                    if args.arm and str(exc)=="minimum_lot_exceeds_budget":
                        auth=authority(ledger,mt)
                        with ledger:
                            ledger.execute("insert or ignore into controls values(?,?)",("crypto_since_"+symbol,str(now_ms())))
                            ledger.execute("insert or ignore into controls values(?,?)",("crypto_conditional_"+symbol,auth["login"]))
                    print(symbol,"BLOCKED",str(exc))
    finally:mt.shutdown()
if __name__=="__main__":main()
