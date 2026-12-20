"""Read-only audit of natural demo fills and reconciled closes for the watchdog."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile

from evolution.demo import MAGIC

ROOT = Path(__file__).resolve().parents[1]


def read_db(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")
    return db


def unpack(value):
    return json.loads(value or "{}") or {}


def near(a, b, tol=1e-7):
    return a is not None and b is not None and math.isclose(a, b, abs_tol=tol, rel_tol=1e-10)


def pinned(mt, login):
    a = mt.account_info()
    return bool(login and a and str(a.login) == str(login) and a.server == "Deriv-Demo"
                and a.trade_mode == mt.ACCOUNT_TRADE_MODE_DEMO and a.currency == "USD")


def broker_evidence(mt, login, row, packet, report):
    if not pinned(mt, login):
        raise ValueError("cuenta demo USD distinta al pin o desconectada")
    start = datetime.fromtimestamp(report["entry_time_ms"]/1000, timezone.utc) - timedelta(minutes=1)
    recent = mt.history_deals_get(start, start + timedelta(minutes=2))
    if recent is None:
        raise ValueError("historial de entrada inaccesible")
    entry_ids = set(report["entry_deals"])
    seeds = [d for d in recent if d.ticket in entry_ids and d.entry == mt.DEAL_ENTRY_IN
             and d.symbol == row["symbol"] and d.magic == MAGIC
             and (d.order == row["order_ticket"] or d.comment == row["token"] or d.ticket == row["deal_ticket"])]
    if not seeds:
        raise ValueError("entrada sin coincidencia de ticket, símbolo e identidad del ejecutor")
    position_ids = {d.position_id for d in seeds}
    fills = []
    for pid in sorted(position_ids):
        records = mt.history_deals_get(position=pid)
        if records is None:
            raise ValueError("historial de posición inaccesible")
        fills.extend(d for d in records if d.position_id == pid and d.symbol == row["symbol"])
    fills.sort(key=lambda d: (d.time_msc, d.ticket))
    entries = [d for d in fills if d.entry == mt.DEAL_ENTRY_IN]
    exits = [d for d in fills if d.entry in (mt.DEAL_ENTRY_OUT, mt.DEAL_ENTRY_OUT_BY)]
    if ({d.ticket for d in entries} != entry_ids or {d.ticket for d in exits} != set(report["exit_deals"])
            or len(entries) + len(exits) != len(fills) or len({d.ticket for d in fills}) != len(fills)
            or any(d.magic != MAGIC or d.type != (mt.DEAL_TYPE_BUY if packet["side"] == "BUY" else mt.DEAL_TYPE_SELL)
                   for d in entries)):
        raise ValueError("deals de posición y reconciliador discrepan")
    volume = sum(d.volume for d in entries)
    if volume <= 0 or not near(volume, report["volume"]) or volume > packet["volume"] + 1e-8:
        raise ValueError("volumen de entrada discrepante")
    price = sum(d.price*d.volume for d in entries)/volume
    if not near(price, report["diagnostics"]["executed_price"]):
        raise ValueError("precio de ejecución discrepante")
    protections = []
    for ticket in sorted({d.order for d in entries}):
        orders = mt.history_orders_get(ticket=ticket)
        if not orders or len(orders) != 1 or orders[0].ticket != ticket:
            raise ValueError("orden de entrada inaccesible")
        order = orders[0]
        protections.append(dict(order=ticket, sl=order.sl, tp=order.tp,
                                received_ms=getattr(order,"time_setup_msc",None),done_ms=getattr(order,"time_done_msc",None),
                                matches=near(order.sl, packet["stop_loss"]) and near(order.tp, packet["take_profit"])))
    if not pinned(mt, login):
        raise ValueError("cuenta cambió durante la lectura")
    fields = ("ticket", "order", "position_id", "entry", "type", "time_msc", "volume", "price",
              "profit", "commission", "fee", "swap", "reason")
    evidence = dict(server="Deriv-Demo", currency="USD", pin_matches=True, positions=sorted(position_ids),
                    protections=protections, deals=[{k:getattr(d,k) for k in fields} for d in fills],
                    fill_price=price, volume=volume)
    if report["state"] == "CLOSED":
        if not exits or not near(volume, sum(d.volume for d in exits)):
            raise ValueError("cierre incompleto según volumen de deals")
        gross, commission, fee, swap = [math.fsum(getattr(d,k) for d in fills)
                                        for k in ("profit", "commission", "fee", "swap")]
        net = math.fsum([gross, commission, fee, swap])
        exit_price = sum(d.volume*d.price for d in exits)/volume
        if not near(exit_price,report.get("exit_price")):
            raise ValueError("precio de cierre discrepante")
        evidence["pnl_usd"] = dict(gross=gross, commission=commission, fee=fee, swap=swap, net=net,
                                    source="MT5 history_deals_get(position), sumas firmadas",
                                    reconciled=near(net, report["diagnostics"].get("realized_net"), 0.005))
    return evidence


def read_memory(root, signal):
    with closing(read_db(root/"evolution/results/memory.sqlite3")) as db:
        row = db.execute("""SELECT o.strategy,o.decision_ms,o.features,o.ticket,z.details,z.diagnostic
            FROM opportunities o LEFT JOIN outcomes z USING(id) WHERE o.id=? AND o.origin='demo'""",(signal,)).fetchone()
    with closing(read_db(root/"evolution23/results/experience.sqlite3")) as db:
        index = db.execute("""SELECT origin,state,seal_hash,outcome,diagnosis FROM experiences
                              WHERE source='evolution' AND id=?""",(signal,)).fetchone()
    return dict(row) if row else {}, dict(index) if index else {}


def audit_one(root, row, report, mt, pin, broker_problem):
    signal = row["signal"]
    alerts = []
    packet, d = unpack(row["packet"]), report["diagnostics"]
    evidence = None
    try:
        if broker_problem:
            raise ValueError(broker_problem)
        evidence = broker_evidence(mt, pin, row, packet, report)
        if not all(p["matches"] for p in evidence["protections"]):
            alerts.append("SL/TP discrepan en orden del broker")
        if evidence.get("pnl_usd", {}).get("reconciled") is False:
            alerts.append("neto del broker discrepa del reconciliador")
    except (ValueError, KeyError, TypeError, RuntimeError, OSError) as exc:
        alerts.append(str(exc))
    try:
        memory, index = read_memory(root,signal)
    except (OSError, sqlite3.Error) as exc:
        memory, index = {}, {}
        alerts.append("memoria inaccesible: "+str(exc))
    features, ticket = unpack(memory.get("features")), unpack(memory.get("ticket"))
    outcome, diagnostic = unpack(memory.get("details")), unpack(memory.get("diagnostic"))
    common = unpack(index.get("outcome"))
    broker_memory = ticket.get("broker") or {}
    closed = report["state"] == "CLOSED"
    expected_deals = set(report["entry_deals"])
    if signal.startswith("FOUR:"):
        from .four_comparison import valid_packet
        valid=valid_packet(row,packet) and memory.get("strategy")==row["candidate"]
    else:
        valid=(packet.get("source")=="demo" and packet.get("magic")==MAGIC and
               packet.get("candidate")==row["candidate"] and packet.get("symbol")==row["symbol"])
    if not valid:
        alerts.append("origen o identidad del paquete discrepante")
    if not memory or set(broker_memory.get("entry_deals", [])) != expected_deals:
        alerts.append("entrada pendiente de reconciliación en memoria demo")
    elif (broker_memory.get("state") != report["state"] or
          set(broker_memory.get("exit_deals", [])) != set(report["exit_deals"])):
        alerts.append("seguimiento pendiente de reconciliación en memoria demo")
    if (index.get("origin") != "mt5_demo_fill" or index.get("state") != report["state"]
            or set((common.get("broker_report") or {}).get("entry_deals", [])) != expected_deals):
        alerts.append("índice de memoria pendiente de reconciliación")
    if closed and (not outcome or not near(outcome.get("net"),d.get("realized_net"),0.005)
                   or not near(common.get("net"),d.get("realized_net"),0.005)
                   or set((common.get("broker_report") or {}).get("exit_deals", [])) != set(report["exit_deals"])):
        alerts.append("neto pendiente de reconciliación en memoria")
    if report["state"] not in ("OPEN", "CLOSED"):
        alerts.append("estado del reconciliador "+report["state"])
    price = d.get("executed_price")
    sl, tp = packet.get("stop_loss"), packet.get("take_profit")
    if not (packet.get("risk",0)>0 and price and sl and tp and
            (sl < price < tp if packet["side"]=="BUY" else tp < price < sl)):
        alerts.append("riesgo o geometría de protección inválidos")
    result = dict(signal=signal, strategy=memory.get("strategy"), candidate=row["candidate"], symbol=row["symbol"], state=report["state"],
                  entry_ms=report["entry_time_ms"], side=packet["side"], requested_volume=packet["volume"],
                  filled_volume=report["volume"], planned_risk_usd=packet["risk"], sl=sl, tp=tp,
                  requested_price=packet["requested_price"], executed_price=price,
                  broker=evidence, memory=dict(demo_record=bool(memory), demo_outcome=bool(outcome),
                  indexed_origin=index.get("origin"), indexed_state=index.get("state"), seal_hash=index.get("seal_hash")),
                  tracking=dict(entry_deals=report["entry_deals"], exit_deals=report["exit_deals"],
                      positions=report.get("positions"), mfe_sampled_usd=report.get("sampled_mfe_usd"),
                      mae_sampled_usd=report.get("sampled_mae_usd"), unrealized_usd=report.get("unrealized_net")),
                  alerts=alerts)
    if closed:
        result.update(exit_ms=report["exit_time_ms"], exit_price=report.get("exit_price"),
                      exit_reasons=report.get("exit_reasons"), pnl_usd=(evidence or {}).get("pnl_usd"),
                      costs=dict(entry_spread_usd=d.get("spread_cost_usd"), entry_slippage_usd=d.get("slippage_cost_usd"),
                                 entry_quality="estimaciones a la cotización de decisión; incorporadas en precios",
                                 exit_spread_slippage="sin medición", direct_charges="deals MT5, importes firmados"),
                      macro=dict(known_before=features.get("macro_observations"), calendar_before=features.get("events"),
                                 releases_observed=outcome.get("observed_events"), verified_overlap=outcome.get("verified_event_overlap")),
                      regime=dict(entry=features.get("regime"), exit=outcome.get("exit_regime")),
                      diagnosis=dict(demo=diagnostic, common=unpack(index.get("diagnosis"))),
                      hypotheses=diagnostic.get("hypotheses", []), expected_net_usd=d.get("expected_net"))
    return result


def save_result(path, payload):
    encoded = (json.dumps(payload,indent=2,ensure_ascii=False,allow_nan=False)+"\n").encode("utf8")
    if path.exists() and path.read_bytes() == encoded:
        return
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp = Path(f.name)
        f.write(encoded)
    try:
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def run(root=ROOT, mt=None):
    root = Path(root)
    result = dict(status="ESPERANDO", alerts=[], first_entry=None, closures=[], open_signals=[])
    with closing(read_db(root/"evolution/runtime/demo-live.sqlite3")) as db:
        auth = db.execute("SELECT login FROM authority WHERE id=1").fetchone()
        rows = list(db.execute("SELECT * FROM intents ORDER BY attempted_ms,signal"))
        grant=None
        rejections={}
        if db.execute("select 1 from sqlite_master where type='table' and name='controls'").fetchone():
            for k,v in db.execute("select key,value from controls where key='four_demo_authority' or key glob 'four_reject:FOUR:*'"):
                if k=="four_demo_authority":grant=json.loads(v)
                else:rejections[k.removeprefix("four_reject:")]=json.loads(v)
    receipts={}
    pending = []
    result["transport"]=[]
    for row in rows:
        report = unpack(row["report"])
        if report.get("entry_deals"):
            pending.append((row,report))
        elif row["state"] != "REJECTED":
            result["alerts"].append(f"{row['signal']}: intención pendiente de deals confirmados")
    problem = None
    owns_connection = False
    if pending and mt is None:
        try:
            import MetaTrader5 as mt
            if mt.terminal_info() is None:
                owns_connection = mt.initialize(timeout=5000)
                if not owns_connection:
                    problem = "terminal MT5 inaccesible"
        except (ImportError, RuntimeError, OSError) as exc:
            problem = str(exc)
    try:
        for row, report in sorted(pending,key=lambda p:(p[1]["entry_time_ms"],p[0]["signal"])):
            audit = audit_one(root,row,report,mt,auth["login"] if auth else None,problem)
            if row["signal"].startswith("FOUR:"):receipts[row["signal"]]=audit.get("broker")
            packet=unpack(row["packet"])
            result["transport"].append(dict(signal=row["signal"],order=row["order_ticket"],
                intent_ms=row["attempted_ms"],guard_ms=(packet.get("send_quote") or {}).get("received_ms"),
                clock=packet.get("transport_clock"),roundtrip_ms=dict(row).get("latency_ms"),fill_ms=report["entry_time_ms"],
                orders=(audit.get("broker") or {}).get("protections",[])))
            if result["first_entry"] is None:
                result["first_entry"] = audit
                first = root/"evolution23/results/fill_audits/first_entry.json"
                if not audit["alerts"] and not first.exists():
                    save_result(first,audit)
            if report["state"] == "CLOSED":
                result["closures"].append(audit)
                if not audit["alerts"]:
                    key = hashlib.sha256(row["signal"].encode()).hexdigest()
                    save_result(root/f"evolution23/results/fill_audits/close_{key}.json",audit)
            else:
                result["open_signals"].append(row["signal"])
            result["alerts"].extend(f"{row['signal']}: {a}" for a in audit["alerts"])
    finally:
        if owns_connection:
            mt.shutdown()
    if grant:
        from .four_comparison import reconcile
        comparison=reconcile(root/"evolution23/results",grant,rows,receipts,rejections)
        result["four_comparison"]=comparison
        result["alerts"].extend(comparison["issues"])
    if result["alerts"]:
        result["status"] = "REVISAR"
    elif pending:
        result["status"] = "SEGUIMIENTO" if result["open_signals"] else "CERRADO"
    result["closures"].sort(key=lambda x:(x["exit_ms"],x["signal"]))
    save_result(root/"evolution23/results/fill_audit.json",result)
    return result


if __name__ == "__main__":
    print(json.dumps(run(),ensure_ascii=False,indent=2))
