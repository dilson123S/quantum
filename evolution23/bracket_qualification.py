"""Per-specialist extended-horizon preflight for the existing demo coordinator."""
import argparse
from contextlib import closing
from datetime import datetime,UTC
import json,math,time
from pathlib import Path
from evolution import capital,demo
from evolution.demo_live import CRYPTO,open_live,authority,reconcile_demo,filling,pilot_enabled
from evolution.bracket_pilot import flag_for,ARM,funding_unit
from evolution.crypto_demo import size_crypto
from evolution22.status import ROOT,readonly
from evolution26.feed import mt
from evolution26.pricing import bracket


def verify(db,src,account,reports,day,symbol,arm,protected,features=None):
    auth=authority(db,mt);s=mt.symbol_info(symbol);tick=mt.symbol_info_tick(symbol)
    f=(None if features else src.execute("select features from signals where arm=? order by ms desc limit 1",(arm,)).fetchone())
    reasons=[]
    if not protected:reasons.append("sin antecedente conciliado de SL y TP en servidor para el instrumento")
    if not pilot_enabled(db,auth,arm):reasons.append("admisión demo del símbolo todavía condicional")
    if features is None and f is None:return dict(passed=False,reasons=reasons+["sin geometría de señal registrada"])
    f=features if features is not None else json.loads(f[0]);at=time.time_ns()//1000000
    if not s or not tick or not 0<=at-tick.time_msc<30000 or not 0<tick.bid<tick.ask:
        return dict(passed=False,reasons=reasons+["cotización directa no válida"])
    if s.trade_mode!=mt.SYMBOL_TRADE_MODE_FULL:reasons.append("contrato sin ejecución completa")
    def control(key):return float(db.execute("select value from controls where key=?",(key,)).fetchone()[0])
    tagged=(control("tagged_last"),control("tagged_day:"+day),control("tagged_peak"))
    try:limit,alloc=capital.risk_limit(db,mt,symbol,reports,account.equity,day,tagged)
    except ValueError as exc:
        if str(exc) not in {"projected_capital_limit","unpriced_account_exposure","unresolved_account_exposure"}:raise
        return dict(passed=False,reasons=reasons+[str(exc)])
    spec=s._asdict()
    snap=dict(symbol=symbol,quote=dict(bid=tick.bid,ask=tick.ask,receive_ms=at),
              account=dict(margin_free=account.margin_free),contract=spec)
    checks={}
    for name,sign,action in (("BUY",1,mt.ORDER_TYPE_BUY),("SELL",-1,mt.ORDER_TYPE_SELL)):
        try:
            p=bracket(dict(dist=f["dist"],side=sign),tick.bid,tick.ask,spec,1)
            if p is None:raise ValueError("geometría incompatible con el contrato")
            unit=funding_unit(mt,s,name,max(p["stop"],p["target"]))
            packet=size_crypto(mt,snap,name,p["stop"],p["target"],p["fee"]+2*s.point*s.trade_contract_size+9*unit,limit)
            request=dict(action=mt.TRADE_ACTION_DEAL,type=action,symbol=symbol,volume=packet["volume"],price=packet["requested_price"],
                         sl=p["stop"],tp=p["target"],magic=demo.MAGIC,type_filling=filling(mt,symbol),type_time=mt.ORDER_TIME_GTC)
            check=mt.order_check(request)
            if check is None or check.retcode!=0:raise ValueError("order_check "+str(check.retcode if check else mt.last_error()))
            checks[name]=dict(risk=packet["risk"],margin=packet["margin"],carry=9*unit*packet["volume"],sl=p["stop"],tp=p["target"])
        except ValueError as exc:reasons.append(name+": "+str(exc))
    return dict(passed=not reasons,reasons=reasons,geometry_ms=f["ms"],proof_order=protected,quote_ms=tick.time_msc,
                swap_mode=s.swap_mode,triple_day=s.swap_rollover3days,allocation=alloc,checks=checks)


def protection_history(reports):
    proof={}
    for r in reports:
        if r["state"]!="CLOSED" or not r["entry_deals"]:continue
        deal=mt.history_deals_get(ticket=r["entry_deals"][0])
        order=mt.history_orders_get(ticket=deal[0].order) if deal else None
        if order and order[0].symbol==r["symbol"] and order[0].magic==demo.MAGIC and all(
                math.isclose(a,b,rel_tol=1e-10) and a>0 for a,b in
                [(order[0].sl,r["packet"]["stop_loss"]),(order[0].tp,r["packet"]["take_profit"])]):
            proof[r["symbol"]]=order[0].ticket
    return proof

def run(apply=False):
    if not mt.initialize():raise RuntimeError(str(mt.last_error()))
    try:
        with closing(open_live()) as db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
            authority(db,mt);day=datetime.now(UTC).date().isoformat()
            account=mt.account_info();reports=reconcile_demo(db,mt);proof={}
            if not capital.config(db) or capital.LIMITS["per_trade"]!=.005:raise ValueError("unexpected capital profile")
            proof=protection_history(reports)
            checks={arm:verify(db,src,account,reports,day,symbol,arm,proof.get(symbol)) for arm,symbol in CRYPTO.items()}
            if apply:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    authority(db,mt)
                    if mt.positions_get()!=() or mt.orders_get()!=() or db.execute("select 1 from intents where state not in ('CLOSED','REJECTED')").fetchone():
                        raise ValueError("handover requires reconciled flat inventory")
                    demo.check_loss_latches(db,day)
                    if db.execute("select 1 from controls where key in ('stop','flatten','drawdown')").fetchone():raise ValueError("risk latch")
                    for arm,r in checks.items():
                        if r["passed"] and arm!=ARM:
                            db.execute("insert or ignore into controls values(?,?)",(flag_for(arm),str(time.time_ns()//1000000)))
            for arm,r in checks.items():
                row=db.execute("select value from controls where key=?",(flag_for(arm),)).fetchone()
                r["since_ms"]=int(row[0]) if row else None
            result=dict(utc=datetime.now(UTC).isoformat(),demo=account.server,applied=apply,limits=capital.LIMITS,arms=checks)
            path=ROOT/"evolution23/results/bracket_qualification.json"
            path.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf8")
            from collections import Counter
            print(Counter((CRYPTO[k],v["passed"],bool(v["since_ms"])) for k,v in checks.items()))
    finally:mt.shutdown()

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--apply",action="store_true");run(parser.parse_args().apply)


def verify_worker(at):
    import psutil
    hb=json.loads((ROOT/"evolution/results/observer.json").read_text(encoding="utf8"))
    sup=json.loads((ROOT/"evolution/results/supervision.json").read_text(encoding="utf8"))
    pulse=int(datetime.fromisoformat(hb["at_utc"]).timestamp()*1000)
    if not (hb.get("connection")=="Deriv-Demo" and 0<=at-pulse<30000 and
            hb["pid"]==sup["executor_pid"] and psutil.Process(hb["pid"]).ppid()==sup["supervisor_pid"] and
            psutil.Process(hb["pid"]).cmdline()[-3:]==["-m","evolution.runner","demo"]):
        raise RuntimeError("qualified executor recovery state unverified")


def natural_review():
    """Qualify future tickets only, after a new natural opportunity for this arm."""
    at=time.time_ns()//1000000
    with closing(open_live()) as db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
        if (not db.execute("select 1 from controls where key='prospective_bracket_start'").fetchone()
                or not db.execute("select 1 from sqlite_master where type='table' and name='bracket_reviews'").fetchone()):
            with db:
                db.execute("insert or ignore into controls values('prospective_bracket_start',?)",(str(at),))
                db.execute("""create table if not exists bracket_reviews(arm text,signal text,checked_ms integer,
                    result text,primary key(arm,signal))""")
        start=int(db.execute("select value from controls where key='prospective_bracket_start'").fetchone()[0])
        pending=[r for r in src.execute("""select id,arm,symbol,features,ms,seal from signals where
            market='crypto' and reason='natural' and seal>=? and seal<=? and ms>=? order by seal""",
            (start,at,max(start,at-180000))) if CRYPTO.get(r["arm"])==r["symbol"]
            and not db.execute("select 1 from controls where key=?",(flag_for(r["arm"]),)).fetchone()
            and not db.execute("select 1 from bracket_reviews where arm=? and signal=?",(r["arm"],r["id"])).fetchone()]
        if not pending:return
        verify_worker(at)
        if not mt.initialize():raise RuntimeError("qualification MT5 unavailable")
        try:
            day=datetime.now(UTC).date().isoformat()
            reports=reconcile_demo(db,mt);proof=protection_history(reports)
            for r in pending:
                with db:
                    db.execute("begin immediate")
                    if (db.execute("select 1 from controls where key=?",(flag_for(r["arm"]),)).fetchone()
                            or db.execute("select 1 from bracket_reviews where arm=? and signal=?",(r["arm"],r["id"])).fetchone()):
                        continue
                    auth=authority(db,mt);demo.check_loss_latches(db,day)
                    if not capital.config(db) or capital.LIMITS["per_trade"]!=.005 or db.execute(
                            "select 1 from controls where key in ('stop','flatten','drawdown')").fetchone():return
                    from evolution.demo_live import _reconcile
                    reports=_reconcile(db,mt,auth)
                    if any(p["state"] not in ("OPEN","CLOSED","REJECTED") for p in reports):return
                    if time.time_ns()//1000000>=r["ms"]+180000:continue
                    result=verify(db,src,mt.account_info(),reports,day,r["symbol"],r["arm"],proof.get(r["symbol"]),json.loads(r["features"]))
                    stamp=time.time_ns()//1000000
                    if result["passed"] and stamp<r["ms"]+180000:
                        db.execute("insert or ignore into controls values(?,?)",(flag_for(r["arm"]),str(stamp)))
                    db.execute("insert or ignore into bracket_reviews values(?,?,?,?)",(r["arm"],r["id"],stamp,json.dumps(result)))
        finally:mt.shutdown()
