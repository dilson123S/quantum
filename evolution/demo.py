"""Read-only MT5 demo preparation. All plans and risk reservations are hypothetical."""
import argparse
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
Q71 = ROOT.parent / "data/experiments/quantum_q71"
MAGIC = 26120371
LIMITS = {"per_trade": .0025, "aggregate": .0075, "daily_loss": .015, "drawdown": .06}
DB = ROOT / "runtime/demo-plans.sqlite3"


def open_state(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS plans(
            signal TEXT PRIMARY KEY, symbol TEXT NOT NULL, risk REAL NOT NULL, packet TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS controls(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS equity(day TEXT PRIMARY KEY, opening REAL NOT NULL, peak REAL NOT NULL);
    """)
    return db


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf8") as f:
        json.dump(obj, f, indent=2, allow_nan=False)
    os.replace(f.name, path)


def account_checks(mt, account, terminal, pinned):
    reasons = []
    if not terminal or not terminal.connected:
        reasons.append("terminal_disconnected")
    if not account or (account.server, account.trade_mode, account.currency) != (
            "Deriv-Demo", mt.ACCOUNT_TRADE_MODE_DEMO, "USD"):
        reasons.append("wrong_demo_account")
    if not pinned or not account or str(account.login) != pinned:
        reasons.append("demo_login_unpinned_or_mismatch")
    if not terminal or not terminal.trade_allowed or terminal.tradeapi_disabled:
        reasons.append("terminal_execution_disabled")
    if not account or not account.trade_allowed or not account.trade_expert:
        reasons.append("account_execution_disabled")
    return reasons


def clock_ok(tick, receive_ms, references, step_ms):
    if (not tick or not all(math.isfinite(v) for v in [tick.ask, tick.bid])
            or not 0 < tick.bid <= tick.ask):
        return "missing_or_invalid_quote"
    age = receive_ms - tick.time_msc
    if age < 0:
        return "future_quote"
    if len(references) != 2 or any("error" in r for r in references) or abs(step_ms) > 1:
        return "clock_unverified"
    if (any(not math.isfinite(r[k]) for r in references for k in ("lower_ms","upper_ms"))
            or max(r["lower_ms"] for r in references) > min(r["upper_ms"] for r in references)):
        return "clock_references_disagree"
    if age + min(r["lower_ms"] for r in references) < 0:
        return "quote_causality_unverified"
    if age + max(0, *(r["upper_ms"] for r in references)) >= 180000:
        return "stale_quote"
    return None


def inventory(mt, symbol):
    positions, orders = mt.positions_get(), mt.orders_get()
    if positions is None or orders is None:
        return {"blockers": ["inventory_unavailable"], "emergency_plan": None}
    # This isolated release has no submission route. Any broker record using our
    # magic is unexplained, even if its comment resembles a hypothetical plan.
    own = [x for x in (*positions, *orders) if x.magic == MAGIC]
    foreign = [x for x in (*positions, *orders) if x.magic != MAGIC and x.symbol == symbol]
    reasons = []
    if own:
        reasons.append("unexpected_evolution_inventory")
    if foreign:
        reasons.append("foreign_same_symbol_exposure")
        reasons.extend(f"foreign_ticket={x.ticket}" for x in foreign)
    return {"positions_total": len(positions), "orders_total": len(orders),
            "evolution_open_positions": sum(x.magic == MAGIC for x in positions),
            "conflicting_symbols": sorted({x.symbol for x in foreign}), "blockers": reasons,
            "emergency_plan": {"status": "review_only", "cancel_pending_first":
                [x.ticket for x in orders if x.magic == MAGIC], "close_by_position_ticket":
                [x.ticket for x in positions if x.magic == MAGIC], "broker_close_verified": False}}


def broker_snapshot(mt, symbol, pinned, read_clock, *, retry_until_ms=None):
    now = datetime.now(UTC)
    report = {"utc": now.isoformat(), "symbol": symbol, "magic": MAGIC, "limits": LIMITS,
              "mode": "read_only", "orders_enabled": False, "blockers": []}
    blockers = report["blockers"]
    account, terminal = mt.account_info(), mt.terminal_info()
    blockers.extend(account_checks(mt, account, terminal, pinned))
    if account:
        report["account"] = {"server": account.server, "demo": account.trade_mode == mt.ACCOUNT_TRADE_MODE_DEMO,
                             "currency": account.currency, "login_matches_pin": str(account.login) == pinned}
    if not account or "wrong_demo_account" in blockers or "terminal_disconnected" in blockers:
        return report
    report["account"].update(balance=account.balance, equity=account.equity, margin_free=account.margin_free)
    report["inventory"] = inventory(mt, symbol)
    blockers.extend(report["inventory"]["blockers"])
    # Since inception the experimental magic must have no broker orders/deals.
    start = datetime(2020, 1, 1, tzinfo=UTC)
    deals, orders = mt.history_deals_get(start, now), mt.history_orders_get(start, now)
    if deals is None or orders is None:
        blockers.append("broker_history_unavailable")
    else:
        report["history"] = {"since_utc": start.isoformat(),
                             "evolution_deals": sum(x.magic == MAGIC for x in deals),
                             "evolution_orders": sum(x.magic == MAGIC for x in orders)}
        if report["history"]["evolution_deals"] or report["history"]["evolution_orders"]:
            blockers.append("unexpected_evolution_broker_history")
    configs = list((ROOT.parent / "config").rglob("*.yaml"))
    if not configs or any(re.search(r"(?m)^\s*magic_number:\s*" + str(MAGIC) + r"\b",
                                    p.read_text(encoding="utf8")) for p in configs):
        blockers.append("magic_conflict_or_missing_config")
    wall, mono = time.time_ns(), time.monotonic_ns()
    first = read_clock("time.windows.com")
    spec, tick = mt.symbol_info(symbol), mt.symbol_info_tick(symbol)
    if retry_until_ms is not None and (not tick or not 0<=time.time_ns()/1e6-tick.time_msc<180000):
        from specialist_lab.quotes13 import acquire
        try:
            tick,_,report["acquisition"]=acquire(mt,symbol,lambda:time.time_ns()//1000000,deadline=retry_until_ms)
        except ValueError as exc:
            report["acquisition_error"]=str(exc)
            blockers.append(str(exc))
            tick=None
    received = time.time_ns() / 1e6
    received_monotonic = time.monotonic_ns()
    last = read_clock("time.cloudflare.com")
    step = ((time.time_ns() - wall) - (time.monotonic_ns() - mono)) / 1e6
    report["clock"] = {"references": [first, last], "wall_minus_monotonic_ms": step}
    issue = clock_ok(tick, received, [first, last], step)
    if issue:
        blockers.append(issue)
    if tick:
        report["quote"] = dict(bid=tick.bid, ask=tick.ask, receive_ms=received,receive_monotonic_ns=received_monotonic,
                               source_ms=tick.time_msc, age_ms=received-tick.time_msc)
    if not spec or spec.trade_mode != mt.SYMBOL_TRADE_MODE_FULL:
        blockers.append("symbol_not_tradeable")
    if spec and not spec.visible:
        blockers.append("symbol_hidden_in_market_watch")
    if spec and tick:
        report["contract"] = {k: getattr(spec, k) for k in (
            "volume_min", "volume_max", "volume_step", "point", "trade_tick_size", "trade_stops_level",
            "visible","trade_mode","trade_contract_size")}
        report["contract"]["trade_tick_value"] = getattr(spec,"trade_tick_value",None)
        margin = mt.order_calc_margin(mt.ORDER_TYPE_BUY, symbol, spec.volume_min, tick.ask)
        report["minimum_buy_margin"] = margin
        if margin is None or not 0 < margin <= account.margin_free:
            blockers.append("minimum_margin_unavailable_or_excessive")
    return report


def budget(equity, opening, peak, used, loss_streak=0):
    if not all(math.isfinite(x) and x > 0 for x in (equity, opening, peak)) or not math.isfinite(used) or used < 0:
        raise ValueError("invalid_risk_state")
    available = min(equity * LIMITS["per_trade"] * (.75 if loss_streak>=2 else 1),
                    equity * LIMITS["aggregate"] - used,
                    equity - opening * (1 - LIMITS["daily_loss"]) - used,
                    equity - peak * (1 - LIMITS["drawdown"]) - used)
    if available <= 0:
        raise ValueError("loss_or_exposure_limit")
    return available


def size_packet(mt, snapshot, side, sl, tp, cost_per_lot, available):
    symbol, spec = snapshot["symbol"], snapshot["contract"]
    quote = snapshot["quote"]
    buy = side == "BUY"
    entry = quote["ask"] if buy else quote["bid"]
    mark = quote["bid"] if buy else quote["ask"]
    action = mt.ORDER_TYPE_BUY if buy else mt.ORDER_TYPE_SELL
    stop_dist = spec["trade_stops_level"] * spec["point"]
    if (side not in {"BUY", "SELL"} or not all(math.isfinite(x) and x > 0 for x in (sl,tp,cost_per_lot))
            or (buy and not sl < mark <= entry < tp) or (not buy and not tp < entry <= mark < sl)
            or min(abs(mark-sl), abs(mark-tp)) < stop_dist):
        raise ValueError("invalid_cost_or_protection")
    tick_size = Decimal(str(spec["trade_tick_size"]))
    if tick_size <= 0:
        raise ValueError("invalid_price_grid")
    aligned = [float((Decimal(str(p))/tick_size).to_integral_value()*tick_size) for p in (sl,tp)]
    if any(abs(x-y) > float(tick_size)*1e-7 for x,y in zip((sl,tp),aligned)):
        raise ValueError("invalid_price_grid")
    sl,tp = aligned
    minimum, maximum, step = (Decimal(str(spec[k])) for k in ("volume_min","volume_max","volume_step"))
    if not 0 < minimum <= maximum or step <= 0:
        raise ValueError("invalid_volume_contract")
    if not math.isfinite(spec["trade_contract_size"]) or spec["trade_contract_size"]<=0:
        raise ValueError("invalid_contract_size")
    if not math.isfinite(available) or available<=0:raise ValueError("invalid_risk_state")
    free=snapshot["account"]["margin_free"]
    if not math.isfinite(free) or free<=0:raise ValueError("insufficient_or_unknown_margin")
    # Search the contractual grid with broker-valued loss and margin at each volume.
    lo,hi=0,int((maximum-minimum)//step)
    best=None
    while lo<=hi:
        mid=(lo+hi)//2
        volume=float(minimum+mid*step)
        loss=mt.order_calc_profit(action,symbol,volume,entry,sl)
        margin=mt.order_calc_margin(action,symbol,volume,entry)
        if loss is None or not math.isfinite(loss) or loss>0:raise ValueError("unknown_stop_loss_value")
        if margin is None or not math.isfinite(margin) or margin<0:raise ValueError("insufficient_or_unknown_margin")
        risk=-loss+cost_per_lot*volume
        if risk>available or margin>free:
            if mid==0:raise ValueError("minimum_lot_exceeds_budget" if risk>available else "insufficient_or_unknown_margin")
            hi=mid-1
        else:
            if loss<0 and margin>0:best=volume,risk,margin
            lo=mid+1
    if best is None:raise ValueError("broker_unit_value_unverified")
    volume,risk,margin=best
    return dict(symbol=symbol, magic=MAGIC, side=side, requested_price=entry, volume=volume,
                stop_loss=sl, take_profit=tp, risk=risk, margin=margin, cost_per_lot=cost_per_lot,
                spread=quote["ask"]-quote["bid"], received_ms=quote["receive_ms"], source="hypothetical")


def reserve(db, mt, snap, args):
    if snap["blockers"]:
        raise ValueError(",".join(snap["blockers"]))
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM controls WHERE key='stop'").fetchone():
            raise ValueError("emergency_stop_latched")
        if db.execute("SELECT 1 FROM plans WHERE signal=?", (args.signal,)).fetchone():
            raise ValueError("duplicate_signal")
        if db.execute("SELECT 1 FROM plans WHERE symbol=? AND risk>0", (snap["symbol"],)).fetchone():
            raise ValueError("existing_symbol_plan")
        equity = snap["account"]["equity"]
        day = snap["utc"][:10]
        check_loss_latches(db,day)
        day_row = db.execute("SELECT opening FROM equity WHERE day=?", (day,)).fetchone()
        peak = db.execute("SELECT max(peak) FROM equity").fetchone()[0]
        if day_row is None or peak is None:
            raise ValueError("equity_baseline_missing")
        used = db.execute("SELECT coalesce(sum(risk),0) FROM plans").fetchone()[0]
        packet = size_packet(mt, snap, args.side, args.sl, args.tp, args.cost_per_lot,
                             budget(equity, day_row[0], max(peak,equity), used))
        if time.time()*1000 - snap["quote"]["receive_ms"] > 5000:
            raise ValueError("snapshot_expired")
        db.execute("INSERT INTO plans VALUES (?,?,?,?)",
                   (args.signal, snap["symbol"], packet["risk"], json.dumps(packet)))
        return packet


def observe_equity(db, snap):
    """Anchor the experimental account-wide loss guard from the first trusted observation."""
    if any(x in snap["blockers"] for x in ("wrong_demo_account","demo_login_unpinned_or_mismatch","terminal_disconnected")):
        return
    equity = snap["account"]["equity"]
    if not math.isfinite(equity) or equity <= 0:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        day = snap["utc"][:10]
        previous = db.execute("SELECT value FROM controls WHERE key='last_equity'").fetchone()
        opening = max(equity,float(previous[0])) if previous else equity
        db.execute("INSERT INTO equity VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET peak=max(peak,excluded.peak)",
                   (day, opening, equity))
        db.execute("INSERT OR REPLACE INTO controls VALUES ('last_equity',?)",(str(equity),))
        daily = db.execute("SELECT opening FROM equity WHERE day=?",(day,)).fetchone()[0]
        peak = db.execute("SELECT max(peak) FROM equity").fetchone()[0]
        from . import capital
        limits = capital.LIMITS if capital.config(db) else LIMITS
        if equity <= daily*(1-limits["daily_loss"]):
            db.execute("INSERT OR IGNORE INTO controls VALUES (?,'latched')",("loss:"+day,))
        if equity <= peak*(1-LIMITS["drawdown"]):
            db.execute("INSERT OR IGNORE INTO controls VALUES ('drawdown','latched')")


def check_loss_latches(db, day):
    if db.execute("SELECT 1 FROM controls WHERE key IN (?, 'drawdown')", ("loss:"+day,)).fetchone():
        raise ValueError("observed_loss_limit_latched")


def execution_diagnostic(plan, *, fill_price=None, latency_ms=None, commission=None,
                         swap=None, realized_net=None, expected_net=None, rejection=None):
    """All observed fields stay null until supplied by a matched broker receipt."""
    slip = None if fill_price is None else (fill_price-plan["requested_price"]) * (1 if plan["side"]=="BUY" else -1)
    return dict(requested_price=plan["requested_price"], executed_price=fill_price,
                adverse_slippage_price=slip, spread=plan["spread"], latency_ms=latency_ms,
                commission=commission, swap=swap, realized_net=realized_net, expected_net=expected_net,
                rejection=rejection, net_difference=None if None in (expected_net,realized_net) else realized_net-expected_net)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("preflight")
    check.add_argument("--all", action="store_true", help="Check each instrument in the frozen B1-NE universe")
    prep = sub.add_parser("prepare")
    for p in (check, prep):
        p.add_argument("--symbol", default="XAUUSD")
    prep.add_argument("--signal", required=True)
    prep.add_argument("--side", choices=("BUY","SELL"), required=True)
    for key in ("sl","tp","cost-per-lot"):
        prep.add_argument("--"+key, type=float, required=True)
    sub.add_parser("stop")
    release = sub.add_parser("release", help="Release a hypothetical reservation without allowing its signal to repeat")
    release.add_argument("--signal", required=True)
    args = parser.parse_args()
    if args.action in ("release", "stop"):
        with closing(open_state(DB)) as db, db:
            if args.action == "stop":
                db.execute("INSERT OR IGNORE INTO controls VALUES ('stop','latched')")
            else:
                if not db.execute("UPDATE plans SET risk=0 WHERE signal=?", (args.signal,)).rowcount:
                    parser.error("unknown signal")
        return 0
    result = {"utc": datetime.now(UTC).isoformat(), "mode":"read_only", "orders_enabled":False,
              "symbol":args.symbol, "magic":MAGIC, "limits":LIMITS, "blockers":[]}
    try:
        import MetaTrader5 as mt
        # Reuse Q7.1's validated two-way NTP measurement without running its collector.
        sys.path.insert(0, str(Q71))
        from clock_probe import read_clock
        pinned = os.environ.get("EVOLUTION_DEMO_LOGIN","").strip()
        try:
            if not mt.initialize(timeout=12000):
                raise ValueError("terminal_initialization_failed")
            if args.action=="preflight" and args.all:
                manifest = json.loads((Q71/"Q71_B1_NE_SHADOW_MANIFEST.json").read_text(encoding="utf8"))
                scans = {}
                for symbol in manifest["symbols"]:
                    scan = broker_snapshot(mt,symbol,pinned,read_clock)
                    scans[symbol] = scan
                    quote, spec = scan.get("quote"), scan.get("contract")
                    if not spec or not quote:
                        continue
                    # Geometry and margin exercise only: one-percent stop, two-percent target.
                    grid = spec["trade_tick_size"]
                    entry = quote["ask"]
                    sl = float(Decimal(str(grid))*round(entry*.99/grid))
                    tp = float(Decimal(str(grid))*round(entry*1.02/grid))
                    try:
                        packet = size_packet(mt,scan,"BUY",sl,tp,1,scan["account"]["equity"]*LIMITS["per_trade"])
                        scan["hypothetical_contract_probe"] = {"packet":packet}
                    except ValueError as exc:
                        scan["hypothetical_contract_probe"] = {"rejected":str(exc)}
                write_json(ROOT/"results/preflight_symbols.json",scans)
                print(json.dumps({k:{"blockers":v["blockers"],"probe":
                    v.get("hypothetical_contract_probe",{}).get("rejected","calculated" if
                    "hypothetical_contract_probe" in v else "unavailable")} for k,v in scans.items()},indent=2))
                return 2 if any(s["blockers"] for s in scans.values()) else 0
            result = broker_snapshot(mt, args.symbol, pinned, read_clock)
            if args.action == "prepare" or DB.exists():
                with closing(open_state(DB)) as db:
                    fingerprint = hashlib.sha256(pinned.encode()).hexdigest()
                    with db:
                        if pinned and not any(k in result["blockers"] for k in (
                                "wrong_demo_account", "demo_login_unpinned_or_mismatch","terminal_disconnected")):
                            db.execute("INSERT OR IGNORE INTO controls VALUES ('account',?)", (fingerprint,))
                            if db.execute("SELECT value FROM controls WHERE key='account'").fetchone()[0] != fingerprint:
                                result["blockers"].append("ledger_account_mismatch")
                    if db.execute("SELECT 1 FROM controls WHERE key='stop'").fetchone():
                        result["blockers"].append("emergency_stop_latched")
                    if "ledger_account_mismatch" not in result["blockers"]:
                        observe_equity(db, result)
                    if args.action == "prepare":
                        result["packet"] = reserve(db, mt, result, args)
        finally:
            mt.shutdown()
    except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        result["blockers"].append(str(exc))
    result["blockers"] = list(dict.fromkeys(result["blockers"]))
    if args.action == "preflight":
        write_json(ROOT/"results/preflight.json", result)
    print(json.dumps(result, indent=2))
    return 2 if result["blockers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
