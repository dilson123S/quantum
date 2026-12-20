"""Read-only paired quote probe for the eight Evolution instruments."""
from collections import Counter
from datetime import UTC,datetime
import json
import sys
import time
import MetaTrader5 as mt
from evolution.memory import Q71
from .observer import now
from .catalog import PAIRS
from .costs import OUT
from strategy_lab.market import archive
from .quotes13 import acquire

def run():
    sys.path.insert(0,str(Q71))
    from clock_probe import read_clock
    refs=[read_clock(k) for k in ("time.windows.com","time.cloudflare.com")]
    rows=[]
    if not mt.initialize():raise ValueError("terminal unavailable")
    try:
        a=mt.account_info()
        if not a or a.server!="Deriv-Demo" or a.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:raise ValueError("invalid demo")
        for _ in range(6):
            for s in archive.SPECS:
                q=mt.symbol_info_tick(s); stamp=now()
                age=stamp-q.time_msc if q else None
                row=dict(symbol=s,sample_ms=stamp,direct_age_ms=age,old_valid=bool(q and 0<q.bid<=q.ask and 0<=age<180000))
                for mode in ("context","direct"):
                    try:
                        cq,receive,meta=acquire(mt,s,now,context=mode=="context")
                        row[mode]=dict(**meta,source_ms=cq.time_msc,received_ms=receive)
                    except ValueError as exc:row[mode]=dict(error=str(exc))
                rows.append(row)
            time.sleep(.15)
    finally:mt.shutdown()
    (OUT/"quote_probe13.json").write_text(json.dumps(dict(utc=datetime.now(UTC).isoformat(),references=refs,rows=rows),indent=2))
if __name__=="__main__":run()
