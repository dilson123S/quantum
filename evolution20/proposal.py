"""Build a shadow proposal for a naturally observed Tokyo expansion. No sender is imported."""
from datetime import datetime,UTC
from pathlib import Path
import json
import math
import sys
import MetaTrader5 as mt
from evolution import demo
from evolution.memory import Q71
from .observer import ro
from .rules import OUT,session
import pandas as pd
ARM="session_expansion/M15/USDJPY"
def proposal(features,bar_ms,now_ms):
    if features.get("arm")!=ARM or features.get("symbol")!="USDJPY" or features.get("side") not in (-1,1):raise ValueError("identity")
    if bar_ms%900000 or not bar_ms<=now_ms<bar_ms+180000:raise ValueError("bar freshness")
    if session(pd.to_datetime([bar_ms],unit="ms",utc=True))[0]!="Tokyo":raise ValueError("session")
    distance=features.get("stop_distance")
    if not distance or not math.isfinite(distance) or distance<=0 or not features.get("accepted"):raise ValueError("invalid technical signal")
    return dict(signal=f"2:{ARM}:{bar_ms}",candidate=ARM,symbol="USDJPY",risk_limit=.001,side=int(features["side"]),stop_distance=distance,target_r=1.5,hold_minutes=240,authority="shadow")
def check():
    sys.path.insert(0,str(Q71))
    from clock_probe import read_clock
    if not mt.initialize():raise RuntimeError("MT5 unavailable")
    try:
        with ro(OUT.parents[1]/"evolution/runtime/demo-live.sqlite3") as c:
            pin=c.execute("select login from authority where id=1").fetchone()[0]
            tokyo=c.execute("select value from controls where key='tokyo_m15_demo'").fetchone()
            enabled=tokyo is not None and str(tokyo[0])==str(pin)
            open_intents=c.execute("select count(*) from intents where state not in ('REJECTED','CLOSED')").fetchone()[0]
        deadline=int(datetime.now(UTC).timestamp()*1000)+5000
        snap=demo.broker_snapshot(mt,"USDJPY",pin,read_clock,retry_until_ms=deadline)
        report={k:snap.get(k) for k in ("utc","blockers","quote","minimum_buy_margin","contract")}
        a=mt.account_info();report.update(max_risk_usd=a.equity*.001,open_intents=open_intents,
            open_positions=len(mt.positions_get()),authority="demo_enabled" if enabled else "not_enabled",requires="natural eligible signal" if enabled else "candidate-specific demo authorization")
        (OUT/"pilot_preflight.json").write_text(json.dumps(report,indent=2))
        with (OUT/"pilot_checks.jsonl").open("a",encoding="utf8") as log:log.write(json.dumps(report)+"\n")
    finally:mt.shutdown()
if __name__=="__main__":check()
