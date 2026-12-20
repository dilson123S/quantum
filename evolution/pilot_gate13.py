"""Inspect or change the Nasdaq pilot flag on the existing coordinator."""
import argparse
from contextlib import closing
import json
import sys
from . import demo,demo_live
from .memory import Q71,RESULTS,now_ms
from .pilot13 import SOURCE

def main():
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["check","enable","disable"])
    action=p.parse_args().action
    with closing(demo_live.open_live()) as ledger:
        if action=="disable":
            with ledger:ledger.execute("DELETE FROM controls WHERE key='nasdaq_m30_demo'")
            return
        import MetaTrader5 as mt
        if not mt.initialize():raise ValueError("MT5 unavailable")
        try:
            auth=demo_live.authority(ledger,mt)
            sys.path.insert(0,str(Q71))
            from clock_probe import read_clock
            symbol="US Tech 100"
            snap=demo.broker_snapshot(mt,symbol,auth["login"],read_clock,retry_until_ms=now_ms()+5000)
            reports=demo_live.reconcile_demo(ledger,mt)
            blockers=[x for x in snap["blockers"] if x not in {"unexpected_evolution_broker_history","unexpected_evolution_inventory"}]
            if any(r["state"] not in ("CLOSED","REJECTED") for r in reports):blockers.append("transition_requires_flat_book")
            if ledger.execute("SELECT 1 FROM controls WHERE key IN ('stop','flatten')").fetchone():blockers.append("kill_switch")
            hb=json.loads((RESULTS/"observer.json").read_text())
            from datetime import datetime
            if not 0<=now_ms()-datetime.fromisoformat(hb["at_utc"]).timestamp()*1000<90000 or hb.get("connection")!="Deriv-Demo":
                blockers.append("executor_heartbeat")
            replay=json.loads((SOURCE.parents[1]/"results/pilot13_replay.json").read_text())
            initial=snap["account"]["equity"]
            for capital in (10000.,initial):
                r={x["policy"]:x["net"] for x in replay["rows"] if abs(x["initial"]-capital)<.01}
                if not r or r["technical"]<=r["B1"]:blockers.append("reduced_risk_replay")
            output=dict(at_ms=now_ms(),equity=initial,blockers=blockers,quote=snap.get("quote"),
                        minimum_margin=snap.get("minimum_buy_margin"),acquisition_error=snap.get("acquisition_error"),spec=snap.get("contract"),
                        supervisor_transition_pending="pilot_m30" not in hb)
            print(json.dumps(output))
            if action=="enable":
                if blockers or output["supervisor_transition_pending"]:raise ValueError("pilot prerequisites incomplete")
                with ledger:
                    ledger.execute("BEGIN IMMEDIATE")
                    demo_live.authority(ledger,mt)
                    if ledger.execute("SELECT 1 FROM controls WHERE key IN ('stop','flatten')").fetchone():raise ValueError("stop")
                    ledger.execute("INSERT OR REPLACE INTO controls VALUES ('nasdaq_m30_demo',?)",(auth["login"],))
        finally:mt.shutdown()
if __name__=="__main__":main()
