"""Short-lived read-only session to the already running, pinned demo terminal."""
import threading
import time
import math
from contextlib import closing
import sqlite3
from .access import ROOT

lock=threading.Lock()
last_read=0.
previous={}
def snapshot():
    global last_read,previous
    with lock:
        if time.monotonic()-last_read<8:return previous
        import MetaTrader5 as mt
        import psutil
        result={}
        if any((p.info["name"] or "").lower()=="terminal64.exe" for p in psutil.process_iter(["name"])) and mt.initialize(timeout=2500):
            try:
                from evolution.demo_live import authority
                with closing(sqlite3.connect((ROOT/"evolution/runtime/demo-live.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
                    db.row_factory=sqlite3.Row
                    authority(db,mt,execution=False)
                    a=mt.account_info()
                    if str(a.login)!=db.execute("select login from authority where id=1").fetchone()[0] or a.server!="Deriv-Demo" or a.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:return {}
                    from evolution.demo import MAGIC
                    positions=mt.positions_get();orders=mt.orders_get()
                    result=dict(balance=a.balance,equity=a.equity,margin_free=a.margin_free,margin_used=a.margin,profit=a.profit,currency=a.currency,broker=a.company,account="Demo autorizada",observed_ms=int(time.time()*1000))
                    from .analytics import SYMBOLS
                    quotes={}
                    for symbol in SYMBOLS:
                        tick=mt.symbol_info_tick(symbol)
                        received=time.time_ns()//1000000
                        valid=tick and math.isfinite(tick.bid) and math.isfinite(tick.ask) and 0<tick.bid<=tick.ask
                        age=received-tick.time_msc if valid else None
                        status="sin cotización" if age is None else "futura" if age<0 else "vencida" if age>=180000 else "observada"
                        quotes[symbol]=dict(estado_tick_mt5=status,edad_al_leer_ms=age,
                            tick_ms=tick.time_msc if valid else None,bid_mt5=tick.bid if status=="observada" else None,
                            ask_mt5=tick.ask if status=="observada" else None)
                    result["direct_quotes"]=quotes
                    if positions is not None:
                        result["owned_positions"]={p.ticket:dict(current=p.price_current,swap=p.swap,profit=p.profit,sl=p.sl,tp=p.tp) for p in positions if p.magic==MAGIC}
                    if orders is not None:
                        result["owned_orders"]=[dict(symbol=o.symbol,volume=o.volume_current,price=o.price_open,sl=o.sl,tp=o.tp,type=o.type) for o in orders if o.magic==MAGIC]
            except (RuntimeError,ValueError,AttributeError,sqlite3.Error):result={}
            finally:mt.shutdown()
        previous=result;last_read=time.monotonic()
        return result
