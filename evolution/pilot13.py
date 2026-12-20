"""In-process bridge from the sealed M30 signal into Evolution's single demo ledger."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from .demo_live import PILOT,TOKYO,pilot_enabled,submit_demo
from .memory import now_ms,save

SOURCE=Path(__file__).resolve().parents[1]/"specialist_lab/prospective/memory.sqlite3"

def poll(memory,ledger,mt,read_clock,candidate=PILOT):
    auth=ledger.execute("SELECT * FROM authority WHERE id=1").fetchone()
    if not auth or not pilot_enabled(ledger,auth,candidate):return "disabled"
    now=now_ms()
    symbol,minutes,strategy=("USDJPY",15,"volatility_expansion") if candidate==TOKYO else ("US Tech 100",30,"mean_reversion")
    if candidate==TOKYO:
        from evolution20.rules import session
        import pandas as pd
        bar=now//900000*900000
        if session(pd.to_datetime([bar],unit="ms",utc=True))[0]!="Tokyo":return "waiting_session"
    with closing(sqlite3.connect(SOURCE.as_uri()+"?mode=ro",uri=True,timeout=2)) as src:
        src.row_factory=sqlite3.Row
        r=src.execute("""SELECT * FROM opportunities WHERE symbol=?
            AND minutes=? AND strategy=? AND technical='ACCEPT'
            AND signal_ms>? AND sealed_ms<=? ORDER BY signal_ms DESC LIMIT 1""",(symbol,minutes,strategy,now-180000,now)).fetchone()
    if not r:return "waiting"
    key=f"demo:{candidate}:{r['signal_ms']}"
    if memory.execute("SELECT 1 FROM opportunities WHERE id=?",(key,)).fetchone():return "already_recorded"
    f=json.loads(r["features"]);cost=json.loads(r["cost"]);pred=json.loads(r["prediction"])
    if not r["signal_ms"]<=r["sealed_ms"]<=now or f.get("hold_bars")!=240//minutes or f.get("target_r")!=1.5:
        raise ValueError("unverified_specialist_signal")
    unit_cost=cost.get("expected_cost_unit")
    from . import capital
    if capital.config(ledger):
        extras=[cost.get(k) for k in ("expected_fee_unit","expected_slippage_unit","expected_carry_debit_unit")]
        unit_cost=sum(extras) if all(isinstance(v,(int,float)) and v>=0 for v in extras) else None
    reason="ready" if unit_cost and unit_cost>0 and cost.get("quote_ms",0)>=r["signal_ms"] else "cost_context_missing"
    with memory:
        save(memory,key,"demo",r["symbol"],candidate,now,"pending" if reason=="ready" else "rejected",reason,
             f,{"signal_ms":r["signal_ms"],"side":f["side"],"shadow_id":r["id"]},"sealed specialist 1.3",prediction=pred)
        memory.execute("UPDATE opportunities SET strategy=? WHERE id=?",(f"{strategy}/M{minutes}"+("/Tokyo" if candidate==TOKYO else ""),key))
    if reason!="ready":return reason
    try:
        receipt=submit_demo(ledger,mt,candidate=candidate,signal=key,symbol=r["symbol"],bar_close_ms=r["signal_ms"],
            side="BUY" if f["side"]==1 else "SELL",sl=None,tp=None,pilot_distance=f["stop_distance"],
            read_clock=read_clock,cost_per_lot=unit_cost,signal_context=f,expected_net_r=pred.get("expected_net_r"))
        return receipt["state"]
    except (ValueError,RuntimeError) as exc:
        if not ledger.execute("SELECT 1 FROM intents WHERE signal=?",(key,)).fetchone():
            with memory:memory.execute("UPDATE opportunities SET decision='rejected',reason=? WHERE id=?",(str(exc),key))
        raise
