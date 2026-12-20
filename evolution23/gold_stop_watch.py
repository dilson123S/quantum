"""Read broker protection on the authorized demo, independently of the gold bots."""
from contextlib import closing
from datetime import UTC, datetime
from functools import lru_cache
import json
import ctypes
import re
import hashlib
import sys
from collections import Counter
import math
import msvcrt
import os
from pathlib import Path
import sqlite3
import time

import MetaTrader5 as mt
import psutil
from evolution.reporting import publish
from .watchdog import notify, transitions

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evolution23/results"
GUARD = ROOT / "data/stop-protection.sqlite3"
LOGIN = -101
MAGICS = range(26082511,26082518)


@lru_cache(maxsize=256)
def opening_stop(identifier, symbol, magic):
    deals = mt.history_deals_get(position=identifier)
    orders = mt.history_orders_get(position=identifier)
    if deals is None or orders is None:
        raise ValueError("historial de apertura indisponible")
    entries = sorted((d for d in deals if d.entry==mt.DEAL_ENTRY_IN),key=lambda d:d.time_msc)
    if not entries:
        raise ValueError("deal de apertura ausente")
    initial = next((o for o in orders if o.ticket==entries[0].order and o.position_id==identifier
                    and o.symbol==symbol and o.magic==magic and o.sl>0),None)
    if initial is None:
        raise ValueError("SL propio de apertura sin documentar")
    return initial.sl


def audit(positions, saved, opening):
    issues={}; rows=[]
    for p in positions:
        if p.symbol!="XAUUSD" or p.magic not in MAGICS:
            continue
        side = 1 if p.type==mt.POSITION_TYPE_BUY else -1
        key = repr((LOGIN,p.identifier,p.magic,p.symbol,side))
        levels = []
        if key in saved:
            levels.append(saved[key])
        try:
            levels.append(opening(p.identifier,p.symbol,p.magic))
        except ValueError as exc:
            issues[f"baseline:{p.ticket}"]=f"XAUUSD ticket {p.ticket}: {exc}"
        best = max(levels,key=lambda level:side*level) if levels else None
        if not math.isfinite(p.sl) or p.sl<=0 or (best is not None and side*(p.sl-best)<-1e-8):
            issues[f"stop:{p.ticket}"]=f"XAUUSD ticket {p.ticket} magic {p.magic}: SL observado {p.sl}, referencia propia {best}"
        rows.append(dict(ticket=p.ticket,magic=p.magic,sl=p.sl,referencia=best))
    return issues,rows


def scan():
    account=mt.account_info()
    terminal=mt.terminal_info()
    if not account or not terminal or not terminal.connected:
        if not any((p.info["name"] or "").lower()=="terminal64.exe" for p in psutil.process_iter(["name"])):
            raise ValueError("terminal MT5 cerrado")
        if not mt.initialize(timeout=3000):
            raise ValueError(f"conexión MT5 {mt.last_error()}")
        account=mt.account_info()
    if not account or (account.login,account.server,account.trade_mode)!=(LOGIN,"Deriv-Demo",mt.ACCOUNT_TRADE_MODE_DEMO):
        raise ValueError("identidad de cuenta sin verificar")
    positions=mt.positions_get(symbol="XAUUSD")
    if positions is None:
        raise ValueError(f"inventario MT5 {mt.last_error()}")
    saved={}
    if positions and GUARD.exists():
        with closing(sqlite3.connect(GUARD.as_uri()+"?mode=ro",uri=True,timeout=1)) as guard:
            saved=dict(guard.execute("select k,price from stops"))
    return audit(positions,saved,opening_stop)


def journal_experts(lines):
    active={}
    for line in lines:
        if "\tTerminal\tMetaTrader 5" in line and " started " in line:
            active.clear()
        event=re.search(r"\tExperts\texpert (.+) \((.+),([A-Z]+\d+)\) (loaded successfully|removed)",line)
        if event:
            name,symbol,period,action=event.groups()
            active[symbol,period]=name if action=="loaded successfully" else None
    return active


def charts(pid, root):
    from ctypes import wintypes as w
    user=ctypes.windll.user32
    callback=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    windows={}
    def child(hwnd,_):
        title=ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(w.HWND(hwnd),title,256)
        match=re.fullmatch(r"(.+),((?:M[N]?|H|D|W)\d+)",title.value)
        if match:
            windows[str(hwnd)]=dict(symbol=match[1],period=match[2],expertmode=None,expert_name=None)
        return True
    def parent(hwnd,_):
        owner=w.DWORD()
        user.GetWindowThreadProcessId(w.HWND(hwnd),ctypes.byref(owner))
        if owner.value==pid:
            user.EnumChildWindows(w.HWND(hwnd),callback(child),0)
        return True
    user.EnumWindows(callback(parent),0)
    settings=(root/"config/common.ini").read_text(encoding="utf-16le")
    profile=re.search(r"(?m)^ProfileLast=(.+)$",settings)
    if profile:
        folder=root/"MQL5/Profiles/Charts"/profile[1].strip()
        for path in folder.glob("*.chr"):
            data=path.read_text(encoding="utf-16le",errors="replace")
            symbol=re.search(r"(?m)^symbol=(.+)$",data)
            if not symbol:
                continue
            matches=[v for v in windows.values() if v["symbol"]==symbol[1].strip()]
            if len(matches)!=1:
                continue
            mode=re.search(r"(?m)^expertmode=(\d+)",data)
            expert=re.search(r"(?is)<expert>(.*?)</expert>",data)
            name=re.search(r"(?im)^(?:name|path)=(.+)$",expert[1]) if expert else None
            matches[0].update(expertmode=int(mode[1]) if mode else None,
                              expert_name=name[1].strip() if name else ("present" if expert else None))
    today=root/"logs"/datetime.now().strftime("%Y%m%d.log")
    if today.exists():
        events=journal_experts(today.read_text(encoding="utf-16le",errors="replace").splitlines())
        for item in windows.values():
            key=item["symbol"],item["period"]
            if key in events:
                item.update(expert_name=events[key],expert_source="journal")
    return windows


def surface():
    terminal=mt.terminal_info()
    account=mt.account_info()
    if not terminal or not terminal.connected or not account or (account.login,account.server,account.trade_mode)!=(LOGIN,"Deriv-Demo",mt.ACCOUNT_TRADE_MODE_DEMO):
        raise ValueError("superficie sin cuenta verificada")
    pids=[p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower()=="terminal64.exe"]
    if len(pids)!=1:
        raise ValueError("terminal ambiguo")
    positions,orders=mt.positions_get(),mt.orders_get()
    if positions is None or orders is None:
        raise ValueError("inventario incompleto")
    known={*MAGICS,26120371}
    return dict(charts=charts(pids[0],Path(terminal.data_path)),chart_source="HWND + perfil guardado + journal",
                permissions=[terminal.trade_allowed,terminal.tradeapi_disabled,account.trade_allowed,account.trade_expert],
                positions=dict(Counter(str(p.magic) for p in positions)),
                orders=dict(Counter(str(o.magic) for o in orders)),
                pending=dict(Counter(o.symbol for o in orders)),
                unknown=sorted({p.magic for p in (*positions,*orders)}-known))


def record_surface(db, data, ms):
    body=json.dumps(data,sort_keys=True,ensure_ascii=False)
    digest=hashlib.sha256(body.encode()).hexdigest()
    with db:
        db.execute("create table if not exists surface_history(ms integer primary key,hash text,body text,changes text)")
        prior=db.execute("select ms,hash,body from surface_history order by ms desc limit 1").fetchone()
        changes=[]
        if prior:
            old=json.loads(prior[2])
            changes=[key for key in ("charts","permissions","unknown") if data[key]!=old[key]]
        elif data["unknown"]:
            changes=["unknown"]
        if not prior or prior[1]!=digest or ms-prior[0]>=300000:
            db.execute("insert into surface_history values(?,?,?,?)",(ms,digest,body,json.dumps(changes)))
    if changes:
        notify([(ms,"surface","OPEN","Cambio MT5 "+", ".join(changes)+" "+str(data["unknown"]))])
    return dict(data,sha256=digest,sample_ms=ms)


def sample_surface(db,ms):
    try:
        status=record_surface(db,surface(),ms)
    except (ValueError,OSError,sqlite3.Error,RuntimeError) as exc:
        status=dict(sample_ms=ms,error=str(exc))
    publish(OUT/"gold_surface.json",json.dumps(status))
    return status


def bridge():
    # Existing reader owns its file until the next natural restart.
    with (OUT/"surface.lock").open("a+b") as lock, closing(sqlite3.connect(OUT/"gold_stop_alerts.sqlite3")) as db:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:return
        while True:
            start=time.monotonic()
            state=json.loads((OUT/"gold_stop_watch.json").read_text(encoding="utf8"))
            if state.get("surface_native"):
                return
            if (state.get("deriv_demo_verified") and psutil.pid_exists(state["pid"])
                    and any((p.info["name"] or "").lower()=="terminal64.exe" for p in psutil.process_iter(["name"]))
                    and (mt.terminal_info() or mt.initialize(timeout=2000))):
                sample_surface(db,time.time_ns()//1000000)
            time.sleep(max(.1,3-(time.monotonic()-start)))


def run():
    OUT.mkdir(exist_ok=True)
    with (OUT/"gold_stop_watch.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:return
        with closing(sqlite3.connect(OUT/"gold_stop_alerts.sqlite3")) as db:
            db.executescript("create table if not exists active(key text primary key,detail text,first_ms integer);"
                             "create table if not exists events(at_ms integer,key text,state text,detail text);")
            while True:
                start=time.monotonic()
                try:
                    issues,rows=scan()
                    connected=True
                except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:
                    issues=dict(db.execute("select key,detail from active"))
                    issues["connection"]=str(exc)
                    rows=None
                    connected=False
                ms=time.time_ns()//1_000_000
                stamp=datetime.fromtimestamp(ms/1000,UTC).isoformat()
                messages=transitions(db,issues,ms)
                publish(OUT/"gold_stop_watch.json",json.dumps(dict(pid=os.getpid(),utc=stamp,
                    read_only=True,deriv_demo_verified=connected,positions=rows,alerts=issues,
                    surface_native=True,surface=sample_surface(db,ms)),ensure_ascii=False))
                if messages:
                    notify([(t,key,state,f"{stamp} {detail}") for t,key,state,detail in messages])
                time.sleep(max(0,3-(time.monotonic()-start)))


if __name__=="__main__":
    try:bridge() if "--surface" in sys.argv else run()
    finally:mt.shutdown()
