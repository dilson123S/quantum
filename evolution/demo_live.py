"""Deriv-Demo management and historical reconciliation. Entries retired."""
import argparse
from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
import math
import sqlite3
import time

from . import demo, capital

LIVE_DB = demo.ROOT / "runtime/demo-live.sqlite3"


def require_active_strategy():
    # Deliberately independent of SQLite and historical authorization records.
    raise ValueError("strategies_retired_management_only")


def open_live(path=LIVE_DB):
    db = demo.open_state(path)
    # Reports hold a chronological read snapshot while the executor commits fills and equity.
    if db.execute("pragma journal_mode").fetchone()[0]=="delete":
        db.execute("pragma journal_mode=WAL")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS intents(
            signal TEXT PRIMARY KEY, token TEXT UNIQUE, candidate TEXT, symbol TEXT,
            state TEXT, packet TEXT, order_ticket INTEGER DEFAULT 0, deal_ticket INTEGER DEFAULT 0,
            latency_ms REAL, rejection TEXT, attempted_ms INTEGER, close_state TEXT, report TEXT);
        CREATE TABLE IF NOT EXISTS capital_candidates(signal TEXT PRIMARY KEY,arm TEXT,bar_ms INTEGER,seal_ms INTEGER,plan TEXT);
        CREATE TABLE IF NOT EXISTS authority(
            id INTEGER PRIMARY KEY CHECK(id=1), login TEXT, candidate TEXT, since TEXT);
        CREATE TABLE IF NOT EXISTS reductions(
            signal TEXT PRIMARY KEY, action TEXT, volume_before REAL, receipt INTEGER, state TEXT);
        CREATE TABLE IF NOT EXISTS k2_exit_deals(
            ticket INTEGER PRIMARY KEY, signal TEXT NOT NULL, position_id INTEGER NOT NULL,
            time_msc INTEGER NOT NULL, reason INTEGER NOT NULL, comment TEXT NOT NULL);
    """)
    return db


PILOT="evolution13-mean_reversion-M30-US-Tech-100"
TOKYO="evolution21-volatility_expansion-M15-USDJPY-Tokyo"
FLAGS={PILOT:"nasdaq_m30_demo",TOKYO:"tokyo_m15_demo"}

# Historical identifiers remain available to decode tickets and audit reports only.
from pathlib import Path
CRYPTO_PRIORITY=json.loads(Path(__file__).with_name("crypto_specialists.json").read_text())
CRYPTO={arm:symbol for symbol,arms in CRYPTO_PRIORITY.items() for arm in arms}

def crypto_window(arm):
    return int(arm.rsplit("/M",1)[1])*60000

def effective_epoch(db,symbol,arm):
    return None  # archived


FLAGS.update({arm:"crypto_demo_"+symbol for arm,symbol in CRYPTO.items()})

def crypto_epoch(db,symbol):
    row=db.execute("SELECT value FROM controls WHERE key=?",("crypto_since_"+symbol,)).fetchone()
    return int(row[0]) if row else None

def pilot_enabled(db,auth,candidate=PILOT):
    return False


def authority(db, mt, candidate=None, *, execution=True):
    row = db.execute("SELECT * FROM authority WHERE id=1").fetchone()
    if not row:
        raise ValueError("operator_authorization_required")
    account = mt.account_info()
    reasons = demo.account_checks(mt, account, mt.terminal_info(), row["login"])
    if not execution:
        reasons = [r for r in reasons if r not in ("terminal_execution_disabled","account_execution_disabled")]
    if reasons:
        raise ValueError(",".join(reasons))
    if candidate is not None and candidate != row["candidate"] and not (candidate in FLAGS and pilot_enabled(db,row,candidate)):
        raise ValueError("candidate_not_authorized")
    if account.margin_mode != mt.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING:
        raise ValueError("hedging_account_required_for_ticket_isolation")
    return row


def filling(mt, symbol):
    spec = mt.symbol_info(symbol)
    if spec and spec.filling_mode & 1:
        return mt.ORDER_FILLING_FOK
    if spec and spec.filling_mode & 2:
        return mt.ORDER_FILLING_IOC
    raise ValueError("broker_filling_mode_unverified")


def protection_check(packet, positions, previous):
    if not positions:
        return previous
    side = 1 if packet.get("side") == "BUY" else -1
    base = packet["stop_loss"]
    tight = previous.get("tightest", base)
    result = dict(tightest=tight, changed=previous.get("changed", False), status="original")
    for pos in positions:
        if not all(math.isfinite(x) and x > 0 for x in (pos.sl, pos.tp)):
            return dict(result, status="missing", changed=True)
        if side*(pos.sl-tight)<0 and not math.isclose(pos.sl,tight):
            return dict(result,status="increased_risk",observed=pos.sl,changed=True)
        if not math.isclose(pos.tp,packet["take_profit"]):
            return dict(result,status="target_changed",observed_tp=pos.tp,changed=True)
        if side*(pos.tp-pos.sl)<=0:
            return dict(result,status="invalid",changed=True)
        if side*(pos.sl-base)>0:
            result.update(status="reduced_risk",changed=True,tightest=pos.sl)
    return result


def book_gold_receipts(db, mt, orders, strict):
    """Attach only broker orders traceable to a previously sealed capital reservation."""
    for order in orders:
        if order.magic!=capital.GOLD_MAGIC or order.symbol!="XAUUSD" or not order.comment.startswith("GD"):
            continue
        row=db.execute("""select signal,packet from plans where signal glob 'gold-D:*'
            and json_extract(packet,'$.token')=?""",(order.comment,)).fetchone()
        if not row:
            continue
        signal, encoded=row
        packet=json.loads(encoded)
        side=mt.ORDER_TYPE_BUY if packet["side"]=="BUY" else mt.ORDER_TYPE_SELL
        # Only market requests have this reserve. Pending market remainders retain full risk.
        if (not packet["reserved_ms"]<=order.time_setup_msc<packet["expires_ms"]
                or order.type!=side or not math.isclose(order.volume_initial,packet["volume"])
                or not math.isclose(order.sl,packet["stop_loss"]) or not math.isclose(order.tp,packet["take_profit"])):
            if strict:
                raise ValueError("gold_order_reservation_mismatch")
            continue
        prior=db.execute("select order_ticket from intents where signal=?",(signal,)).fetchone()
        if prior and prior[0]!=order.ticket:
            if strict:
                raise ValueError("duplicate_gold_broker_order")
            continue
        db.execute("""insert or ignore into intents(signal,token,candidate,symbol,state,packet,order_ticket,attempted_ms)
            values(?,?,'gold-D','XAUUSD','ACKNOWLEDGED',?,?,?)""",
            (signal,order.comment,encoded,order.ticket,order.time_setup_msc))


def close_reason(reasons, audit=None):
    if reasons & {0,1,2}:
        return "manual"
    if reasons=={4}:
        return "broker_SL"
    if reasons=={5}:
        return "broker_TP"
    if reasons=={3} and audit:
        return audit.get("basis") or "unclassified"
    return "unclassified"


def _reconcile(db, mt, auth, *, strict=True):
    now = datetime.now(UTC)
    since = datetime.fromisoformat(auth["since"]) - timedelta(minutes=5)
    deals, orders = mt.history_deals_get(since, now), mt.history_orders_get(since, now)
    positions, pending = mt.positions_get(), mt.orders_get()
    if any(x is None for x in (deals, orders, positions, pending)):
        raise ValueError("broker_inventory_or_history_unavailable")
    deals=[d for d in deals if getattr(d,"type",None)!=getattr(mt,"DEAL_TYPE_BALANCE",2)]
    book_gold_receipts(db,mt,(*orders,*pending),strict)
    owned_positions = {x.identifier: x for x in positions if x.magic == demo.MAGIC}
    matched_positions, matched_orders, matched_deals = set(), set(), set()
    reports = []
    for row in db.execute("SELECT * FROM intents ORDER BY attempted_ms").fetchall():
        gold_accounting = row["candidate"]=="gold-D" and row["signal"].startswith(capital.GOLD_PLAN_PREFIX)
        magic = capital.GOLD_MAGIC if gold_accounting else demo.MAGIC
        known_orders = {x.ticket for x in (*orders,*pending)
                        if x.magic == magic and x.symbol == row["symbol"]
                        and (x.comment == row["token"] or x.ticket == row["order_ticket"])}
        entries = [x for x in deals if x.magic == magic and x.symbol == row["symbol"]
                   and x.entry == mt.DEAL_ENTRY_IN and (x.comment == row["token"]
                   or x.order in known_orders or x.ticket == row["deal_ticket"])]
        ids = {x.position_id for x in entries}
        fills = sorted((x for x in deals if x.position_id in ids and x.symbol == row["symbol"]),
                       key=lambda x: (x.time_msc, x.ticket))
        exits = [x for x in fills if x.entry in (mt.DEAL_ENTRY_OUT, mt.DEAL_ENTRY_OUT_BY)]
        open_positions = [p for p in positions if p.magic==magic and p.symbol==row["symbol"] and p.identifier in ids]
        matched_positions.update(ids)
        matched_deals.update(x.ticket for x in fills)
        matched_orders.update(known_orders | {x.order for x in fills})
        entry_volume = sum(x.volume for x in entries)
        exit_volume = sum(x.volume for x in exits)
        packet = json.loads(row["packet"])
        state = row["state"]
        protection = protection_check(packet,open_positions,json.loads(row["report"] or "{}").get("protection",{}))
        if open_positions and protection["status"] in {"original","reduced_risk"}:
            state = "OPEN"
        elif open_positions:
            state = "PROTECTION_MISMATCH"
        elif entries and exits and math.isclose(entry_volume,exit_volume,abs_tol=1e-8):
            state = "CLOSED"
        elif entries or state in {"OPEN","PROTECTION_MISMATCH","CLOSED"}:
            state = "UNKNOWN"
        elif known_orders and not entries and not any(x.ticket in known_orders for x in pending):
            terminal_states = {getattr(mt,k,-99) for k in (
                "ORDER_STATE_CANCELED","ORDER_STATE_REJECTED","ORDER_STATE_EXPIRED")}
            confirmed = [x for x in orders if x.ticket in known_orders]
            if confirmed and all(getattr(x,"state",None) in terminal_states for x in confirmed):
                state = "REJECTED"
        fill = sum(x.volume*x.price for x in entries)/entry_volume if entry_volume else None
        closed = state == "CLOSED"
        realized = sum(x.profit+x.commission+x.swap+x.fee for x in fills) if closed else None
        reduction = db.execute("SELECT * FROM reductions WHERE signal=?", (row["signal"],)).fetchone()
        close_state = row["close_state"]
        if (reduction and reduction["action"]=="close" and reduction["receipt"] and open_positions
                and sum(p.volume for p in open_positions) < reduction["volume_before"]
                and any(x.order == reduction["receipt"] for x in exits)
                and not any(x.ticket == reduction["receipt"] for x in pending)):
            close_state = None
            db.execute("UPDATE intents SET close_state=NULL WHERE signal=?",(row["signal"],))
        prior_report = json.loads(row["report"] or "{}")
        marks = [sum(p.profit+p.swap for p in open_positions)] if open_positions else []
        mfe = [v for v in [prior_report.get("sampled_mfe_usd"), *marks] if v is not None]
        prior_mae = prior_report.get("sampled_mae_usd")
        mae = [*([-prior_mae] if prior_mae is not None else []), *marks]
        out = dict(protection=protection,signal=row["signal"], candidate=row["candidate"], symbol=row["symbol"], state=state,
                   entry_time_ms=min((x.time_msc for x in entries),default=None),
                   exit_time_ms=max((x.time_msc for x in exits),default=None) if closed else None,
                   positions=[p.ticket for p in open_positions], volume=entry_volume,
                   remaining_volume=sum(p.volume for p in open_positions),open_swap=sum(p.swap for p in open_positions),
                   entry_deals=[x.ticket for x in entries], exit_deals=[x.ticket for x in exits],
                   exit_price=(sum(x.volume*x.price for x in exits)/exit_volume if exit_volume else None),
                   exit_reasons=[x.reason for x in exits], packet=packet, close_state=close_state,
                   pending_order_tickets=[x.ticket for x in pending if x.ticket in known_orders],
                   sampled_mfe_usd=max(0,*mfe) if mfe else None, sampled_mae_usd=-min(0,*mae) if mae else None,
                   unrealized_net=marks[0] if marks else None,
                   diagnostics=demo.execution_diagnostic(packet, fill_price=fill, latency_ms=row["latency_ms"],
                       commission=sum(x.commission+x.fee for x in fills) if fills else None,
                       swap=sum(x.swap for x in fills) if fills else None, realized_net=realized,
                       expected_net=packet.get("expected_net"), rejection=row["rejection"]))
        fraction = entry_volume / packet["volume"]
        if exits:
            db.executemany("INSERT OR IGNORE INTO k2_exit_deals VALUES(?,?,?,?,?,?)",
                [(x.ticket,row["signal"],x.position_id,x.time_msc,x.reason,x.comment) for x in exits])
            reasons={x.reason for x in exits}
            audit=db.execute("select value from controls where key=?",("close_audit:"+row["signal"],)).fetchone()
            out["close_reason"]=out["close_basis"]=close_reason(reasons,json.loads(audit[0]) if audit else None)
            channels = {0:"desktop", 1:"mobile", 2:"web", 3:"expert", 4:"stop_loss", 5:"take_profit"}
            out["exit_channels"] = sorted(channels.get(reason, f"broker_reason_{reason}") for reason in reasons)
            if out["close_basis"]=="unclassified" and all(x.magic==demo.MAGIC and x.reason==3 and x.comment=="QE-close" for x in exits):
                out["close_basis"]="executor_close_trigger_unrecorded"
        d = out["diagnostics"]
        if gold_accounting:
            out["gold_accounting"]=True
            if state=="OPEN":
                if entry_volume>packet["volume"]+1e-8:
                    out["state"]=state="UNKNOWN"
                risk=0.
                for p in open_positions:
                    action=mt.ORDER_TYPE_BUY if packet["side"]=="BUY" else mt.ORDER_TYPE_SELL
                    loss=mt.order_calc_profit(action,p.symbol,p.volume,p.price_current,p.sl)
                    if p.type!=action or loss is None or not math.isfinite(loss) or not p.price_current>0:
                        out["state"]=state="UNKNOWN"
                        break
                    risk+=max(0.,-loss)+p.volume*packet["cost_per_lot"]
                out["gold_stop_risk"]=risk
        if entries and packet.get("capital_scale"):
            direction=1 if packet["side"]=="BUY" else -1
            d["risk_at_fill_estimate_usd"]=max(0,(fill-packet["stop_loss"])*direction)*packet["capital_scale"]*entry_volume+packet["cost_per_lot"]*entry_volume
            d["realized_loss_usd"]=max(0,-realized) if closed else None
        out["attributed_net"] = sum(x.profit+x.commission+x.swap+x.fee for x in fills) + sum(marks)
        spread = packet.get("spread_cost_usd_full_fill")
        sensitivity = packet.get("usd_per_price_unit_full_fill")
        d["spread_cost_usd"] = spread * fraction if entries and spread is not None else None
        d["slippage_cost_usd"] = (d["adverse_slippage_price"] * sensitivity * fraction
                                  if entries and sensitivity is not None else None)
        d["cost_basis"] = {"spread":"entry quote, full spread converted at decision; indicative",
                           "slippage":"signed entry fill minus request; USD estimated at decision",
                           "exit_spread_slippage":"unobserved", "net_commission_swap":"broker deals"}
        db.execute("UPDATE intents SET state=?, report=? WHERE signal=?", (state,json.dumps(out),row["signal"]))
        reports.append(out)
    if (set(owned_positions) - matched_positions or
            any(x.magic == demo.MAGIC and x.ticket not in matched_orders for x in (*orders,*pending)) or
            any(x.magic == demo.MAGIC and x.ticket not in matched_deals for x in deals)):
        if strict:
            raise ValueError("unmatched_evolution_broker_record")
    authority(db,mt,execution=False)
    return reports


def reconcile_demo(db, mt, *, strict=True):
    auth = authority(db,mt,execution=False)
    account = mt.account_info()
    identity_errors = set(demo.account_checks(mt,account,mt.terminal_info(),auth["login"]))
    if identity_errors - {"terminal_execution_disabled","account_execution_disabled"}:
        raise ValueError("account_changed_during_reconciliation")
    demo.observe_equity(db,{"account":{"equity":account.equity},"utc":datetime.now(UTC).isoformat(),"blockers":[]})
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = _reconcile(db,mt,auth,strict=strict)
        record_tagged_equity(db,account.equity,rows)
        return rows


def record_tagged_equity(db, actual_equity, reports):
    """Virtual Evolution balance starts at arm-time equity and admits only attributed P/L."""
    day = datetime.now(UTC).date().isoformat()
    db.execute("INSERT OR IGNORE INTO controls VALUES ('starting_capital',?)",(str(actual_equity),))
    initial = float(db.execute("SELECT value FROM controls WHERE key='starting_capital'").fetchone()[0])
    equity = initial + sum(r["attributed_net"] for r in reports)
    db.execute("INSERT OR IGNORE INTO controls VALUES ('tagged_peak',?)",(str(initial),))
    prior = db.execute("SELECT value FROM controls WHERE key='tagged_last'").fetchone()
    opening = max(equity,float(prior[0])) if prior else equity
    key = "tagged_day:"+day
    db.execute("INSERT OR IGNORE INTO controls VALUES (?,?)",(key,str(opening)))
    opening = float(db.execute("SELECT value FROM controls WHERE key=?", (key,)).fetchone()[0])
    peak = max(equity,float(db.execute("SELECT value FROM controls WHERE key='tagged_peak'").fetchone()[0]))
    db.execute("INSERT OR REPLACE INTO controls VALUES ('tagged_peak',?)",(str(peak),))
    db.execute("INSERT OR REPLACE INTO controls VALUES ('tagged_last',?)",(str(equity),))
    db.execute("""insert into controls values('sampled_max_equity_dd',?) on conflict(key) do update
        set value=excluded.value where cast(controls.value as real)<cast(excluded.value as real)""",(str(peak-equity),))
    limits=capital.LIMITS if capital.config(db) else demo.LIMITS
    if equity<=opening*(1-limits["daily_loss"]):
        db.execute("INSERT OR IGNORE INTO controls VALUES (?,'latched')",("loss:"+day,))
    if equity<=peak*(1-demo.LIMITS["drawdown"]):
        db.execute("INSERT OR IGNORE INTO controls VALUES ('drawdown','latched')")
    return equity,opening,peak


def checked_send(mt, request, final_guard, timing=None):
    # Only closing a specified ticket or cancelling a pending order can reach MT5.
    if not ((request.get("action") == mt.TRADE_ACTION_DEAL and request.get("position"))
            or (request.get("action") == mt.TRADE_ACTION_REMOVE and request.get("order"))):
        return "REJECTED", None, None, "strategies_retired_management_only"
    check = mt.order_check(request)
    if check is None or check.retcode != 0:
        return "REJECTED", None, None, "broker_precheck:"+str(getattr(check,"retcode",None))
    try:
        final_guard()
    except ValueError as exc:
        return "REJECTED",None,None,str(exc)
    submitted = time.time_ns()//1000000
    begin = time.monotonic_ns()
    result = mt.order_send(request)
    latency = (time.monotonic_ns()-begin)/1e6
    if timing is not None:
        timing.update(submitted_ms=submitted,returned_ms=time.time_ns()//1000000,roundtrip_ms=latency)
    if result is None:
        return "UNKNOWN", None, latency, "no_transport_receipt"
    if result.retcode in (mt.TRADE_RETCODE_DONE, mt.TRADE_RETCODE_DONE_PARTIAL, mt.TRADE_RETCODE_PLACED):
        return "ACKNOWLEDGED", result, latency, None
    # Only definitive rejections release a reservation. An ambiguous result is never retried.
    definite = {getattr(mt,k,None) for k in (
        "TRADE_RETCODE_REJECT","TRADE_RETCODE_INVALID","TRADE_RETCODE_INVALID_VOLUME",
        "TRADE_RETCODE_INVALID_PRICE","TRADE_RETCODE_INVALID_STOPS","TRADE_RETCODE_TRADE_DISABLED",
        "TRADE_RETCODE_MARKET_CLOSED","TRADE_RETCODE_NO_MONEY","TRADE_RETCODE_INVALID_FILL",
        "TRADE_RETCODE_REQUOTE","TRADE_RETCODE_PRICE_CHANGED","TRADE_RETCODE_PRICE_OFF")}
    return "REJECTED" if result.retcode in definite else "UNKNOWN", result, latency, str(result.retcode)


def entry_guard(db, mt, auth, request, snap, signal, equity):
    require_active_strategy()


def conflicts(report,symbol):
    if report["state"] in ("CLOSED","REJECTED"):
        return bool(report.get("pending_order_tickets"))
    priced_pending = (report.get("gold_accounting") and report["state"]=="ACKNOWLEDGED"
                      and report.get("pending_order_tickets"))
    return report["symbol"]==symbol or (report["state"]!="OPEN" and not priced_pending)


def queue_gold_market(mt, setup, sl, tp, path=LIVE_DB):
    """Publish an already checked D market setup to the coordinator. Never send it."""
    require_active_strategy()


def poll_gold_reservations(db,memory,mt,read_clock):
    require_active_strategy()


def reserve_gold_plan(db, mt, *, bar_close_ms, seal_ms, side, sl, tp, cost_per_lot, read_clock,
                      max_volume=None,source_signal=None):
    """Coordinator admission only. This reservation has no broker transport."""
    require_active_strategy()


def submit_demo(db, mt, *, candidate, signal, symbol, bar_close_ms, side, sl, tp, cost_per_lot,
                read_clock, expected_net=None, expected_net_r=None,pilot_distance=None,crypto_seal=None,signal_context=None):
    require_active_strategy()


def latch(db):
    with db:
        db.execute("INSERT OR IGNORE INTO controls VALUES ('stop','latched')")


WORKER_LOADED_MS=time.time_ns()//1000000

def close_demo(db, mt, signal, close_reason):
    """Target one reconciled position ticket at a time. Ambiguous close receipts block retries."""
    if not isinstance(close_reason,str) or close_reason.strip().lower() in {"","unknown","unspecified"}:
        raise ValueError("close_reason_required")
    auth = authority(db,mt)
    with db:
        db.execute("BEGIN IMMEDIATE")
        report = next((r for r in _reconcile(db,mt,auth,strict=False) if r["signal"]==signal),None)
        if not report or report["state"] not in {"OPEN","PROTECTION_MISMATCH"} or len(report["positions"])!=1:
            raise ValueError("no_unique_reconciled_position")
        if report["close_state"] not in (None,"REJECTED"):
            raise ValueError("prior_close_requires_reconciliation")
        ticket = report["positions"][0]
        items = mt.positions_get(ticket=ticket)
        if not items or len(items)!=1 or items[0].magic != demo.MAGIC or items[0].symbol != report["symbol"]:
            raise ValueError("position_identity_changed")
        p = items[0]
        tick = mt.symbol_info_tick(p.symbol)
        if tick is None or not 0 < tick.bid <= tick.ask or not math.isfinite(tick.ask):
            raise ValueError("close_quote_unavailable")
        buy = p.type == mt.POSITION_TYPE_SELL
        request = dict(action=mt.TRADE_ACTION_DEAL, position=ticket, symbol=p.symbol, volume=p.volume,
                       type=mt.ORDER_TYPE_BUY if buy else mt.ORDER_TYPE_SELL, price=tick.ask if buy else tick.bid,
                       deviation=0,magic=demo.MAGIC,comment="QE-close",type_time=mt.ORDER_TIME_GTC,
                       type_filling=filling(mt,p.symbol))
        db.execute("insert or replace into controls values(?,?)",("close_audit:"+signal,json.dumps(dict(basis=close_reason,close_reason=close_reason,worker_ms=WORKER_LOADED_MS,request_ms=time.time_ns()//1000000))))
        db.execute("DELETE FROM reductions WHERE signal=?",(signal,))
        db.execute("UPDATE intents SET close_state='UNKNOWN' WHERE signal=?", (signal,))
    def close_guard():
        current = mt.positions_get(ticket=ticket)
        if not current or len(current)!=1 or (current[0].identifier,current[0].symbol,current[0].magic,
                current[0].volume,current[0].type)!=(p.identifier,p.symbol,demo.MAGIC,p.volume,p.type):
            raise ValueError("close_target_changed")
        authority(db,mt)
    with db:
        db.execute("BEGIN IMMEDIATE")
        state, receipt, latency, rejection = checked_send(mt,request,close_guard)
        db.execute("UPDATE intents SET close_state=? WHERE signal=?", (state,signal))
        db.execute("INSERT OR REPLACE INTO reductions VALUES(?,?,?,?,?)",
                   (signal,"close",p.volume,getattr(receipt,"order",0),state))
    return {"signal":signal, "position":ticket, "close_state":state,"latency_ms":latency,"reason":rejection}


def cancel_pending(db, mt, report):
    """Cancel an outstanding market-request remainder only after proving ownership."""
    for ticket in report["pending_order_tickets"]:
        key = f"cancel:{ticket}"
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM controls WHERE key=?", (key,)).fetchone():
                continue
            authority(db,mt)
            rows = mt.orders_get(ticket=ticket)
            if rows is None:
                raise ValueError("broker_orders_unavailable")
            if len(rows)!=1 or rows[0].magic!=demo.MAGIC or rows[0].symbol!=report["symbol"]:
                raise ValueError("pending_identity_changed")
            request = dict(action=mt.TRADE_ACTION_REMOVE,order=ticket,symbol=report["symbol"],magic=demo.MAGIC)
            db.execute("INSERT INTO controls VALUES (?,'UNKNOWN')",(key,))
        def cancel_guard():
            current=mt.orders_get(ticket=ticket)
            if not current or len(current)!=1 or (current[0].symbol,current[0].magic)!=(report["symbol"],demo.MAGIC):
                raise ValueError("cancel_target_changed")
            authority(db,mt)
        with db:
            db.execute("BEGIN IMMEDIATE")
            state, _, _, _ = checked_send(mt,request,cancel_guard)
            if state=="REJECTED":
                db.execute("DELETE FROM controls WHERE key=?",(key,))
            else:
                db.execute("UPDATE controls SET value=? WHERE key=?",(state,key))


def service_demo(db, mt, emergency=False):
    """Run on each authorized observer poll, including immediately after reconnect."""
    if emergency:
        with db:
            db.execute("INSERT OR IGNORE INTO controls VALUES ('stop','latched')")
            db.execute("INSERT OR IGNORE INTO controls VALUES ('flatten','latched')")
    emergency = bool(db.execute("SELECT 1 FROM controls WHERE key='flatten'").fetchone())
    reports = reconcile_demo(db,mt,strict=False)
    now = time.time_ns()//1000000
    errors = []
    for row in reports:
        if row.get("gold_accounting"):
            continue
        if emergency and row["pending_order_tickets"]:
            try:
                cancel_pending(db,mt,row)
            except ValueError as exc:
                errors.append(str(exc))
        if row["positions"] and row["close_state"] in (None,"REJECTED"):
            from .bracket_pilot import close_basis
            basis=close_basis(row,now,emergency,mt)
            if not basis:continue
            try:
                close_demo(db,mt,row["signal"],basis)
            except ValueError as exc:
                errors.append(str(exc))
    if errors:
        raise ValueError(",".join(errors))
    return reconcile_demo(db,mt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd",required=True)
    subs.add_parser("reconcile")
    subs.add_parser("stop")
    subs.add_parser("emergency-close")
    args = parser.parse_args()
    with closing(open_live()) as db:
        if args.cmd in ("stop","emergency-close"):
            latch(db)
        if args.cmd=="emergency-close":
            with db:
                db.execute("INSERT OR IGNORE INTO controls VALUES ('flatten','latched')")
        if args.cmd=="stop":
            print("Evolution demo entries stopped.")
            return 0
        import MetaTrader5 as mt
        if not mt.initialize(timeout=12000):
            parser.exit(2,"Terminal disconnected\n")
        try:
            reports = service_demo(db,mt,True) if args.cmd=="emergency-close" else reconcile_demo(db,mt)
            print(json.dumps(reports,indent=2))
        except (ValueError,sqlite3.Error) as exc:
            parser.exit(2,str(exc)+"\n")
        finally:
            mt.shutdown()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
