"""Read-only Deriv-Demo quote observer. Effective decisions and hypothetical fills are separate commits."""
from contextlib import closing
from datetime import UTC,datetime
import json
import math
import os
from pathlib import Path
import sqlite3
import sys
import time

import numpy as np
import pandas as pd
from strategy_lab.market import archive,engine
from strategy_lab.signals import generate
from .catalog import specialist
from .quotes13 import acquire

DIR=Path(__file__).resolve().parent/"prospective"
DB=DIR/"memory.sqlite3"
WIDTH=900000


def now():return time.time_ns()//1000000
def dt(ms):return datetime.fromtimestamp(ms/1000,UTC)
def encode(obj):
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,default=lambda x:x.item() if isinstance(x,np.generic) else str(x))


def publish(path,item):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(encode(item),encoding="utf8")
    for delay in (0,.02,.05,.10,.25):
        if delay:time.sleep(delay)
        try:
            os.replace(tmp,path)
            return
        except PermissionError:
            continue
    if sys.stderr:
        print(f"Heartbeat pendiente por bloqueo de lectura: {path.name}",file=sys.stderr,flush=True)


def connect(path=DB):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=10)
    db.row_factory=sqlite3.Row
    db.executescript("""
    PRAGMA journal_mode=WAL;
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS opportunities(id TEXT PRIMARY KEY,origin TEXT NOT NULL CHECK(origin='hypothetical'),
      symbol TEXT,strategy TEXT,minutes INTEGER,signal_ms INTEGER,sealed_ms INTEGER,features TEXT,prediction TEXT,
      cost TEXT,technical TEXT,decision TEXT);
    CREATE TABLE IF NOT EXISTS paths(id TEXT PRIMARY KEY REFERENCES opportunities(id),state TEXT,
      entry_ms INTEGER,entry_price REAL,stop REAL,target REAL,deadline_ms INTEGER,last_ms INTEGER,
      mfe REAL,mae REAL,exit_ms INTEGER,outcome TEXT,entry_meta TEXT);
    CREATE TABLE IF NOT EXISTS scans(symbol TEXT,minutes INTEGER,signal_ms INTEGER,scanned_ms INTEGER,
      state TEXT,PRIMARY KEY(symbol,minutes,signal_ms));
    CREATE TABLE IF NOT EXISTS reviews(day TEXT PRIMARY KEY,result TEXT);
    CREATE TRIGGER IF NOT EXISTS sealed_update BEFORE UPDATE ON opportunities BEGIN SELECT RAISE(ABORT,'immutable seal'); END;
    CREATE TRIGGER IF NOT EXISTS sealed_delete BEFORE DELETE ON opportunities BEGIN SELECT RAISE(ABORT,'immutable seal'); END;
    """)
    return db


def ticks(mt,symbol,start,end):
    raw=mt.copy_ticks_range(symbol,dt(start),dt(end),mt.COPY_TICKS_ALL)
    if raw is None:raise ValueError("tick history unavailable "+symbol)
    t=raw["time_msc"];b=raw["bid"];a=raw["ask"]
    if len(t)>1 and np.any(t[1:]<t[:-1]):raise ValueError("out of sequence "+symbol)
    ok=(t>=start)&(t<=end)&(a>=b)&(b>0)&np.isfinite(a)&np.isfinite(b)
    return t[ok],b[ok],a[ok]


def bars_segment(mt,symbol,start,end):
    t,b,a=ticks(mt,symbol,start,end-1)
    if not len(t):return pd.DataFrame()
    mid=(a+b)/2
    bucket=t//WIDTH
    i=np.r_[0,np.flatnonzero(bucket[1:]!=bucket[:-1])+1]
    j=np.r_[i[1:],len(t)]-1
    return pd.DataFrame(dict(open=mid[i],high=np.maximum.reduceat(mid,i),low=np.minimum.reduceat(mid,i),
      close=mid[j],spread=np.add.reduceat(a-b,i)/(j-i+1),n=j-i+1),
      index=pd.to_datetime((bucket[i]+1)*WIDTH,unit="ms",utc=True))


def closed_bars(mt,symbol,bound):
    name=DIR/(symbol+"_bars.pkl")
    prior=pd.read_pickle(name) if name.exists() else pd.DataFrame()
    start=bound-8*86400000
    if len(prior):start=max(start,int(prior.index[-1].timestamp()*1000))
    pieces=[prior] if len(prior) else []
    for left in range(start,bound,6*3600000):
        piece=bars_segment(mt,symbol,left,min(bound,left+6*3600000))
        if len(piece):pieces.append(piece)
    if not pieces:return prior
    bars=pd.concat(pieces).sort_index()
    bars=bars.loc[bars.index>=pd.Timestamp(bound-9*86400000,unit="ms",tz="UTC")]
    if not bars.index.is_unique:raise ValueError("overlapping bar cache")
    if start<bound:
        tmp=name.with_suffix(".tmp");bars.to_pickle(tmp);os.replace(tmp,name)
    return bars


def frames(bars,minutes):
    if minutes==15:return bars
    grp=bars.resample("30min",closed="right",label="right")
    out=grp.agg(dict(open="first",high="max",low="min",close="last",n="sum"))
    out["spread"]=(bars.spread*bars.n).resample("30min",closed="right",label="right").sum()/out.n
    return out[out.n>0]


def quote(mt,symbol,**kwargs):
    return acquire(mt,symbol,now,**kwargs)[:2]


def decision(mt,db,symbol,minutes,stamp,bars,row):
    from .costs import estimate
    from .models12 import predict
    f={k:(None if pd.isna(v) else v.item() if isinstance(v,np.generic) else v) for k,v in row.items()}
    key=f"1.2:{symbol}:{minutes}:{f['strategy']}:{stamp}"
    if db.execute("SELECT 1 FROM opportunities WHERE id=?",(key,)).fetchone():return
    decision_ms=now()
    from evolution.fundamentals import known,macro_known
    archive_db=DIR.parents[1]/"evolution/results/memory.sqlite3"
    try:
        with closing(sqlite3.connect(archive_db.resolve().as_uri()+"?mode=ro",uri=True,timeout=2)) as c:
            c.row_factory=sqlite3.Row
            macro=dict(calendar=known(c,decision_ms),macro=macro_known(c,decision_ms))
        macro_status="point-in-time read of existing Evolution editions"
    except sqlite3.Error as exc:
        macro=None;macro_status=str(exc)
    f.update(signal_ms=stamp,session_utc=dt(stamp).hour//4,macro_context=macro,
             macro_status=macro_status,named_specialist=specialist(f["strategy"],minutes,symbol))
    from .learning13 import peer_context
    if "close" in bars:f["peer_correlations"]=peer_context(symbol,bars,DIR,stamp)
    try:
        if not stamp<=decision_ms<stamp+180000:raise ValueError("missed_decision_window")
        q,acquired,quote_meta=acquire(mt,symbol,now,floor=stamp,deadline=stamp+180000,context=True)
        if symbol=="XAUUSD":g=q
        else:g,_=quote(mt,"XAUUSD",deadline=stamp+180000,context=True)
        if q.time_msc<stamp:raise ValueError("quote predates bar close")
        reference=bars[(bars.index.hour//4==dt(stamp).hour//4)&(bars.index<pd.Timestamp(stamp,unit="ms",tz="UTC"))].spread.tail(64)
        cost=estimate(symbol,f["side"],q.bid,q.ask,f["stop_distance"],f["target_r"],
            float(reference.median()) if len(reference)>=4 else None,decision_ms,f["hold_bars"]*minutes,(g.bid+g.ask)/2)
        cost=dict(cost,observed_bid=q.bid,observed_ask=q.ask,quote_ms=q.time_msc,acquired_ms=acquired,acquisition=quote_meta,gold=(g.bid+g.ask)/2)
    except (ValueError,TypeError,ArithmeticError) as exc:
        cost=dict(allow_cost=False,error=str(exc))
    f["expected_cost_r"]=cost.get("expected_cost_r")
    decision_ms=now()
    try:pred=predict(f,decision_ms=decision_ms)
    except (KeyError,TypeError,ValueError,OSError,RuntimeError) as exc:
        pred=dict(recommendation="WAIT",error=str(exc),decision_ms=decision_ms,authority="shadow_only")
    from .learning13 import advice
    pred["decision_engine"]=advice(pred,cost)
    if f["strategy"] in ("volatility_expansion","mean_reversion") and f.get("accepted"):
        from evolution26.confirmations import entry_thesis
        native=bars.loc[:pd.Timestamp(stamp,unit="ms",tz="UTC")]
        family="expansion" if f["strategy"]=="volatility_expansion" else "mean_reversion"
        if len(native)>=24:
            broken=float(native.high.iloc[-2] if f["side"]==1 else native.low.iloc[-2])
            pred["entry_thesis"]=entry_thesis(native,family,f["side"],f"{f['strategy']}/M{minutes}/{symbol}",stamp,
                f.get("regime"),pred.get("expected_net_r"),broken,reason=f["strategy"])
    sealed=now()
    label="WAIT"
    if sealed>=stamp+180000:label="EXPIRED"
    elif not f["accepted"]:label="REJECT_TECHNICAL"
    elif "error" in cost:label="WAIT_MARKET_DATA"
    elif not cost.get("allow_cost"):label="REJECT_COST" if cost.get("reason")=="cost_exceeds_budget" else "WAIT_COST_CONTEXT"
    elif pred.get("recommendation")=="ACCEPT":label="ACCEPT"
    else:label="WAIT_MODEL" if pred.get("recommendation")=="WAIT" else "REJECT_CONTEXT"
    watch=(label!="EXPIRED" and f.get("stop_distance") and f["stop_distance"]>0)
    with db:
        db.execute("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (key,"hypothetical",symbol,f["strategy"],minutes,stamp,sealed,encode(f),encode(pred),encode(cost),
                    "ACCEPT" if f["accepted"] else str(f["reason"]),label))
        db.execute("INSERT INTO paths(id,state) VALUES(?,?)",(key,"PENDING" if watch else "UNPRICED"))


def scan(mt,db,symbol,bound):
    pending=[m for m in (15,30) if bound%(m*60000)==0 and not db.execute(
        """SELECT 1 FROM scans WHERE symbol=? AND minutes=? AND signal_ms=?
           AND (state!='missing_signal_bar' OR ? >= signal_ms+180000)""",(symbol,m,bound,now())).fetchone()]
    if not pending:return
    bars=closed_bars(mt,symbol,bound)
    for m in pending:
        frame=frames(bars,m) if len(bars) else bars
        ts=pd.Timestamp(bound,unit="ms",tz="UTC")
        status="missing_signal_bar"
        if ts in bars.index and ts in frame.index:
            if now()>=bound+180000:status="warm_history_only_missed_window"
            else:
                signals=generate(frame,symbol,m,include_rejections=True)
                rows=signals.loc[signals.index==ts]
                for _,r in rows.iterrows():
                    if specialist(r.strategy,m,symbol) or (m==15 and r.strategy=="momentum"):
                        decision(mt,db,symbol,m,bound,frame,r.to_dict())
                status="scanned"
        with db:
            db.execute("""INSERT INTO scans VALUES(?,?,?,?,?)
                ON CONFLICT(symbol,minutes,signal_ms) DO UPDATE SET
                scanned_ms=excluded.scanned_ms,state=excluded.state
                WHERE scans.state='missing_signal_bar' AND scans.state!=excluded.state""",
                (symbol,m,bound,now(),status))


def fill(mt,db,r):
    if now()>=r["signal_ms"]+180000:
        with db:db.execute("UPDATE paths SET state='EXPIRED' WHERE id=? AND state='PENDING'",(r["id"],))
        return
    try:
        g=None if r["symbol"]=="XAUUSD" else quote(mt,"XAUUSD",deadline=r["signal_ms"]+180000)[0]
        q,received=quote(mt,r["symbol"],floor=r["sealed_ms"]+1,deadline=r["signal_ms"]+180000)
        if g is None:g=q
    except ValueError:return
    if q.time_msc<=r["sealed_ms"] or received>=r["signal_ms"]+180000:return
    f=json.loads(r["features"]);cost=json.loads(r["cost"]);s=archive.SPECS[r["symbol"]]
    sign=f["side"];mid=(q.ask+q.bid)/2;point=s["point"];grid=s["trade_tick_size"]
    entry=round(((q.ask if sign==1 else q.bid)+sign*point)/grid)*grid
    stop=round((entry-sign*f["stop_distance"])/grid)*grid
    target=round((entry+sign*f["target_r"]*abs(entry-stop))/grid)*grid
    mark=q.bid if sign==1 else q.ask
    if min(sign*(mark-stop),sign*(target-mark))<max(grid,s["trade_stops_level"]*point)-1e-10:
        with db:db.execute("UPDATE paths SET state='INVALID_GEOMETRY' WHERE id=?",(r["id"],))
        return
    fee=7*mid*engine.scale(s,mid)/(100*((g.bid+g.ask)/2))
    deadline=received+f["hold_bars"]*r["minutes"]*60000
    d=dict(fill_ms=received,entry_price=entry,side=sign,volume=1.)
    adverse_stop=stop-sign*2*point
    risk=abs(entry-adverse_stop)*engine.scale(s,adverse_stop)+fee+max(0,-engine.funding(d,s,deadline,adverse_stop))
    item=dict(d,fee=fee,risk=risk,mid=mid,spread=q.ask-q.bid,source_ms=q.time_msc)
    mark_pnl=sign*(mark-entry)*engine.scale(s,mark)-fee
    with db:
        db.execute("""UPDATE paths SET state='OPEN',entry_ms=?,entry_price=?,stop=?,target=?,deadline_ms=?,
            last_ms=?,mfe=?,mae=?,entry_meta=? WHERE id=? AND state='PENDING'""",
            (received,entry,stop,target,deadline,received,max(0,mark_pnl),min(0,mark_pnl),encode(item),r["id"]))


def mature(mt,db,r):
    f=json.loads(r["features"]);d=json.loads(r["entry_meta"]);s=archive.SPECS[r["symbol"]];side=f["side"]
    # Keep a two-second watermark. Process all source ticks strictly after the observed fill quote.
    end=min(now()-2000,r["last_ms"]+6*3600000)
    if end<=r["last_ms"]:return
    t,b,a=ticks(mt,r["symbol"],r["last_ms"]+1,end)
    if not len(t):
        with db:db.execute("UPDATE paths SET last_ms=? WHERE id=?",(end,r["id"]))
        return
    # Multiple executable prices can arrive in one millisecond. MT5's native
    # order determines which barrier was reached first.
    mark=b if side==1 else a
    sl=side*(mark-r["stop"])<=1e-10;tp=side*(mark-r["target"])>=-1e-10
    hits=np.flatnonzero(sl|tp|(t>=r["deadline_ms"]))
    idx=int(hits[0]) if len(hits) else len(t)-1
    path=mark[:idx+1];pnl=side*(path-r["entry_price"])*engine.scale(s,path)-d["fee"]
    mfe=max(r["mfe"],float(pnl.max()));mae=min(r["mae"],float(pnl.min()))
    with db:
        if not len(hits):
            db.execute("UPDATE paths SET last_ms=?,mfe=?,mae=? WHERE id=?",(int(t[idx]),mfe,mae,r["id"]))
            return
        at=int(t[idx]);reason="SL" if sl[idx] else "TP" if tp[idx] else "TIME"
        exit_price=mark[idx]-side*({"SL":2,"TP":0,"TIME":1}[reason])*s["point"]
        scale=engine.scale(s,exit_price);mid=(a[idx]+b[idx])/2
        gross=side*(mid-d["mid"])*scale;spread=(a[idx]-b[idx]+d["spread"])*.5*scale
        swap=engine.funding(d,s,at,exit_price)
        net=side*(exit_price-r["entry_price"])*scale-d["fee"]+swap
        slip=gross-spread-d["fee"]+swap-net
        mfe=max(mfe,net);mae=min(mae,net)
        out=dict(r=net/d["risk"],net=net,gross=gross,spread=spread,slip=slip,fee=d["fee"],swap=swap,
                 risk=d["risk"],mfe_r=mfe/d["risk"],mae_r=mae/d["risk"],exit_ms=at,exit_price=exit_price,
                 duration_seconds=(at-r["entry_ms"])/1000,entry_spread_price=d["spread"],exit_spread_price=a[idx]-b[idx],
                 exit_reason=reason,source="prospective hypothetical; observed bid/ask and modeled slip, fee, funding",
                 entry_diagnosis=r["decision"],exit_diagnosis=reason)
        from .learning13 import diagnose
        out["diagnosis13"]=diagnose(f,out,json.loads(r["cost"]))
        db.execute("""UPDATE paths SET state='MATURE',last_ms=?,mfe=?,mae=?,exit_ms=?,outcome=? WHERE id=?""",
                   (at,mfe,mae,at,encode(out),r["id"]))


def work():
    import MetaTrader5 as mt
    DIR.mkdir(parents=True,exist_ok=True)
    last_render=0
    try:
        with closing(connect()) as db:
            while not (DIR/"stop.request").exists():
                stamp=now();bound=stamp//WIDTH*WIDTH;errors={}
                try:
                    if not mt.initialize(timeout=5000):raise ValueError("terminal unavailable")
                    account=mt.account_info()
                    if not account or account.server!="Deriv-Demo" or account.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:
                        raise ValueError("Deriv-Demo verification failed")
                    for r in db.execute("SELECT * FROM opportunities JOIN paths USING(id) WHERE state IN ('OPEN','PENDING')").fetchall():
                        try:(fill if r["state"]=="PENDING" else mature)(mt,db,r)
                        except Exception as exc:errors[r["id"]]=str(exc)
                    for symbol in archive.SPECS:
                        try:scan(mt,db,symbol,bound)
                        except Exception as exc:errors[symbol]=str(exc)
                    day=dt(stamp).date().isoformat()
                    if not db.execute("SELECT 1 FROM reviews WHERE day=?",(day,)).fetchone():
                        from .models12 import review_db
                        result=review_db(DB,now())
                        with db:db.execute("INSERT INTO reviews VALUES(?,?)",(day,encode(result)))
                except Exception as exc:errors["service"]=str(exc)
                status=dict(utc=dt(now()).isoformat(),pid=os.getpid(),mode="hypothetical",
                    universe=list(archive.SPECS),bound_ms=bound,orders_enabled=False,errors=errors,
                    scans=db.execute("SELECT COUNT(*) FROM scans").fetchone()[0],
                    opportunities=db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0],
                    path_counts=dict(db.execute("SELECT state,COUNT(*) FROM paths GROUP BY state").fetchall()))
                publish(DIR/"observer.json",status)
                if now()-last_render>=60000:
                    last_render=now()
                    try:
                        from .dashboard12 import render
                        render()
                    except Exception as exc:
                        status["dashboard_error"]=str(exc);publish(DIR/"observer.json",status)
                time.sleep(3)
    finally:mt.shutdown()


if __name__=="__main__":
    import msvcrt
    DIR.mkdir(parents=True,exist_ok=True)
    with (DIR/"worker.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:raise SystemExit("Specialist worker already running")
        work()
