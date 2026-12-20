"""Clock-preserving acquisition. History can supply decision context only."""
import math
import time
from datetime import datetime,UTC
from types import SimpleNamespace

def acquire(mt,symbol,clock,*,floor=0,deadline=None,context=False):
    start=clock()
    end=min(start+1400,deadline if deadline is not None else start+1400)
    q=None
    first_reason=None
    reason="entry_window_elapsed"
    for attempt in range(5):
        if clock()>end:break
        q=mt.symbol_info_tick(symbol)
        at=clock()
        if at>end:break
        if q is None:
            terminal=mt.terminal_info()
            reason="disconnected" if not terminal or not terminal.connected else "missing_quote"
        elif not (0<q.bid<=q.ask and math.isfinite(q.ask)):reason="invalid_price"
        elif q.time_msc>at:reason="future_quote"
        elif at-q.time_msc>=180000:reason="stale_quote"
        elif q.time_msc<floor:reason="before_signal"
        else:return q,at,dict(source="direct",attempts=attempt+1,latency_ms=at-start,age_ms=at-q.time_msc,first_issue=first_reason)
        first_reason=first_reason or reason
        if context and q is not None and hasattr(mt,"copy_ticks_range") and reason in ("before_signal","future_quote"):
            lo=max(floor,at-2000)
            if lo<=at:
                utc=lambda ts:datetime.fromtimestamp(ts/1000,UTC)
                raw=mt.copy_ticks_range(symbol,utc(lo),utc(at),mt.COPY_TICKS_ALL)
                received=clock()
                if raw is not None and received<=end:
                    valid=raw[(raw["time_msc"]>=lo)&(raw["time_msc"]<=at)&(raw["bid"]>0)&(raw["ask"]>=raw["bid"])]
                    if len(valid):
                        last=valid[-1]
                        if math.isfinite(last["ask"]):
                            quote=SimpleNamespace(time_msc=int(last["time_msc"]),bid=float(last["bid"]),ask=float(last["ask"]))
                            return quote,received,dict(source="incremental_context",attempts=attempt+1,latency_ms=received-start,age_ms=received-quote.time_msc,first_issue=first_reason)
        if attempt<4:time.sleep(min(.22,max(0,end-clock())/1000))
    raise ValueError(f"{symbol}/{reason}/market_ms={getattr(q,'time_msc',None)}/received_ms={clock()}/start_ms={start}")
