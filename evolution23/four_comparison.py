"""Append-only reconciliation for the authorized four. Inputs opened read-only.
No calls to MT5: the caller supplies the separately verified deal receipts.
"""
import csv
import json
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from evolution import four_demo as f

FIELDS = """signal strategy symbol origin_ms seal_ms expected action_ms side branch proof
expected_entry expected_sl expected_tp expected_spread expected_fee_lot expected_exit expected_reason expected_net_lot
observer_status demo_status rejection intent_ms quote_ms bid ask spread planned_price requested_price
order_ticket deals executed_price slip_adverse reference_drift_adverse latency_ms seal_to_fill_ms
volume_requested volume_filled budget_usd risk_requested_usd risk_filled_est_usd sl tp actual_sl actual_tp
entry_ms exit_ms exit_price exit_reason gross_usd commission_usd fees_usd swap_usd net_usd
sim_same_volume_usd delta_usd comparison alerts""".split()

def valid_packet(row, packet):
    arm=row["candidate"]
    p=packet.get("decision") or {}
    return bool(arm in f.ARMS and f.ARMS[arm]==row["symbol"]==p.get("symbol")==packet.get("symbol")
        and p.get("arm")==arm and row["signal"]==p.get("signal")==f"FOUR:{arm}:{p.get('origin')}"
        and packet.get("source")=="frozen_four_demo" and packet.get("exit_policy")=="four_fixed_bracket"
        and packet.get("magic")==f.demo.MAGIC and p.get("proof") and p.get("side") in (-1,1)
        and packet.get("side")==("BUY" if p["side"]==1 else "SELL")
        and packet.get("stop_loss")==p.get("sl",0)/100 and packet.get("take_profit")==p.get("tp",0)/100)

def blank(arm,d):
    s=f.ARMS[arm]
    return dict(signal=f"FOUR:{arm}:{d}",strategy=arm,symbol=s,origin_ms=d,expected="UNKNOWN",
                observer_status="NO_SEAL",expected_fee_lot=f.CONTRACT[s][-1],alerts=[])

def reference(arm,d,parts):
    r=blank(arm,d)
    if "decision" not in parts:
        r["observer_status"]="INCOMPLETE" if "incompleto" in parts else "WAITING"
        return r
    stamp,obj=parts["decision"]
    r.update(seal_ms=stamp,expected="ABSTAIN",observer_status="NO_ENTRY")
    unit=f.CONTRACT[r["symbol"]][0]
    def price(x):return x/100
    if arm.startswith("K0"):
        if not obj:return r
        side,branch,action,px,sl,tp,_=obj
        e=parts.get("evento",(0,{}))[1]
        frame=parts.get("m:"+str((action-d)//60000),(0,{}))[1]
        if e.get("uid")!=r["symbol"]+"_"+str(d) or frame.get("orden")!=obj:
            r["alerts"].append("K0_SEAL_MISMATCH")
        proof=f.digest(f.enc([obj,e,frame]).encode())
        r.update(expected="ENTRY",side="BUY" if side==1 else "SELL",action_ms=action,branch=branch,
                 proof=proof,expected_entry=price(px),expected_sl=price(sl),expected_tp=price(tp),
                 observer_status="INCOMPLETE" if "incompleto" in parts else "WAIT_EXIT")
        if "cierre" not in parts or "incompleto" in parts:return r
        z=parts["cierre"][1]
        if z.get("fin") not in ("TP","SL","TIME") or z.get("precio")!=px:
            r["alerts"].append("K0_EXIT_MISMATCH")
            return r
        ticks=z["neto"]*z["riesgo"]
        r.update(expected_spread=price(z["spread"]),expected_exit=price(z["precio_fin"]),expected_reason=z["fin"])
    else:
        if obj.get("state")!="ENTRY_REQUESTED" or obj.get("reason"):return r
        side=obj["side"]
        r.update(seal_ms=stamp,expected="ENTRY",side="BUY" if side==1 else "SELL",action_ms=obj["timestamp"],
                 branch="IMPULSE",proof=f.digest(f.enc(dict(r=obj,stamp=stamp)).encode()),observer_status="WAIT_FILL")
        if "virtual_only" not in parts:return r
        v=parts["virtual_only"][1]
        if v.get("reason"):
            r.update(observer_status="REJECTED",expected_reason=v["reason"])
            return r
        r.update(expected_entry=price(v["entry"]),expected_sl=price(v["stop_loss"]),expected_tp=price(v["take_profit"]),
                 expected_spread=price(v["ask"]-v["bid"]),observer_status="WAIT_EXIT")
        if "outcome" not in parts:return r
        z=parts["outcome"][1]
        if not z.get("complete"):
            r.update(observer_status="INCOMPLETE",expected_reason=z.get("exit_reason"))
            return r
        ticks=z["net_ticks"]
        r.update(expected_exit=price(z["exit_price"]),expected_reason=z["exit_reason"])
    net=price(ticks)*unit
    if not math.isclose(net,side*(r["expected_exit"]-r["expected_entry"])*unit-r["expected_fee_lot"],abs_tol=.00001):
        r["alerts"].append("VIRTUAL_PNL_MISMATCH")
        return r
    r.update(observer_status="CLOSED",expected_net_lot=net)
    return r

def read_signals(arm,since):
    sym=f.ARMS[arm]
    by={}
    if arm.startswith("K0"):
        with closing(f.ro(f.K/f"{f.KVER}_{sym}_observacion.sqlite")) as c:
            _,symbol,mode,start,version=c.execute("select * from sello").fetchone()
            f.check(sym==symbol and mode=="observacion" and version==f.digest((f.K/"observador_equivalente.py").read_bytes()),"source")
            for d,k,ms,p,h in c.execute("""select t,clave,recibido,dato,sha from historia
               where t>? and t>=? and clave!='M15' and clave!='posterior'""",(since,start+90*f.DAY)):
                f.check(f.digest(p.encode())==h,"corrupt seal")
                by.setdefault(d,{})[k]=(ms,json.loads(p))
    else:
        with closing(f.ro(f.QR/"v0.sqlite")) as c:
            f.check(json.loads(c.execute("select v from meta where k='identity'").fetchone()[0])==f.QPIN,"wrong source")
            for d, in c.execute("select t from setups where s=? and t>?",(sym,since)):by[d]={}
            for d,k,ms,p in c.execute("select t,stage,stamp,p from events where s=? and t>?",(sym,since)):
                by.setdefault(d,{})[k]=(ms,json.loads(p))
    return [reference(arm,d,x) for d,x in by.items()]
def compare(ref,row=None,evidence=None,rejection=None):
    r={**ref,"alerts":list(ref["alerts"]),"demo_status":"NO_INTENT","comparison":"NOT_PAIRED"}
    if rejection:r.update(rejection=rejection["code"],demo_status="BLOCKED")
    if not row:return r
    p=json.loads(row["packet"]);d=p["decision"];q=p["quote"]
    sent=row["latency_ms"] is not None or bool(evidence)
    r.update(demo_status=row["state"],intent_ms=row["attempted_ms"],quote_ms=q["source_ms"],
        bid=q["bid"],ask=q["ask"],spread=round(q["ask"]-q["bid"],8),planned_price=p["requested_price"],
        requested_price=p["requested_price"] if sent else None,volume_requested=p["volume"] if sent else None,
        budget_usd=p["budget"],risk_requested_usd=p["risk"],sl=p["stop_loss"],tp=p["take_profit"],
        order_ticket=row["order_ticket"] or None,rejection=row["rejection"],latency_ms=row["latency_ms"])
    if not valid_packet(row,p) or r.get("proof")!=d["proof"] or r.get("seal_ms")!=d["seal"]:
        r["alerts"].append("ORIGIN_MISMATCH")
    if r.get("expected_entry") is not None and (r["expected_entry"],r["expected_sl"],r["expected_tp"])!=(
        d["reference"]/100,r["sl"],r["tp"]):
        r["alerts"].append("BRACKET_OR_REFERENCE_MISMATCH")
    if not 0<p["risk"]<=p["budget"]:r["alerts"].append("RISK_EXCEEDED")
    if not evidence:
        if row["state"] in ("CLOSED","OPEN"):r["alerts"].append("MT5_UNCONFIRMED")
        return r
    report=json.loads(row["report"])
    ex=evidence["fill_price"];vol=evidence["volume"];sg=d["side"]
    protection=evidence["protections"]
    if not protection or not all(x["matches"] for x in protection):r["alerts"].append("MT5_PROTECTION")
    else:r.update(actual_sl=protection[0]["sl"],actual_tp=protection[0]["tp"])
    risk=report["diagnostics"].get("risk_at_fill_estimate_usd")
    if risk is None or risk>p["budget"]+.005:r["alerts"].append("FILL_RISK")
    if not d["seal"]<report["entry_time_ms"]:r["alerts"].append("SEAL_TIMING")
    r.update(executed_price=ex,volume_filled=vol,entry_ms=report["entry_time_ms"],risk_filled_est_usd=risk,
       slip_adverse=round(sg*(ex-p["requested_price"]),8),seal_to_fill_ms=report["entry_time_ms"]-d["seal"],
       deals=[x["ticket"] for x in evidence["deals"]])
    if r.get("expected_entry") is not None:r["reference_drift_adverse"]=round(sg*(ex-r["expected_entry"]),8)
    if row["state"]!="CLOSED":return r
    net=evidence.get("pnl_usd") or {}
    if not net.get("reconciled"):
        r["alerts"].append("MT5_PNL_MISMATCH")
        return r
    r.update(net_usd=net["net"],gross_usd=net["gross"],commission_usd=net["commission"],fees_usd=net["fee"],
        swap_usd=net["swap"],exit_ms=report["exit_time_ms"],exit_price=report["exit_price"],exit_reason=report.get("close_basis"))
    if r["observer_status"]=="CLOSED" and not r["alerts"]:
        virtual=r["expected_net_lot"]*vol
        r.update(sim_same_volume_usd=round(virtual,8),delta_usd=round(net["net"]-virtual,8),comparison="PAIRED_SAME_VOLUME")
    elif r["observer_status"]=="WAIT_EXIT":r["comparison"]="PENDING_SIM"
    return r

def persist(out,records,since,errors):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    ms=f.now()
    with closing(sqlite3.connect(out/'four_comparison.sqlite3',timeout=3)) as log:
        log.executescript("""
        create table if not exists versions(id integer primary key,signal text,at_ms integer,hash text,body text);
        create index if not exists by_id on versions(signal,id);
        create view if not exists latest as select * from versions where id in (select max(id) from versions group by signal);
        create table if not exists status(id integer primary key check(id=1),since_ms integer,updated_ms integer,issues text);
        """)
        with log:
            for record in records:
                raw=f.enc(record);h=f.digest(raw.encode())
                prev=log.execute("select hash from versions where signal=? order by id desc limit 1",(record['signal'],)).fetchone()
                if prev and prev[0]==h:continue
                log.execute("insert into versions(signal,at_ms,hash,body) values(?,?,?,?)",(record['signal'],ms,h,raw))
            log.execute("insert or replace into status values(1,?,?,?)",(since,ms,f.enc(errors)))
        view=[json.loads(x[0]) for x in log.execute("select body from latest order by json_extract(body,'$.origin_ms'),signal")]
    dest=out/'four_comparison.csv'
    with tempfile.NamedTemporaryFile('w',encoding='utf-8-sig',newline='',dir=out,delete=False) as temp:
        w=csv.DictWriter(temp,fieldnames=FIELDS)
        w.writeheader()
        for r in view:
            w.writerow({k:f.enc(v) if isinstance(v,list) else v for k,v in r.items()})
    try:os.replace(temp.name,dest)
    finally:Path(temp.name).unlink(missing_ok=True)
    return dict(asof_ms=ms,since_ms=since,signals=len(view),paired=sum(v["comparison"]=="PAIRED_SAME_VOLUME" for v in view),
                verified_closes=sum(v.get("net_usd") is not None for v in view),issues=errors)

def reconcile(out,grant,rows,receipts,rejections,reader=read_signals):
    since=grant["since"];refs={};issues=[]
    for arm in f.ARMS:
        try:
            for ref in reader(arm,since):refs[ref["signal"]]=ref
        except Exception as exc:
            issues.append(arm+": "+str(exc)[:150])
    orders={r["signal"]:dict(r) for r in rows if r["signal"].startswith("FOUR:")}
    records=[]
    for key in sorted(set(refs)|set(orders)|set(rejections)):
        _,arm,d=key.split(":")
        ref=refs.get(key) or blank(arm,int(d))
        try:
            rec=compare(ref,orders.get(key),receipts.get(key),rejections.get(key))
            records.append(rec)
            issues.extend(key+":"+v for v in rec["alerts"])
        except Exception as exc:
            issues.append(key+": "+str(exc)[:150])
    return persist(out,records,since,issues)
