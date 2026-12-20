"""Read-only opportunity coordinator and prospective feedback, isolated from 1.3."""
import hashlib
import json
import math
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime,UTC
import numpy as np
import pandas as pd
import MetaTrader5 as mt
from specialist_lab import observer as obs
from specialist_lab.costs import estimate
from specialist_lab.learning13 import peer_context
from specialist_lab.models12 import predict
from strategy_lab.signals import generate
from strategy_lab.portfolio import GROUPS
from .rules import OUT,ARMS,signals,session
from .portfolio import inputs
ROOT=OUT.parents[1]
DB=OUT/"shadow.sqlite3"
def reservation_budget(symbol,equity,room,streak,reservations):
    from evolution.demo_live import CRYPTO_PRIORITY
    families={**GROUPS,**dict.fromkeys(CRYPTO_PRIORITY,"crypto")}
    group=families.get(symbol)
    if group is None or any(r is None or not math.isfinite(r) or r<0 for _,r in reservations):return 0.
    total=sum(r for _,r in reservations)
    # An unknown family consumes both global and family headroom until classified.
    occupied=sum(r for sym,r in reservations if families.get(sym) in (None,group))
    return max(0.,min(equity*.001*(.75 if streak>=2 else 1),room-total,equity*.0075-total,equity*.005-occupied))

def ro(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=3)

def seed():
    p=inputs();p=p[(p.cost==1.5)&p.arm.isin(ARMS)].copy()
    p["session"]=session(pd.to_datetime(p.signal_ms,unit="ms",utc=True))
    out={"last_exit":int(p.exit_ms.max()),"arms":{},"cells":{}}
    def summary(g):return [int(len(g)),float(g.r.sum()),float((g.r**2).sum())]
    for a,g in p.groupby("arm"):out["arms"][a]=summary(g)
    for key,g in p.groupby(["arm","regime","session"]):out["cells"]["|".join(key)]=summary(g)
    body=json.dumps(out,sort_keys=True).encode();out["version"]=hashlib.sha256(body).hexdigest()
    model_dir=OUT/"models";model_dir.mkdir(exist_ok=True)
    artifact=model_dir/(out["version"]+".json")
    if not artifact.exists():artifact.write_text(json.dumps(out))
    (OUT/"prior.json").write_text(json.dumps(out))
    if not (model_dir/"registry.json").exists():
        (model_dir/"registry.json").write_text(json.dumps(dict(champion=out["version"],challenger="mature-feedback-v1",authority="shadow",execution=False)))
    return out

def bars5(bound):
    path=OUT/"eurusd_m5.pkl"
    prior=pd.read_pickle(path) if path.exists() else pd.DataFrame()
    start=bound-4*86400000
    if len(prior):start=max(start,int(prior.index[-1].timestamp()*1000))
    parts=[prior] if len(prior) else []
    for lo in range(start,bound,6*3600000):
        t,b,a=obs.ticks(mt,"EURUSD",lo,min(bound,lo+6*3600000)-1)
        if not len(t):continue
        mid=(a+b)/2;k=t//300000;i=np.r_[0,np.flatnonzero(np.diff(k))+1];j=np.r_[i[1:],len(t)]-1
        parts.append(pd.DataFrame(dict(open=mid[i],close=mid[j],high=np.maximum.reduceat(mid,i),low=np.minimum.reduceat(mid,i),spread=np.add.reduceat(a-b,i)/(j-i+1),tick_volume=j-i+1),index=pd.to_datetime((k[i]+1)*300000,unit="ms",utc=True)))
    if not parts:return prior
    b=pd.concat(parts).loc[lambda x:x.index>=pd.Timestamp(bound-5*86400000,unit="ms",tz="UTC")]
    b.to_pickle(path.with_suffix(".tmp"));os.replace(path.with_suffix(".tmp"),path);return b

def scan(db,bound,prior):
    if bound<=prior["last_exit"]:raise ValueError("model training cutoff exceeds bar close")
    proposals=[];frames={}
    liquid=[f"liquid/{name}/M{m}/EURUSD" for name in ("momentum","pullback","compression_breakout","volatility_expansion") for m in (15,30)]
    for arm in (*ARMS,*liquid):
        name,m,s=arm.split("/")[-3:];minutes=int(m[1:])
        if bound%(minutes*60000):continue
        if db.execute("select 1 from scanned where arm=? and bound=?",(arm,bound)).fetchone():continue
        ts=pd.Timestamp(bound,unit="ms",tz="UTC")
        if minutes==5:b=bars5(bound)
        else:
            def frame(sym):
                if sym not in frames:
                    path=obs.DIR/(sym+"_bars.pkl")
                    frames[sym]=pd.read_pickle(path).loc[:ts] if path.exists() else pd.DataFrame()
                return frames[sym]
            b=frame(s)
            if b.empty or b.index[-1]!=ts:continue
            if minutes==30:b=obs.frames(b,30)
            if minutes==60:
                group=b.resample("1h",closed="right",label="right")
                b=group.agg(dict(open="first",high="max",low="min",close="last",spread="mean"))[group.close.count()==4]
        if b.empty or b.index[-1]!=ts:continue
        if name in ("relative_strength","session_pullback","micro_speed"):
            peer=frame("US SP 500") if name=="relative_strength" else None
            if peer is not None and (peer.empty or peer.index[-1]!=ts):continue
            rows=signals(b,peer,arm)
        else:
            rows=generate(b,s,minutes,include_rejections=True)
            rows=rows[rows.strategy==("volatility_expansion" if name=="session_expansion" else name)]
            if name=="session_expansion" and session([ts])[0]!="Tokyo":rows=rows.iloc[:0]
            if arm.startswith("liquid/") and session([ts])[0] not in ("London","overlap","New York"):rows=rows.iloc[:0]
        hit=rows.loc[rows.index==ts]
        if len(hit):
            f=json.loads(hit.iloc[0].to_json());f.update(signal_ms=bound,session=str(session([ts])[0]),arm=arm)
            from evolution.fundamentals import known,macro_known
            with closing(ro(ROOT/"evolution/results/memory.sqlite3")) as memory:
                memory.row_factory=sqlite3.Row
                at=obs.now()
                f.update(events=known(memory,at),macro_context=macro_known(memory,at),macro_acquired_asof=at)
            ranges=b.high-b.low
            scale=ranges.shift().rolling(64,min_periods=24).median().iloc[-1]
            f["extreme_range"]=bool(scale>0 and ranges.iloc[-1]>3*scale)
            f["exhaustion_proxy"]=bool(scale>0 and ranges.iloc[-1]>2*scale and (b.close.iloc[-1]-b.open.iloc[-1])*f["side"]<=0)
            from evolution22.intelligence import bar_context
            f.update(bar_context(b))
            key="|".join([arm,f["regime"],f["session"]])
            n,total,sq=prior["arms"].get(arm,[0,0,0]);cn,ct,_=prior["cells"].get(key,[0,0,0])
            # Only already matured outcomes in this arm can affect a later decision.
            feedback=db.execute("""select id,json_extract(outcome,'$.r') from paths join opportunities using(id)
                where json_extract(features,'$.arm')=? and state='MATURE' and exit_ms<? order by exit_ms,id""",(arm,bound)).fetchall()
            nn=len(feedback);nt=sum(v for _,v in feedback)
            mean=(total+nt)/(20+n+nn);ev=(ct+20*mean)/(cn+20)
            pred=dict(expected_net_r=ev,uncertainty_se=math.sqrt(max(0,sq/max(1,n)-(total/max(1,n))**2)/max(n,1)),version=prior["version"],support=cn,new_mature=nn)
            baseline=(ct+20*total/(20+n))/(cn+20)
            state_id=hashlib.sha256(obs.encode([prior["version"],arm,[tuple(row) for row in feedback]]).encode()).hexdigest()
            pred.update(champion_expected_r=baseline,challenger_expected_r=ev,challenger_version=state_id)
            try:pred["reference_models"]=predict(f,obs.now())
            except (ValueError,KeyError,TypeError) as exc:
                pred["reference_models"]=dict(recommendation="WAIT",reason=str(exc))
            cost={}
            try:
                q,received=obs.quote(mt,s,floor=bound,deadline=bound+180000,context=True)
                gold,_=obs.quote(mt,"XAUUSD",deadline=bound+180000,context=True)
                past=b[b.index<ts];ref=past[past.index.hour//4==ts.hour//4].spread.tail(64)
                cost=estimate(s,f["side"],q.bid,q.ask,f["stop_distance"],1.5,float(ref.median()),received,minutes*f["hold_bars"],(gold.bid+gold.ask)/2)
                cost.update(source_ms=q.time_msc,bid=q.bid,ask=q.ask)
            except (ValueError,TypeError) as exc:cost["error"]=str(exc)
            if minutes in (15,30):f["peer_correlations"]=peer_context(s,b,obs.DIR,bound)
            else:f["peer_correlations"]=None
            own=obs.DIR/(s+"_bars.pkl");benchmark=obs.DIR/"US SP 500_bars.pkl"
            if own.exists() and benchmark.exists():
                a=pd.read_pickle(own).close.loc[:ts];p=pd.read_pickle(benchmark).close.loc[:ts]
                if len(a)>=5 and len(p)>=5 and a.index[-1]==p.index[-1]:
                    f["rel_return"]=float(a.iloc[-1]/a.iloc[-5]-p.iloc[-1]/p.iloc[-5])
            proposals.append((ev,arm,f,pred,cost))
        if hit.empty:
            with db:db.execute("insert or ignore into scanned values(?,?)",(arm,bound))
    # One allocation per symbol. The active demo ledger is strictly read-only.
    with closing(ro(ROOT/"evolution/runtime/demo-live.sqlite3")) as live:
        reservations=live.execute("select symbol,json_extract(packet,'$.risk') from intents where state not in ('REJECTED','CLOSED')").fetchall()
        day=datetime.now(UTC).date().isoformat()
        water=live.execute("select opening,(select max(peak) from equity) from equity where day=?",(day,)).fetchone()
        latched=live.execute("select 1 from controls where key in ('stop','flatten','loss:drawdown',?)",("loss:"+day,)).fetchone()
    reservations+=db.execute("""select symbol,json_extract(features,'$.risk_usd') from opportunities join paths using(id)
        where decision='SIMULATE' and state in ('PENDING','OPEN')""").fetchall()
    acct=mt.account_info()
    if not acct or acct.server!="Deriv-Demo" or acct.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:raise RuntimeError("demo disconnected")
    db.execute("insert or ignore into capital values(1,?)",(acct.equity,))
    origin=db.execute("select initial from capital where id=1").fetchone()[0]
    closes=db.execute("""select exit_ms,json_extract(outcome,'$.net')*a.volume
        from opportunities join paths using(id) join allocations a using(id)
        where decision='SIMULATE' and state='MATURE' and a.volume>0 order by exit_ms,id""").fetchall()
    equity=peak=opening=origin;streak=0
    midnight=int(datetime.now(UTC).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()*1000)
    for at,net in closes:
        equity+=net;peak=max(peak,equity);streak=streak+1 if net<0 else 0
        if at<midnight:opening=equity
    for symbol,entry,features,meta,volume in db.execute("""select symbol,entry_price,features,entry_meta,a.volume
        from opportunities join paths using(id) join allocations a using(id) where state='OPEN' and a.volume>0"""):
        side=json.loads(features)["side"]
        q=mt.symbol_info_tick(symbol)
        if not q or not 0<=obs.now()-q.time_msc<180000:latched=True;continue
        mark=q.bid if side==1 else q.ask
        pnl=mt.order_calc_profit(mt.ORDER_TYPE_BUY if side==1 else mt.ORDER_TYPE_SELL,symbol,volume,entry,mark)
        if pnl is None:latched=True;continue
        equity+=pnl-json.loads(meta)["fee"]*volume
    with db:
        db.execute("insert or ignore into guards values('peak',?)",(origin,))
        db.execute("update guards set value=max(value,?) where key='peak'",(equity,))
        db.execute("insert or ignore into guards values(?,?)",("opening:"+day,equity))
        peak=max(peak,db.execute("select value from guards where key='peak'").fetchone()[0])
        opening=max(opening,db.execute("select value from guards where key=?",("opening:"+day,)).fetchone()[0])
        if equity<=peak*.94:db.execute("insert or ignore into guards values('halt',1)")
        if equity<=opening*.985:db.execute("insert or ignore into guards values(?,1)",("halt:"+day,))
    latched=latched or db.execute("select 1 from guards where key in ('halt',?)",("halt:"+day,)).fetchone()
    equity=min(equity,acct.equity)
    room=min(equity-opening*.985,equity-peak*.94,
             acct.equity-water[0]*.985,acct.equity-water[1]*.94) if water and not latched else 0
    for ev,arm,f,pred,cost in sorted(proposals,key=lambda x:(-x[0],x[1])):
        s=f["symbol"];spec=mt.symbol_info(s)
        budget=reservation_budget(s,equity,room,streak,reservations)
        reason="SIMULATE";risk=0.;volume=0.;margin=None
        if not f.get("accepted",True):reason="technical_veto"
        elif not cost.get("expected_cost_unit") or not spec:reason="missing_cost"
        elif not budget:reason="risk_halt"
        elif s in dict(reservations):reason="symbol_occupied"
        elif ev<=0:reason="negative_expectancy"
        elif arm in ARMS[1:3] and pred.get("reference_models",{}).get("recommendation")!="ACCEPT":reason="context_veto"
        else:
            action=mt.ORDER_TYPE_BUY if f["side"]==1 else mt.ORDER_TYPE_SELL
            px=cost["ask"] if f["side"]==1 else cost["bid"]
            loss=mt.order_calc_profit(action,s,spec.volume_min,px,px-f["side"]*f["stop_distance"])
            if loss is None:reason="unpriced_risk"
            else:
                unit=abs(loss)/spec.volume_min+cost["expected_cost_unit"]
                volume=min(spec.volume_max,math.floor(budget/unit/spec.volume_step)*spec.volume_step)
                if volume<spec.volume_min:reason="minimum_lot"
                else:
                    margin=mt.order_calc_margin(action,s,volume,px);risk=volume*unit
                    if margin is None or margin>acct.margin_free:reason="margin"
        from evolution21.models import advise
        try:
            unavailable=reason in ("risk_halt","missing_cost","margin","unpriced_risk","minimum_lot","symbol_occupied")
            advice=advise(f,cost,0 if unavailable else budget)
            if unavailable:advice["budget_block"]=reason
            if obs.now()>=bound+180000:advice.update(action="WAIT",reason="expired",expected_contribution_usd=0.)
            pred["selector21"]=advice
        except (OSError,ValueError,TypeError,KeyError) as exc:pred["selector21"]=dict(action="WAIT",error=str(exc))
        from evolution22.observer import propose
        try:
            pred["adaptive22"]=propose(db,mt,f,cost,pred,acct,equity,budget,streak)
        except Exception as exc:
            pred["adaptive22"]=dict(action="WAIT",reason="model_unavailable",error=repr(exc),authority="shadow_only")
        stamp=obs.now()
        if stamp>=bound+180000:
            reason="expired"
            pred["adaptive22"].update(action="WAIT",boost_action="WAIT",reason="expired",boost_volume=0.,proposed_volume=0.,proposed_risk_usd=0.)
        if reason=="SIMULATE":reservations.append((s,risk))
        f.update(budget_usd=budget,risk_usd=risk,volume=volume,margin_usd=margin)
        if arm==ARMS[7] and f.get("accepted",False) and stamp<bound+180000:
            from .proposal import proposal
            f["pilot_proposal"]=proposal(f,bound,stamp)
        pred["recommendation"]="WAIT" if reason in ("expired","missing_cost","risk_halt") else "REJECT" if reason!="SIMULATE" else "REDUCE_RISK" if streak>=2 else "ACCEPT"
        pred["decision_ms"]=stamp
        ident=f"2:{arm}:{bound}"
        with db:
            db.execute("insert into opportunities values(?,?,?,?,?,?,?,?,?,?,?,?)",(ident,"hypothetical",s,f["strategy"],f["minutes"],bound,stamp,obs.encode(f),obs.encode(pred),obs.encode(cost),str(f.get("accepted",True)),reason))
            valid_stop=f.get("stop_distance") is not None and math.isfinite(f["stop_distance"]) and f["stop_distance"]>0
            state="EXPIRED" if stamp>=bound+180000 else "PENDING" if valid_stop else "UNPRICED"
            db.execute("insert into paths(id,state) values(?,?)",(ident,state))
            db.execute("insert into scanned values(?,?)",(arm,bound))

def serve():
    import msvcrt
    with (OUT/"worker.lock").open("a+b") as lock,closing(obs.connect( DB)) as db:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:return
        db.execute("create table if not exists scanned(arm text,bound integer,primary key(arm,bound))")
        db.execute("create table if not exists capital(id integer primary key,initial real not null)")
        db.execute("create table if not exists guards(key text primary key,value real not null)")
        db.execute("create table if not exists allocations(id text primary key,volume real,risk real)")
        db.execute("create table if not exists advice_exits22(id text,bar_ms integer,decision_ms integer,quote_ms integer,output text,primary key(id,bar_ms))")
        registry=json.loads((OUT/"models/registry.json").read_text())
        prior=json.loads((OUT/"models"/(registry["champion"]+".json")).read_text())
        rendered=0
        while not (OUT/"stop.request").exists():
            error=None
            try:
                if not mt.initialize(timeout=5000):raise RuntimeError("MT5 unavailable")
                a=mt.account_info()
                if not a or a.server!="Deriv-Demo" or a.trade_mode!=mt.ACCOUNT_TRADE_MODE_DEMO:raise RuntimeError("demo required")
                for row in db.execute("select * from opportunities join paths using(id) where state in ('OPEN','PENDING')").fetchall():
                    try:
                        if row["state"]=="PENDING":obs.fill(mt,db,row)
                        if row["decision"]=="SIMULATE":
                            filled=db.execute("select entry_meta from paths where id=? and state='OPEN'",(row["id"],)).fetchone()
                            if filled:
                                f=json.loads(row["features"]);unit=json.loads(filled[0])["risk"]
                                spec=obs.archive.SPECS[row["symbol"]]
                                amount=min(f["volume"],obs.engine._lot(spec,f["risk_usd"],unit))
                                with db:db.execute("insert or ignore into allocations values(?,?,?)",(row["id"],amount,unit*amount))
                        if row["state"]=="OPEN":
                            obs.mature(mt,db,row)
                            current=db.execute("select * from opportunities join paths using(id) where id=? and state='OPEN'",(row["id"],)).fetchone()
                            if current:
                                from evolution22.observer import record_exit
                                record_exit(db,mt,current)
                    except (ValueError,RuntimeError,OSError) as exc:error=f"{row['id']} {exc}"
                now=obs.now();bound=now//300000*300000
                if now-bound<180000:scan(db,bound,prior)
                if now-rendered>60000:
                    from .dashboard import render
                    from evolution22.observer import record_confirmed_demo
                    record_confirmed_demo(db,mt)
                    from evolution21.monitor import review
                    review(now)
                    from evolution22.intelligence import review as review_entry_context
                    review_entry_context(now)
                    from evolution23.experience import run as synchronize_experiences
                    synchronize_experiences()
                    render();rendered=now
            except Exception as exc:error=repr(exc)
            obs.publish(OUT/"heartbeat.json",dict(pid=os.getpid(),utc=datetime.now(UTC).isoformat(),error=error,mode="shadow"))
            time.sleep(5)
if __name__=="__main__":serve()
