"""Independent advisory worker. Sources are read-only. All writes belong to 2.4."""
import argparse
import json
import math
import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from evolution20.rules import session
from evolution22.status import readonly
from specialist_lab import observer as obs
from .memory import (B1, CORE, NASDAQ, OUT, ROOT, arm_name, category, diagnostics,
                     fresh_candidates, identity, obj, recovery_links, summarize_index)

DB = OUT/"prospective.sqlite3"
WINDOW = 180000


def initialize(path):
    db = obs.connect(path)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS source_refs(id TEXT,source TEXT,source_id TEXT,reason TEXT,
            PRIMARY KEY(id,source,source_id));
        CREATE TABLE IF NOT EXISTS exit_predictions(id TEXT,level REAL,sealed_ms INTEGER,quote_ms INTEGER,
            context TEXT,prediction TEXT,PRIMARY KEY(id,level));
        CREATE TABLE IF NOT EXISTS fits(version TEXT PRIMARY KEY,trained_ms INTEGER,n INTEGER,artifact TEXT);
        CREATE TABLE IF NOT EXISTS demo_marks(signal TEXT,quote_ms INTEGER,seen_ms INTEGER,price REAL,price_r REAL,
            gross_mark REAL,swap REAL,PRIMARY KEY(signal,quote_ms));
        CREATE TABLE IF NOT EXISTS demo_advice(signal TEXT,level REAL,sealed_ms INTEGER,quote_ms INTEGER,
            context TEXT,prediction TEXT,PRIMARY KEY(signal,level));
        CREATE TABLE IF NOT EXISTS lifecycle(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS alternative_labels(id TEXT PRIMARY KEY,review_ms INTEGER,result TEXT);
    """)
    return db


def vote(context, kind):
    from . import models
    fn = models.predict_entry if kind=="entry" else models.predict_exit
    result = fn(context)
    if not isinstance(result,dict):
        raise ValueError("respuesta de modelo incompatible")
    return result


def enrich(f,stamp):
    from strategy_lab.signals import _context
    frame_path=ROOT/"specialist_lab/prospective"/(f["symbol"]+"_bars.pkl")
    if not frame_path.is_file():
        return
    cutoff=pd.Timestamp(stamp,unit="ms",tz="UTC")
    bars=pd.read_pickle(frame_path).loc[:cutoff]
    if len(bars)<32 or cutoff-bars.index[-1]>pd.Timedelta(minutes=15):
        return
    close=bars.close
    for hours in (1,4):
        key=f"h{hours}_direction"
        value=_context(close,15,hours).iloc[-1]
        if f.get(key) is None and np.isfinite(value):
            f[key]=float(value)
    peer_path=frame_path.with_name("US SP 500_bars.pkl")
    if peer_path.is_file():
        peer=pd.read_pickle(peer_path).loc[:cutoff].close.reindex(close.index)
        rel=close.pct_change(4,fill_method=None)-peer.pct_change(4,fill_method=None)
        corr=close.pct_change(fill_method=None).rolling(32).corr(peer.pct_change(fill_method=None))
        for key,val in (("rel_return",rel.iloc[-1]),("peer_correlation",corr.iloc[-1])):
            if np.isfinite(val):
                f[key]=float(val)
    f["bar_close_ms"]=int(bars.index[-1].timestamp()*1000)


def capture(db, predictor=vote, *, scope=CORE, sources=None):
    for f, cost, row, source in (sources or fresh_candidates)(obs.now()-WINDOW):
        stamp = row["signal_ms"]
        side = f.get("side")
        if side not in (-1,1) or not stamp:
            continue
        arm = arm_name(f,row["strategy"],row["symbol"],row["minutes"])
        if scope is not None and arm not in scope:
            continue
        key = identity(arm,row["symbol"],stamp,side)
        reason = row["technical"] if source=="demo_decision" else row["decision"]
        with db:
            db.execute("INSERT OR IGNORE INTO source_refs VALUES(?,?,?,?)",(key,source,row["id"],reason))
        if db.execute("SELECT 1 FROM opportunities WHERE id=?",(key,)).fetchone():
            continue
        now = obs.now()
        if not stamp <= row["sealed_ms"] <= now < stamp+WINDOW:
            continue
        if any((cost.get(k) or 0)>now for k in ("quote_ms","acquired_ms","source_ms")):
            continue
        f=dict(f,arm=arm,symbol=row["symbol"],signal_ms=stamp,minutes=row["minutes"],
               quality=f.get("quality",f.get("er")),spread_stop=cost.get("spread_stop"),
               session=str(session(pd.to_datetime([stamp],unit="ms",utc=True))[0]))
        f["source"] = source
        enrich(f,stamp)
        label=category(reason,side)
        f["recovery_category"]=label
        prediction=predictor(dict(f,decision_ms=now),"entry")
        prediction["authority"]="consultative"
        prediction["source_decision"]=str(row["decision"])
        prediction["effective_action"]="OBSERVE"
        from .feedback import advise
        prediction["prospective_challenger"]=advise(db,arm,f)
        sealed=obs.now()
        if not stamp<=now<=sealed<stamp+WINDOW:
            continue
        geometry=(bool(f.get("close") and f.get("atr",0)>0) if arm==B1 else
                  all((f.get(k) or 0)>0 for k in ("stop_distance","hold_bars","target_r")))
        with db:
            db.execute("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (key,"hypothetical",row["symbol"],arm,row["minutes"],stamp,sealed,obs.encode(f),
                        obs.encode(prediction),obs.encode(cost),str(row["technical"]),str(row["decision"])))
            db.execute("INSERT INTO paths(id,state) VALUES(?,?)",(key,"PENDING" if geometry else "UNPRICED"))


def b1_fill(mt,db,r):
    """Use the frozen B1 close-based stop and its seven-day horizon on a fresh tick."""
    from strategy_lab.market import archive, engine
    f=obj(r["features"])
    t=obs.now()
    if t>=r["signal_ms"]+WINDOW:
        with db: db.execute("UPDATE paths SET state='EXPIRED' WHERE id=?",(r["id"],))
        return
    s=archive.SPECS[r["symbol"]]
    q=mt.symbol_info_tick(r["symbol"])
    gold=mt.symbol_info_tick("XAUUSD")
    if not q or not gold or not (r["sealed_ms"]<q.time_msc<=t and 0<=t-gold.time_msc<WINDOW):
        return
    if not (0<q.bid<=q.ask and 0<gold.bid<=gold.ask):
        return
    side=f["side"]
    tick=s["trade_tick_size"]
    px=round(((q.ask if side==1 else q.bid)+side*s["point"])/tick)*tick
    sl=round((f["close"]-side*1.5*f["atr"])/tick)*tick
    distance=(px-sl)*side
    minimum=max(tick,s["point"]*s["trade_stops_level"])
    if min(distance,side*(f["close"]+side*3*f["atr"]-px))<minimum:
        with db:db.execute("UPDATE paths SET state='INVALID_GEOMETRY' WHERE id=?",(r["id"],))
        return
    tp=round((px+side*2*distance)/tick)*tick
    mid=(q.ask+q.bid)/2
    fee=7*mid*engine.scale(s,mid)/(100*((gold.bid+gold.ask)/2))
    d=dict(fill_ms=t,entry_price=px,volume=1.,side=side,mid=mid,fee=fee,spread=q.ask-q.bid,source_ms=q.time_msc)
    deadline=t+engine.HORIZON
    adverse=sl-side*2*s["point"]
    d["risk"]=abs(adverse-px)*engine.scale(s,adverse)+fee+max(0.,-engine.funding(d,s,deadline,adverse))
    mark=q.bid if side==1 else q.ask
    pnl=side*(mark-px)*engine.scale(s,mark)-fee
    with db:
        db.execute("""UPDATE paths SET state='OPEN',entry_ms=?,entry_price=?,stop=?,target=?,deadline_ms=?,
            last_ms=?,mfe=?,mae=?,entry_meta=? WHERE id=? AND state='PENDING'""",
                   (t,px,sl,tp,deadline,t,max(0,pnl),min(0,pnl),obs.encode(d),r["id"]))


def exit_observation(mt,db,r,predictor=vote):
    """Only issue advice on a timely sample of an open path with verified survival to the sample."""
    if r["strategy"]!=NASDAQ:
        return
    from strategy_lab.market import archive,engine
    stamp=obs.now(); q=mt.symbol_info_tick(r["symbol"])
    if not q or not r["entry_ms"]<q.time_msc<=stamp<r["deadline_ms"] or stamp-q.time_msc>5000:
        return
    d=obj(r["entry_meta"]); f=obj(r["features"]); s=archive.SPECS[r["symbol"]]
    side=f["side"]
    ts,b,a=obs.ticks(mt,r["symbol"],r["last_ms"]+1,q.time_msc) if q.time_msc>r["last_ms"] else ([],[],[])
    if not len(ts) or ts[-1]!=q.time_msc:
        return
    marks=b if side==1 else a
    if np.any((marks-r["stop"])*side<=0) or np.any((marks-r["target"])*side>=0):
        return
    mark=marks[-1]; risk=d["risk"]; distance=abs(r["entry_price"]-r["stop"])
    progress=(mark-r["entry_price"])*side/distance
    usd_per_price_r=distance*engine.scale(s,mark)
    old_peak=(r["mfe"]+d["fee"])/usd_per_price_r
    old_floor=(r["mae"]+d["fee"])/usd_per_price_r
    movement=(marks-r["entry_price"])*side/distance
    peak=max(old_peak,float(movement.max()));floor=min(old_floor,float(movement.min()),0.)
    levels=[v for v in (.25,.5,.75,1.) if old_peak<v<=progress and not db.execute(
        "SELECT 1 FROM exit_predictions WHERE id=? AND level=?",(r["id"],v)).fetchone()]
    if not levels:
        return
    # Multiple thresholds crossed between observations represent one contemporaneous decision.
    level=max(levels)
    px=mark-side*s["point"]
    available=((px-r["entry_price"])*side*engine.scale(s,px)-d["fee"]+engine.funding(d,s,q.time_msc,px))/risk
    ctx=dict(f,threshold_r=level,progress_r=progress,peak_r=peak,trough_r=floor,
             elapsed_minutes=(q.time_msc-r["entry_ms"])/60000,available_net_r=float(available),
             decision_ms=stamp,entry_ms=r["entry_ms"],entry_price=r["entry_price"],stop=r["stop"],
             target=r["target"],volume=None,volume_min=s["volume_min"],volume_step=s["volume_step"],
             spread_stop=(q.ask-q.bid)/distance,
             can_protect=side*(mark-(r["entry_price"]+side*.1*distance))>=max(s["trade_tick_size"],s["point"]*s["trade_stops_level"]),
             exit_slippage_r=s["point"]*engine.scale(s,mark)/risk,
             remaining_risk_r=abs(mark-r["stop"])*engine.scale(s,mark)/risk)
    prediction=predictor(ctx,"exit")
    from .feedback import exit_advice
    prediction["prospective_challenger"]=exit_advice(db,ctx)
    sealed=obs.now()
    if sealed-q.time_msc>5000 or sealed>=r["deadline_ms"]:
        return
    with db:
        for v in levels:
            msg=prediction if v==level else dict(action="SKIPPED",reason="cruzado_entre_muestras")
            db.execute("INSERT OR IGNORE INTO exit_predictions VALUES(?,?,?,?,?,?)",
                       (r["id"],v,sealed,q.time_msc,obs.encode(ctx),obs.encode(msg)))


def advance(db):
    rows=db.execute("SELECT * FROM opportunities JOIN paths USING(id) WHERE state IN ('PENDING','OPEN') ORDER BY sealed_ms").fetchall()
    mature=db.execute("""SELECT o.*,p.* FROM opportunities o JOIN paths p USING(id)
        LEFT JOIN alternative_labels a USING(id) WHERE p.state='MATURE' AND a.id IS NULL ORDER BY p.exit_ms LIMIT 4""").fetchall()
    if not rows and not mature:
        return
    import MetaTrader5 as mt
    from evolution.demo_live import authority
    import psutil
    if not any(p.info["name"]=="terminal64.exe" for p in psutil.process_iter(["name"])):
        raise RuntimeError("terminal demo ausente")
    if not mt.initialize(timeout=3000):
        raise RuntimeError("conexión de lectura MT5 indisponible")
    try:
        with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as live:
            authority(live,mt,execution=False)
        for r in rows:
            if r["state"]=="PENDING":
                (b1_fill if r["strategy"]==B1 else obs.fill)(mt,db,r)
            else:
                exit_observation(mt,db,r)
                obs.mature(mt,db,r)
        from .settlement import review_path
        for r in mature:
            value=review_path(mt,db,r)
            with db:
                db.execute("INSERT OR IGNORE INTO alternative_labels VALUES(?,?,?)",(r["id"],obs.now(),obs.encode(value)))
    finally:
        mt.shutdown()


def snapshot(db,errors):
    from .feedback import review
    index,duplicates=summarize_index()
    milestones={}
    for r in db.execute("SELECT * FROM exit_predictions ORDER BY sealed_ms"):
        milestones.setdefault(r["id"],[]).append(dict(level=r["level"],sealed_ms=r["sealed_ms"],
            quote_ms=r["quote_ms"],context=obj(r["context"]),prediction=obj(r["prediction"])))
    recent=[]
    for row in db.execute("SELECT * FROM opportunities JOIN paths USING(id) ORDER BY sealed_ms DESC LIMIT 80"):
        f,cost,out=(obj(row[k]) for k in ("features","cost","outcome"))
        alternative=db.execute("SELECT result FROM alternative_labels WHERE id=?",(row["id"],)).fetchone()
        labels=obj(alternative[0]) if alternative else {}
        if labels:
            out=dict(out,trajectory=labels.get("trajectory",[]),
                     alternativas_maduras={k:v for k,v in labels.items() if k!="trajectory"})
        recent.append(dict(id=row["id"],origin="prospective_hypothetical",arm=row["strategy"],
            symbol=row["symbol"],decision_ms=row["sealed_ms"],context=f,prediction=obj(row["prediction"]),
            executed_action="observación unitaria hipotética",source_action=row["decision"],cost=cost,
            state=row["state"],diagnosis=diagnostics(f,cost,out) if out else {},outcome=out,
            alternatives=milestones.get(row["id"],[]),trajectory={k:row[k] for k in
              ("entry_ms","entry_price","stop","target","exit_ms","deadline_ms","mfe","mae")}))
    counts=dict(db.execute("SELECT state,COUNT(*) FROM paths GROUP BY state"))
    origins={}
    recovery={}
    # Multiple source journals may describe the same bar. Retain provenance and prefer
    # a matured path when describing an observed hypothetical alternative.
    groups={}
    for r in index:
        family="historical" if r["origin"]=="historical_replay" else "prospective"
        group=groups.setdefault((family,r["id"]),[])
        group.append(r)
    for records in groups.values():
        for origin in {r["origin"] for r in records}:
            origins[origin]=origins.get(origin,0)+1
        for reason in {r["reason"] for r in records}:
            if reason not in {"lote_mínimo","régimen","contexto","costos","exposición","señal_opuesta","ventana_vencida","espera_confirmación"}:
                continue
            selected=[r for r in records if r["reason"]==reason]
            groupkey=family_of(selected[0])+" / "+reason
            v=recovery.setdefault(groupkey,dict(unique=0,mature_hypothetical=0,positive=0,negative=0))
            v["unique"]+=1
            # Only an original reconciled, fully specified observed hypothetical trajectory counts.
            candidate=next((r for r in selected if r["origin"]=="prospective_hypothetical"
                and r["source"] in ("evolution20","specialists13") and r["state"]=="MATURE"
                and r["end_ms"] and "net" in r["outcome"]),None)
            if candidate:
                v["mature_hypothetical"]+=1
                v["positive"]+=int(candidate["outcome"]["net"]>0)
                v["negative"]+=int(candidate["outcome"]["net"]<0)
    training=review(db,obs.now())
    confirmed=[r for r in index if r["origin"]=="mt5_demo_fill"]
    counts.update(sealed=db.execute("SELECT count(*) FROM opportunities").fetchone()[0],
                  exit_reviews=sum(map(len,milestones.values())),confirmed_demo=len({r["id"] for r in confirmed}))
    return dict(updated_utc=datetime.now(UTC).isoformat(),pid=os.getpid(),status="observando" if not errors else "degradado",
                authority="consultiva",counts=counts,recent=recent,training=training,recovery=recovery,
                subsequent_opportunities=recovery_links(index),duplicate_audit=duplicates,index_origins=origins,
                confirmed_demo=[{k:r[k] for k in ("id","arm","symbol","state","signal_ms","end_ms","diagnosis")} for r in confirmed[-10:]],
                demo_exit_advice=[dict(signal=r["signal"],level=r["level"],quote_ms=r["quote_ms"],
                     sealed_ms=r["sealed_ms"],prediction=obj(r["prediction"])) for r in db.execute(
                        "SELECT * FROM demo_advice ORDER BY sealed_ms DESC LIMIT 30")],errors=errors)


def family_of(record):
    return "historical" if record["origin"]=="historical_replay" else "prospective"


def worker(once):
    import msvcrt
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/"advisory.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return
        with closing(initialize(DB)) as db:
            last=0.; errors={}
            while not (OUT/"stop.request").exists():
                from .demo_positions import sample
                for name,fn in (("capture",capture),("paths",advance),("demo",lambda c:sample(c,vote))):
                    try:
                        fn(db)
                        errors.pop(name,None)
                    except Exception as exc:
                        errors[name]=f"{type(exc).__name__}: {exc}"
                if once or time.monotonic()-last>=15.:
                    try:
                        value=snapshot(db,errors)
                        obs.publish(OUT/"live.json",value)
                        last=time.monotonic()
                        errors.pop("snapshot",None)
                    except Exception as exc:
                        errors["snapshot"]=f"{type(exc).__name__}: {exc}"
                        obs.publish(OUT/"live_error.json",dict(utc=datetime.now(UTC).isoformat(),errors=errors))
                        if once:raise
                if once:return
                time.sleep(2)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("once","run","stop"))
    action=parser.parse_args().action
    if action=="stop":
        OUT.mkdir(parents=True,exist_ok=True)
        (OUT/"stop.request").touch()
    else:
        worker(action=="once")
