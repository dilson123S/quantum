"""Deriv-Demo. One reconciler, existing exits, and the four explicitly armed sources."""
import argparse
import hashlib
from pathlib import Path
from contextlib import closing,contextmanager
from functools import lru_cache
import json
import os
import sqlite3
import time

from . import demo, fundamentals, four_demo
from .memory import (RESULTS, now_ms, utc, save, clean, connect, market_features, replay)
from .context import exit_context
from .reporting import publish, render
import feed

# Historical account binding only. Never used to choose a new entry.
CANDIDATE="evolution-b1-ne-v1"
SOURCE_SHA=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
H=replay.H


def reconcile(c, rows, adapter):
    for row in rows:
        if row.get("gold_accounting"):
            continue  # Account-wide risk only. Experience ownership stays with gold D.
        signal=row["signal"]
        r=c.execute("SELECT * FROM opportunities WHERE id=? AND origin='demo'",(signal,)).fetchone()
        if not r: raise ValueError("Ejecución sin contexto original en memoria")
        p=row["packet"]; d=row["diagnostics"];t=json.loads(r["ticket"])
        t.update(risk=p["risk"],volume=row["volume"],entry_price=d["executed_price"],fill_ms=row["entry_time_ms"],
                 requested_price=p["requested_price"],stop=p["stop_loss"],target=p["take_profit"],broker=row)
        outcome=None
        state=row["state"]
        status={"OPEN":"accepted","CLOSED":"accepted","REJECTED":"rejected"}.get(state,"pending")
        c.execute("UPDATE opportunities SET ticket=?,decision=?,reason=? WHERE id=?",
                  (json.dumps(t,allow_nan=False),status,d["rejection"] or state,signal))
        if state=="CLOSED":
            if c.execute("SELECT 1 FROM outcomes WHERE id=?",(signal,)).fetchone(): continue
            exit_hour=row["exit_time_ms"]//H*H
            try: exit_regime=latest_context(adapter,row["symbol"],exit_hour).get("regime")
            except (ValueError,RuntimeError,KeyError,OSError): exit_regime=None
            events=fundamentals.known(c,row["exit_time_ms"],0)
            overlaps=[ev for ev in events if row["entry_time_ms"]<=ev["event_ms"]<=row["exit_time_ms"] and ev["kind"]=="release"]
            outcome=dict(exit_ms=row["exit_time_ms"],reason=str(row["exit_reasons"]),net=d["realized_net"],
                      r=d["realized_net"]/p["risk"],exit_price=row["exit_price"],fee=-d["commission"],swap=d["swap"],
                      spread=None,slip=None,mfe_usd=row.get("sampled_mfe_usd"),
                      mae_usd=row.get("sampled_mae_usd"),excursion_basis="muestreo del observador",execution=d,exit_regime=exit_regime,verified_event_overlap=bool(overlaps) if overlaps else None,observed_events=overlaps)
            try:
                bars=adapter.bars(row["symbol"],exit_hour)
                book=market_features(bars.loc[bars.time+H<=exit_hour],replay.SPECS[row["symbol"]]["point"])
                outcome.update(exit_context(json.loads(r["features"]),book,row["exit_time_ms"]))
            except (ValueError,RuntimeError,KeyError,OSError):
                pass
            save(c,signal,"demo",row["symbol"],CANDIDATE,r["decision_ms"],status,state,json.loads(r["features"]),t,r["source"],outcome)
    c.commit()


@lru_cache(maxsize=16)
def latest_context(adapter,symbol,hour):
    bars=adapter.bars(symbol,hour)
    book=market_features(bars.loc[bars.time+H<=hour],replay.SPECS[symbol]["point"])
    return clean(book.loc[hour].to_dict()) if hour in book.index else dict(time=hour,side=0,technical_reason="missing_closed_bar")

def observe(c, adapter, live_db):
    from .demo_live import service_demo, authority, latch
    from . import capital
    import MetaTrader5 as mt
    adapter.connect()
    authority(live_db, mt, CANDIDATE, execution=False)
    if not live_db.execute("SELECT 1 FROM controls WHERE key='stop'").fetchone() and not four_demo.auth(live_db):
        latch(live_db)
    reports = service_demo(live_db, mt)
    reconcile(c, reports, adapter)
    account = mt.account_info()
    slots = mt.positions_get()
    if not account or slots is None:
        raise ValueError("Inventario desconocido")
    authority(live_db, mt, CANDIDATE, execution=False)
    profile = capital.config(live_db)
    armed = four_demo.auth(live_db)
    sources = four_demo.monitor(live_db)
    ready = [k for k,v in sources.items() if v.get("eligible")]
    limits = dict(capital.LIMITS, crypto_per_trade=capital.CRYPTO_BASE_RATE) if profile else demo.LIMITS
    return dict(
        pid=os.getpid(), at_utc=utc(now_ms()), mode="demo_autorizada", connection="Deriv-Demo",
        management_only=not bool(armed), entries_enabled=bool(armed and ready),
        active_strategies=list(sources), champion=None, demo_sources=sources, ready_sources=ready,
        four_demo_armed=bool(armed), four_demo_since=armed["since"] if armed else None,
        four_demo_limits=four_demo.POLICY, four_demo_hash=four_demo.BOOT_HASH,
        pilot_m30="retirado", tokyo_m15="retirado", crypto_specialists={}, crypto_demo={},
        expanded_bracket_specialists=[], regimes={}, errors={}, magic=demo.MAGIC,
        account=dict(balance=account.balance, equity=account.equity),
        evolution_positions=sum(p.magic == demo.MAGIC for p in slots),
        unresolved_intents=sum(r["state"] not in ("REJECTED","CLOSED") for r in reports),
        confirmed_closes=sum(r["state"]=="CLOSED" for r in reports),
        capital_profile=profile, risk_limits=limits,
        draining=(RESULTS/"demo-supervisor.stop").exists(),
    )


@contextmanager
def worker_lock():
    import msvcrt
    with (RESULTS/"worker.lock").open("a+b") as f:
        if f.tell()==0: f.write(b"0");f.flush()
        f.seek(0)
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        try: yield
        finally:
            f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=["demo","report"])
    a=parser.parse_args()
    with closing(connect()) as c:
        if a.action=="report":
            render(c)
            return
        import MetaTrader5 as mt
        from contextlib import ExitStack
        with worker_lock(),ExitStack() as stack:
            from .demo_live import open_live,authority
            live=stack.enter_context(closing(open_live()))
            if not mt.initialize(): raise RuntimeError("MT5 desconectado")
            authority(live,mt,CANDIDATE,execution=False)
            from .reporting import record_process
            record_process("executor",SOURCE_SHA)
            adapter=feed.Feed()
            stack.callback(mt.shutdown)
            last_report=0
            last_scan=0
            scans={}
            boot=now_ms()
            while True:
                started=now_ms()
                try:
                    state=observe(c,adapter,live)
                except (RuntimeError,ValueError,OSError,sqlite3.Error) as exc:
                    live.rollback()
                    c.rollback()
                    state=dict(pid=os.getpid(),at_utc=utc(started),mode=a.action,connection="bloqueada",error=str(exc))
                if live and state.get("connection")=="Deriv-Demo":
                    if started-last_scan>=45000:
                        try:
                            from .market_status import scan
                            pin=live.execute("SELECT login FROM authority WHERE id=1").fetchone()[0]
                            scans=scan(mt,pin)
                        except (ValueError,OSError,RuntimeError) as exc:
                            state["errors"]["market_status"]=str(exc)
                        last_scan=started
                    state["preflight_symbols"]=scans
                state["source_sha256"]=SOURCE_SHA
                publish(RESULTS/"observer.json",json.dumps(state,ensure_ascii=False,indent=2))
                if started-last_report>=60000:
                    try:
                        render(c)
                    except (ValueError,OSError,RuntimeError,sqlite3.Error) as exc:
                        c.rollback()
                        print("Incidencia en informes",utc(started),str(exc),flush=True)
                    last_report=started
                if state.get("draining") and state["unresolved_intents"]==0 and state["evolution_positions"]==0:break
                # Sample the sealed requests within their original windows in this same worker.
                deadline=time.monotonic()+max(.2,5-(now_ms()-started)/1000)
                while True:
                    left=deadline-time.monotonic()
                    if left<=0:break
                    if not state.get("four_demo_armed") or state.get("draining"):
                        time.sleep(left)
                        break
                    try:
                        if now_ms()%60000<=11000:
                            four_demo.poll(live,c,mt,boot)
                    except Exception as exc:
                        live.rollback()
                        c.rollback()
                        print("four_blocked",utc(now_ms()),str(exc)[:160],flush=True)
                    time.sleep(min(.20,left))


if __name__=="__main__":
    main()



