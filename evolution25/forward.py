"""Forward-only comparison, backed by sealed paths and the read-only demo ledger."""
from contextlib import closing
import json
import math

from evolution24.memory import B1, CORE, NASDAQ, ROOT, TOKYO, obj
from evolution22.status import readonly
from evolution.demo_live import PILOT, TOKYO as DEMO_TOKYO, authority
from specialist_lab import observer as obs
from strategy_lab.portfolio import GROUPS
from .sizing import lot_down, guardian, risk_rate
from .opportunities import OUT


def signal_id(r):
    if r["strategy"]==B1:
        return f"demo:evolution-b1-ne-v1:{r['symbol']}:{r['signal_ms']}"
    candidate=PILOT if r["strategy"]==NASDAQ else DEMO_TOKYO
    return f"demo:{candidate}:{r['signal_ms']}"


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS forward_orders(book TEXT,id TEXT,signal TEXT,symbol TEXT, arm TEXT,
      decision_ms INTEGER,state TEXT,reason TEXT,lot REAL,risk REAL,margin REAL,
      mark REAL DEFAULT 0,net REAL DEFAULT 0,cost REAL DEFAULT 0,exit_ms INTEGER,
      PRIMARY KEY(book,id));
    CREATE TABLE IF NOT EXISTS forward_marks(book TEXT,ms INTEGER,equity REAL,balance REAL,
      PRIMARY KEY(book,ms));
    """)


def limits(db,book,initial,now):
    rows=db.execute("select * from forward_orders where book=?",(book,)).fetchall()
    opened=[r for r in rows if r["state"]=="OPEN"]
    closed=sorted((r for r in rows if r["state"]=="CLOSED"),key=lambda r:r["exit_ms"])
    balance=initial+sum(r["net"] for r in closed)
    equity=balance+sum(r["mark"] for r in opened)
    day=now//86400000*86400000
    peak=db.execute("select max(equity) from forward_marks where book=?",(book,)).fetchone()[0]
    prior=db.execute("select equity from forward_marks where book=? and ms<? order by ms desc limit 1",(book,day)).fetchone()
    return opened,closed,balance,equity,max(initial,peak or initial,equity),prior[0] if prior else initial


def admission(r,book,mt,mem,acct,now):
    opened,closed,balance,equity,peak,opening=acct
    f=obj(r["features"]);meta=obj(r["entry_meta"]);arm=r["strategy"];symbol=r["symbol"]
    reason=r["technical"];side=f.get("side")
    if arm==B1:
        source=mem.execute("select ticket,reason from opportunities where id=?",(signal_id(r),)).fetchone()
        if not source:raise ValueError("missing_demo_technical_signal")
        ticket=obj(source["ticket"])
        if ticket.get("status") not in ("candidate","accepted"):raise ValueError(ticket.get("reason") or "technical_veto")
    elif reason not in ("ACCEPT","eligible") or f.get("accepted") is False:raise ValueError("technical_veto")
    if not r["sealed_ms"]<=r["entry_ms"]<=now<r["signal_ms"]+180000:raise ValueError("missed_window")
    if any(p["symbol"]==symbol for p in opened):raise ValueError("symbol_occupied")
    spec=mt.symbol_info(symbol)
    if not spec:raise ValueError("contract_unavailable")
    action=mt.ORDER_TYPE_BUY if side==1 else mt.ORDER_TYPE_SELL
    loss=mt.order_calc_profit(action,symbol,spec.volume_min,r["entry_price"],r["stop"])
    if loss is None or loss>=0:raise ValueError("stop_value_unknown")
    used=sum(p["risk"]+max(0,p["mark"]) for p in opened)
    group=sum(p["risk"]+max(0,p["mark"]) for p in opened if GROUPS[p["symbol"]]==GROUPS[symbol])
    if book=="A" and GROUPS[symbol]=="metals":group=0.
    streak=2 if len(closed)>=2 and all(p["net"]<0 for p in closed[-2:]) else 0
    if book=="D":
        from evolution24.models import predict_entry
        forecast=predict_entry(dict(f,decision_ms=r["sealed_ms"]))
        vol=f.get("volatility_r")
        if vol is None:
            distance=abs(r["entry_price"]-r["stop"])
            atr=f.get("atr") or (f.get("stop_distance",0)/1.25 if arm!=B1 else None)
            vol=atr/distance if atr and distance else None
        rate=risk_rate(arm,f.get("quality"),vol,forecast.get("context_expected_net_r"),
            forecast.get("uncertainty_r"),used/(.015*equity),forecast.get("eligible"))
        unit=meta["risk"];minimum=spec.volume_min;aggregate=.015
    else:
        rate=.0025 if arm==B1 else .001
        if arm==B1:
            cost=mem.execute("""select max((json_extract(details,'$.spread')+json_extract(details,'$.fee')+
                abs(json_extract(details,'$.slip'))+max(0,-json_extract(details,'$.swap')))/json_extract(ticket,'$.volume'))
                from opportunities join outcomes using(id) where origin='historical' and symbol=?""",(symbol,)).fetchone()[0]
            if balance*.005 < .02 * (-loss/spec.volume_min):raise ValueError("legacy_geometry_floor")
        else:cost=obj(r["cost"]).get("expected_cost_unit")
        if not cost or cost<=0:raise ValueError("cost_unavailable")
        unit=-loss/spec.volume_min+cost;minimum=max(.02,spec.volume_min);aggregate=.0075
    if book=="A" and GROUPS[symbol]=="metals":
        budget=min(equity*rate*(.75 if streak>=2 else 1.),equity*aggregate-used,
                   equity-opening*.985-used,equity-peak*.94-used)
        if budget<=0:raise ValueError("risk_guardian_halt")
    else:
        budget=guardian(equity,opening,peak,used,group,streak,rate,aggregate)
    lot=lot_down(budget,unit,spec.volume_min,spec.volume_max,spec.volume_step)
    if lot<minimum:raise ValueError("minimum_lot")
    margin=mt.order_calc_margin(action,symbol,lot,r["entry_price"])
    if margin is None or not 0<margin<=equity-sum(p["margin"] for p in opened):raise ValueError("margin")
    return lot,unit*lot,margin


def virtual(db,mt,mem,book,deploy,now):
    initial=deploy["initial"]
    for p in db.execute("select * from forward_orders where book=? and state='OPEN'",(book,)).fetchall():
        r=db.execute("select * from paths where id=?",(p["id"],)).fetchone()
        if r["state"]=="MATURE":
            out=obj(r["outcome"])
            db.execute("update forward_orders set state='CLOSED',mark=0,net=?,cost=?,exit_ms=? where book=? and id=?",
                (p["lot"]*out["net"],p["lot"]*(out["gross"]-out["net"]),r["exit_ms"],book,p["id"]))
        else:
            q=mt.symbol_info_tick(p["symbol"]);meta=obj(r["entry_meta"])
            if q and r["entry_ms"]<=q.time_msc<=now and now-q.time_msc<180000:
                side=meta["side"]
                pnl=mt.order_calc_profit(mt.ORDER_TYPE_BUY if side==1 else mt.ORDER_TYPE_SELL,p["symbol"],p["lot"],
                                         r["entry_price"],q.bid if side==1 else q.ask)
                if pnl is not None:db.execute("update forward_orders set mark=? where book=? and id=?",
                    (pnl-p["lot"]*meta["fee"],book,p["id"]))
    for r in db.execute("""select o.*,p.* from opportunities o join paths p using(id)
        where signal_ms>=? and not exists(select 1 from forward_orders v where v.book=? and v.id=o.id)
        order by sealed_ms,id""",(deploy["activated_ms"],book)):
        if r["strategy"] not in CORE:continue
        if r["state"]=="PENDING" and now<r["signal_ms"]+180000:continue
        lot=risk=margin=0.
        try:
            if not r["entry_ms"]:raise ValueError("unpriced")
            _,_,_,eq,peak,opening=limits(db,book,initial,now)
            halt=db.execute("""select 1 from forward_marks where book=? and
                (equity<=? or (ms>=? and equity<=?)) limit 1""",
                (book,0,now//86400000*86400000,opening*.985)).fetchone()
            dd=db.execute("""select 1 from (select equity,max(equity) over(order by ms) as peak
                from forward_marks where book=?) where equity<=.94*max(?,peak) limit 1""",(book,initial)).fetchone()
            if halt or dd:raise ValueError("loss_halt")
            lot,risk,margin=admission(r,book,mt,mem,limits(db,book,initial,now),now)
            state,reason="OPEN","admitted"
        except ValueError as exc:state,reason="REJECTED",str(exc)
        db.execute("""insert into forward_orders(book,id,signal,symbol,arm,decision_ms,state,reason,lot,risk,margin)
            values(?,?,?,?,?,?,?,?,?,?,?)""",(book,r["id"],signal_id(r),r["symbol"],r["strategy"],now,state,reason,lot,risk,margin))
    opened,closed,balance,equity,*_=limits(db,book,initial,now)
    return dict(balance=balance,equity=equity,wins=sum(r["net"]>0 for r in closed),losses=sum(r["net"]<0 for r in closed),
        exposure=sum(p["risk"] for p in opened),cost=sum(p["cost"] for p in closed),
        admitted=len(opened)+len(closed),rejected=db.execute("select count(*) from forward_orders where book=? and state='REJECTED'",(book,)).fetchone()[0])


def demo(ledger,mem,deploy,mt):
    rows=[dict(r) for r in ledger.execute("select * from intents where attempted_ms>=?",(deploy["activated_ms"],))]
    reports=[obj(r["report"]) for r in rows]
    reports=[r for r in reports if not r.get("signal","").startswith("demo:crypto:")]
    filled=[r for r in reports if r.get("entry_deals")]
    closed=[r for r in filled if r["state"]=="CLOSED"]
    balance=deploy["initial"]+sum(r["diagnostics"]["realized_net"] for r in closed)
    first=min(filled,key=lambda r:r["entry_time_ms"]) if filled else None
    audit=None
    if first:
        ticket=first["packet"];d=first["diagnostics"]
        memory=mem.execute("select decision from opportunities where id=?",(first["signal"],)).fetchone()
        outcome=mem.execute("select diagnostic from outcomes where id=?",(first["signal"],)).fetchone()
        audit=dict(signal=first["signal"],state=first["state"],lots=first["volume"],contract_lot=ticket["volume"],
             sl=ticket["stop_loss"],tp=ticket["take_profit"],risk=ticket["risk"],margin=ticket["margin"],
             requested=ticket["requested_price"],fill=d["executed_price"],deals=first["entry_deals"],
             memory=memory[0] if memory else None,diagnosis=obj(outcome[0]) if outcome else None)
        spec=mt.symbol_info(first["symbol"])
        action=mt.ORDER_TYPE_BUY if ticket["side"]=="BUY" else mt.ORDER_TYPE_SELL
        volume=first["volume"]
        stop_pl=mt.order_calc_profit(action,first["symbol"],volume,ticket["requested_price"],ticket["stop_loss"])
        margin=mt.order_calc_margin(action,first["symbol"],volume,ticket["requested_price"])
        audit.update(contract_observed_ms=obs.now(),contract_min=spec.volume_min if spec else None,
            step=spec.volume_step if spec else None,contract_valid=bool(spec and
                spec.volume_min<=volume<=spec.volume_max and
                abs((volume-spec.volume_min)/spec.volume_step-round((volume-spec.volume_min)/spec.volume_step))<1e-7),
            complete_fill=math.isclose(volume,ticket["volume"]),observed_margin=margin,
            observed_stop_loss_usd=-stop_pl if stop_pl is not None else None,
            close_deals=first.get("exit_deals"),diagnostics=d)
    decisions=mem.execute("""select ticket,features from opportunities where origin='demo' and decision='rejected'
                 and id not like 'demo:crypto:%' and decision_ms>=?""",(deploy["activated_ms"],))
    rejected=sum(obj(r["features"]).get("side") in (-1,1) for r in decisions)
    return dict(balance=balance,equity=deploy["initial"]+sum(r.get("attributed_net",0) for r in reports),
        wins=sum(r["diagnostics"]["realized_net"]>0 for r in closed),losses=sum(r["diagnostics"]["realized_net"]<0 for r in closed),
        admitted=len(filled),rejected=rejected,exposure=sum(r["packet"]["risk"] for r in filled if r["state"]!="CLOSED"),
        broker_commission_and_swap=sum(-(r["diagnostics"].get("commission") or 0)-(r["diagnostics"].get("swap") or 0) for r in filled),
        first_fill=audit),{r["signal"] for r in filled}


def update(db):
    import MetaTrader5 as mt
    deploy=json.loads((OUT/"deployment.json").read_text())
    now=obs.now()
    initialize(db)
    if not mt.initialize(timeout=3000):raise RuntimeError("MT5 no disponible")
    try:
        with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as ledger,closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem,db:
            authority(ledger,mt,execution=False)
            b,signals=demo(ledger,mem,deploy,mt)
            books={"B":b}
            for book in ("A","D"):
                books[book]=virtual(db,mt,mem,book,deploy,now)
                accepted={r[0] for r in db.execute("select signal from forward_orders where book=? and state!='REJECTED'",(book,))}
                books[book].update(only_virtual=len(accepted-signals),only_demo=len(signals-accepted))
            for book,v in books.items():
                db.execute("insert or ignore into forward_marks values(?,?,?,?)",(book,now,v["equity"],v["balance"]))
                for col in ("equity","balance"):
                    peaks=db.execute(f"""select max(1-{col}/max(?,peak)) from (select {col},
                       max({col}) over(order by ms) as peak from forward_marks where book=?)""",(deploy["initial"],book)).fetchone()[0]
                    v["dd_"+col+"_pct"]=100*peaks
                v.update(initial=deploy["initial"],net=v["balance"]-deploy["initial"],delta_vs_b=v["balance"]-b["balance"],
                    trades_per_calendar_day=v["admitted"]/max(1,(now-deploy["activated_ms"])/86400000))
        from .candidates import review
        with db:
            candidates=review(db,now)
        obs.publish(OUT/"forward.json",dict(ms=now,epoch_ms=deploy["activated_ms"],books=books,candidates=candidates,
            learning=learning(db),last_decisions=[dict(r) for r in db.execute(
            "select book,symbol,arm,state,reason,lot,net,cost from forward_orders order by decision_ms desc limit 30")]))
    finally:mt.shutdown()


def learning(db):
    totals=dict(paired=0,protected_winners_r=0.,sacrificed_winners_r=0.,avoided_loss_r=0.,
                introduced_loss_r=0.,incremental_r=0.,unpriced=0)
    for r in db.execute('select prediction,result from alternative_labels join opportunities using(id)'):
        pred=obj(r['prediction']);lab=obj(r['result']);base=lab['reference_net_r']
        action=pred['action'];context=pred.get('context_ai',{}).get('action')
        if context=='REJECT':action='REJECT'
        if action=='REDUCE_RISK' or context=='REDUCE_RISK':alt=.5*base
        else:alt=lab.get('entry',{}).get(action)
        if isinstance(alt,dict):alt=alt.get('net_r')
        if alt is None:totals['unpriced']+=1;continue
        totals['paired']+=1;totals['incremental_r']+=alt-base
        totals['protected_winners_r']+=max(0,max(0,alt)-max(0,base))
        totals['sacrificed_winners_r']+=max(0,max(0,base)-max(0,alt))
        totals['avoided_loss_r']+=max(0,min(0,alt)-min(0,base))
        totals['introduced_loss_r']+=max(0,min(0,base)-min(0,alt))
    exit_pairs=[]
    for r in db.execute("select l.result,l.id from alternative_labels l"):
        lab=obj(r["result"])
        for cp in lab.get("profit25",[]):
            values=cp["values"]
            record=db.execute("select prediction from exit_predictions where id=? and sealed_ms=? and json_extract(prediction,'$.action')!='SKIPPED' limit 1",
                (r["id"],cp["sealed_ms"])).fetchone()
            if not record:continue
            vote=obj(record[0])
            if vote["action"] in values and "HOLD" in values:
                exit_pairs.append(dict(id=r["id"],action=vote["action"],delta_r=values[vote["action"]]-values["HOLD"],
                                       uncertainty_r=vote.get("uncertainty_r"),level_ms=cp["sealed_ms"]))
                break
    fits=[dict(r) for r in db.execute('select version,trained_ms,n from fits order by trained_ms desc limit 10')]
    return dict(entry_context=totals,exit_pairs=exit_pairs,fits=fits)
