"""Forward-only virtual books. This module has no order transport."""
from contextlib import closing
from datetime import UTC,datetime
import json
import math
import sqlite3
import time

from evolution import capital
from evolution.demo_live import LIVE_DB,authority,CRYPTO,FLAGS
from evolution22.status import readonly
from evolution25.sizing import lot_down

PATH=LIVE_DB.parent/"capital-books.sqlite3"
TARGETS=(1,1.5,2,2.5,3,4)
DAY=86400000

def initial(value):
    return dict(initial=value,balance=value,equity=value,peak=value,balance_peak=value,
                drawdown=0.,realized_dd=0.,max_reserved=0.,day=None,opening=value,daily_halt=False,
                dd_halt=False,streak=0,closed=0,net_r=0.,used=0.,open={})

def mark(book,at,name):
    positions=book["open"].values()
    eq=book["balance"]+sum(p["mark"] for p in positions)
    if book["day"] != at//DAY:
        book.update(day=at//DAY,opening=max(book["equity"],eq),daily_halt=False)
    book["equity"]=eq
    book["peak"]=max(eq,book["peak"])
    book["drawdown"]=max(book["drawdown"],book["peak"]-eq)
    book["balance_peak"]=max(book["balance_peak"],book["balance"])
    book["realized_dd"]=max(book["realized_dd"],book["balance_peak"]-book["balance"])
    book["used"]=sum(p["risk"]+max(0,p["mark"]) for p in positions)
    book["max_reserved"]=max(book["used"],book["max_reserved"])
    book["dd_halt"] |= eq<=book["peak"]*.94
    book["daily_halt"] |= eq<=book["opening"]*(.985 if name=="A" else .96)

def propose(book,name,arm,plan):
    symbol=plan["symbol"];eq=book["equity"];used=book["used"]
    if symbol in book["open"]:raise ValueError("symbol_occupied")
    if book["dd_halt"] or book["daily_halt"]:raise ValueError("loss_halt")
    group=capital.family(symbol)
    shared=sum(p["risk"]+max(0,p["mark"]) for s,p in book["open"].items() if capital.family(s)==group
               or name!="A" and s in plan.get("correlated_symbols",[]))
    rate=capital.RATES.get(name,.005)
    if name=="A":
        rate=.0005 if arm in CRYPTO else .001 if arm in FLAGS else .0025
        budget=min(eq*rate*(.75 if book["streak"]>=2 else 1),eq*.0075-used,
                   eq-book["peak"]*.94-used,eq-book["opening"]*.985-used)
        if group in ("indices","fx"):budget=min(budget,eq*.005-shared)
    else:
        # Uncalibrated candidates may recommend less capital on concentration only.
        if name=="F":rate=capital.advisory_rate(plan,shared,eq)
        budget=capital.available(eq,book["opening"],book["peak"],used,shared,book["streak"],rate)
    if budget<=0:raise ValueError("projected_capital_limit")
    spec=plan["contract"]
    free=min(plan["margin_free"],eq-sum(p["margin"] for p in book["open"].values()))
    if free < spec["volume_min"]*plan["margin_unit"]:raise ValueError("margin")
    lot=lot_down(min(budget,free/plan["margin_unit"]*plan["unit"]),plan["unit"],spec["volume_min"],spec["volume_max"],spec["volume_step"])
    return dict(volume=lot,risk=lot*plan["unit"],margin=lot*plan["margin_unit"],rate=rate,budget=budget)

def schema(db):
    db.executescript("""
    create table if not exists checkpoint(id integer primary key,cursor integer,data text);
    create table if not exists trades(book text,signal text,arm text,symbol text,seal integer,
       state text,reason text,data text,primary key(book,signal));
    create table if not exists profit_targets(signal text,arm text,target real,stamp integer,reason text,
       net_unit real,net_r real,primary key(signal,target));
    create table if not exists profit_exits(signal text,arm text,policy text,stamp integer,net_unit real,
       net_r real,primary key(signal,policy));
    """)

def admit(db,books,paths,r):
    plan=json.loads(r["plan"]);sig=r["signal"];symbol=plan["symbol"];arm=r["arm"];at=r["seal_ms"]
    hours=1 if arm in CRYPTO else 4 if arm in FLAGS else 168
    paths[sig]=dict(plan=plan,arm=arm,last_tick=at,expiry=at+hours*3600000,remaining=list(TARGETS),
                    exits={"protect":plan["stop"],"trail_1R":plan["stop"],"continue_4R":plan["stop"]})
    for name,b in books.items():
        mark(b,at,name)
        try:
            p=propose(b,name,arm,plan)
            pnl=-p["volume"]*(plan["spread"]*plan["scale"]+plan["cost"])
            p.update(signal=sig,mark=pnl,mfe=max(0,pnl),mae=min(0,pnl),target_net=plan["target_net"]*p["volume"],
                     last_tick=at,quality=plan.get("quality"),efficiency=plan.get("technical_efficiency"))
            b["open"][symbol]=p
            mark(b,at,name)
            state,reason="OPEN","admitted"
        except ValueError as exc:
            state,reason,p="REJECTED",str(exc),{}
        db.execute("insert into trades values(?,?,?,?,?,?,?,?)",(name,sig,arm,symbol,at,state,reason,json.dumps(p)))

def tick(db,books,paths,symbol,at,bid,ask):
    for sig,path in list(paths.items()):
        p=path["plan"]
        if p["symbol"]!=symbol:continue
        if at-path.get("last_tick",at)>180000:path["gapped"]=True
        path["last_tick"]=at
        side=p["side"];px=bid if side==1 else ask
        net=(px-p["entry"])*side*p["scale"]-p["cost"]
        stop=side*(px-p["stop"])<=0
        expiry=at>=path["expiry"]
        close="SL" if stop else "TP" if side*(px-p["target"])>=0 else "TIME" if expiry else None
        for target in list(path["remaining"]):
            if stop or net>=target*p["unit"] or expiry:
                reason="SL" if stop else "TP" if net>=target*p["unit"] else "TIME"
                if path.get("gapped"):reason="incomplete_ticks/"+reason
                db.execute("insert into profit_targets values(?,?,?,?,?,?,?)",
                           (sig,path["arm"],target,at,reason,net,net/p["unit"]))
                path["remaining"].remove(target)
        distance=abs(p["entry"]-p["stop"])
        for policy,guard in list(path.get("exits",{}).items()):
            hit=side*(px-guard)<=0
            take=(net>=4*p["unit"] if policy=="continue_4R" else side*(px-p["target"])>=0)
            if hit or take or expiry:
                db.execute("insert into profit_exits values(?,?,?,?,?,?)",(sig,path["arm"],policy,at,net,net/p["unit"]))
                del path["exits"][policy]
            elif side*(px-p["entry"])>=distance and policy!="continue_4R":
                proposed=p["entry"] if policy=="protect" else px-side*distance
                path["exits"][policy]=side*max(side*guard,side*proposed)
        for name,b in books.items():
            pos=b["open"].get(symbol)
            if not pos or pos["signal"]!=sig:continue
            pnl=net*pos["volume"]
            pos.update(mark=pnl,mfe=max(pos["mfe"],pnl),mae=min(pos["mae"],pnl),last_tick=at,
                       tick_gap=bool(path.get("gapped")))
            if close:
                pos.update(net=pnl,exit_ms=at,cost=p["cost"]*pos["volume"],result_r=pnl/pos["risk"])
                db.execute("update trades set state='CLOSED',reason=?,data=? where book=? and signal=?",
                           (close,json.dumps(pos),name,sig))
                b["balance"]+=pnl;b["net_r"]+=pos["result_r"];b["closed"]+=1
                b["streak"]=b["streak"]+1 if pnl<0 else 0
                del b["open"][symbol]
            mark(b,at,name)
        if not path["remaining"] and not path.get("exits") and all(b["open"].get(symbol,{}).get("signal")!=sig for b in books.values()):
            del paths[sig]

def run():
    import MetaTrader5 as mt
    with closing(readonly(LIVE_DB)) as ledger:
        setting=capital.config(ledger)
        if not setting:return
        if not mt.initialize(timeout=3000):raise RuntimeError("MT5 unavailable for capital marks")
        try:
            authority(ledger,mt,execution=False)
            with closing(sqlite3.connect(PATH,timeout=15)) as db:
                schema(db)
                with db:
                    db.execute("begin immediate")
                    row=db.execute("select cursor,data from checkpoint where id=1").fetchone()
                    if row: cursor=row[0];books,paths=json.loads(row[1])
                    else:
                        cursor=setting["since_ms"]-1
                        books={n:initial(setting["equity"]) for n in "ABCDEF"};paths={}
                    now=time.time_ns()//1000000-5000
                    rows=ledger.execute("select * from capital_candidates where seal_ms>? and seal_ms<=? order by seal_ms,signal",(cursor,now)).fetchall()
                    if paths or rows:now=min(now,max(cursor,rows[0]["seal_ms"]-1 if not paths and rows else cursor)+900000)
                    events=[(r["seal_ms"],1,r["signal"],r) for r in rows if r["seal_ms"]<=now]
                    starts={v["plan"]["symbol"]:cursor+1 for v in paths.values()}
                    for t,_,_,r in events:
                        s=json.loads(r["plan"])["symbol"]; starts[s]=min(t,starts.get(s,t))
                    for s,start in starts.items():
                        dt=lambda ms:datetime.fromtimestamp(ms/1000,UTC)
                        q=mt.copy_ticks_range(s,dt(start-1),dt(now+1),mt.COPY_TICKS_ALL)
                        if q is None:raise RuntimeError(f"{s} tick history unavailable")
                        for x in q:
                            at=int(x["time_msc"])
                            if start<=at<=now and 0<x["bid"]<=x["ask"] and math.isfinite(x["ask"]):
                                events.append((at,0,s,(float(x["bid"]),float(x["ask"]))))
                    for at,kind,key,data in sorted(events,key=lambda e:e[:3]):
                        if kind:admit(db,books,paths,data)
                        else:tick(db,books,paths,key,at,*data)
                    db.execute("insert or replace into checkpoint values(1,?,?)",(now,json.dumps([books,paths],allow_nan=False)))
        finally:mt.shutdown()

if __name__=="__main__":run()
