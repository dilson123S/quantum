"""Authorize only the Tokyo candidate in the existing demo ledger."""
from contextlib import closing
import argparse,json,sys
from datetime import datetime,UTC
from pathlib import Path
import MetaTrader5 as mt
from evolution import demo,demo_live as live
from evolution.memory import RESULTS,Q71,now_ms
from evolution20.rules import OUT
def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=["check","enable","disable"]);mode=p.parse_args().action
    with closing(live.open_live()) as db:
        if mode=="disable":
            with db:db.execute("delete from controls where key='tokyo_m15_demo'")
            return
        if not mt.initialize():raise RuntimeError(mt.last_error())
        try:
            auth=live.authority(db,mt)
            if not live.pilot_enabled(db,auth):raise ValueError("Nasdaq authorization missing")
            sys.path.insert(0,str(Q71))
            from clock_probe import read_clock
            r=live.reconcile_demo(db,mt)
            snap=demo.broker_snapshot(mt,"USDJPY",auth["login"],read_clock,retry_until_ms=now_ms()+5000)
            bad=set(snap["blockers"])-{"unexpected_evolution_inventory","unexpected_evolution_broker_history"}
            h=json.loads((RESULTS/"observer.json").read_text())
            if not 0<=now_ms()-int(datetime.fromisoformat(h["at_utc"]).timestamp()*1000)<90000 or h["connection"]!="Deriv-Demo":bad.add("heartbeat")
            if any(x["state"] not in ("CLOSED","REJECTED") for x in r):bad.add("book_not_flat")
            if db.execute("select 1 from controls where key in ('stop','flatten')").fetchone():bad.add("stop_latched")
            a=mt.account_info()
            print(json.dumps(dict(utc=datetime.now(UTC).isoformat(),blockers=sorted(bad),pid=h["pid"],equity=a.equity,
                positions=len(mt.positions_get()),orders=len(mt.orders_get()),intents=len(r),margin=snap.get("minimum_buy_margin"),tokyo=h.get("tokyo_m15"))))
            if bad:raise SystemExit(2)
            if mode=="enable":
                if h.get("tokyo_m15")!="disabled":raise ValueError("check coordinator version")
                with db:
                    db.execute("begin immediate")
                    live.authority(db,mt)
                    if db.execute("select 1 from controls where key in ('stop','flatten')").fetchone():raise ValueError("stop")
                    db.execute("insert or replace into controls values('tokyo_m15_demo',?)",(auth["login"],))
        finally:mt.shutdown()
if __name__=="__main__":main()
