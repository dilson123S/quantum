"""Observe broker-confirmed open positions through existing read-only snapshots."""
from contextlib import closing

from command_center.broker import snapshot as broker_snapshot
from evolution22.status import readonly
from specialist_lab import observer as obs
from .memory import NASDAQ, ROOT, identity, obj


def sample(db,predictor):
    from evolution.demo_live import PILOT
    with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as ledger:
        open_rows=ledger.execute("SELECT * FROM intents WHERE state='OPEN'").fetchall()
    if not open_rows:
        return
    live=broker_snapshot()
    if not live.get("owned_positions"):
        return
    timestamp=obs.now()
    for r in open_rows:
        packet=obj(r["packet"]); report=obj(r["report"])
        if not report.get("entry_deals") or len(report.get("positions",[]))!=1:
            continue
        ticket=report["positions"][0]
        p=live["owned_positions"].get(ticket)
        q=live.get("direct_quotes",{}).get(r["symbol"],{})
        if not p or q.get("estado_tick_mt5")!="observada" or not 0<=timestamp-q["tick_ms"]<=5000:
            continue
        side=1 if packet["side"]=="BUY" else -1
        entry=report["diagnostics"]["executed_price"]
        if not entry or not packet["risk"] or not packet["stop_loss"]:
            continue
        dist=abs(entry-packet["stop_loss"])
        if dist<=0:continue
        px=q["bid_mt5"] if side>0 else q["ask_mt5"]
        level_r=side*(px-entry)/dist
        # The gross mark and swap are observed. The packet stores an adverse all-in cost
        # budget, not a measured round-trip fee, so no exact immediate net is inferred.
        with db:
            db.execute("INSERT OR IGNORE INTO demo_marks VALUES(?,?,?,?,?,?,?)",
                (r["signal"],q["tick_ms"],timestamp,px,level_r,p["profit"],p["swap"]))
        if r["candidate"]!=PILOT or level_r<.25:
            continue
        key=identity(NASDAQ,r["symbol"],packet["bar_close_ms"],side)
        original=db.execute("SELECT features FROM opportunities WHERE id=?",(key,)).fetchone()
        if not original:
            continue
        levels=[v for v in (.25,.5,.75,1.) if v<=level_r and not db.execute(
            "SELECT 1 FROM demo_advice WHERE signal=? AND level=?",(r["signal"],v)).fetchone()]
        if not levels:continue
        extreme=db.execute("SELECT min(price_r),max(price_r) FROM demo_marks WHERE signal=?",(r["signal"],)).fetchone()
        from strategy_lab.market import archive
        spec=archive.SPECS[r["symbol"]]
        volume=packet["volume"];risk=packet["risk"]
        reserve=packet["cost_per_lot"]*volume
        ctx=dict(obj(original[0]),decision_ms=timestamp,progress_r=level_r,peak_r=extreme[1],
                 trough_r=extreme[0],elapsed_minutes=(timestamp-report["entry_time_ms"])/60000,
                 available_net_r=(p["profit"]+p["swap"]-reserve)/risk,net_basis="conservative_packet_cost_reserve",
                 volume=volume,volume_min=spec["volume_min"],volume_step=spec["volume_step"],
                 spread_stop=(q["ask_mt5"]-q["bid_mt5"])/dist,
                 can_protect=side*(px-(entry+side*.1*dist))>=max(spec["trade_tick_size"],spec["trade_stops_level"]*spec["point"]))
        advice=predictor(ctx,"exit")
        sealed=obs.now()
        if sealed-q["tick_ms"]>5000:continue
        with db:
            for level in levels:
                value=advice if level==max(levels) else dict(action="SKIPPED",reason="cruzado_entre_muestras")
                db.execute("INSERT OR IGNORE INTO demo_advice VALUES(?,?,?,?,?,?)",
                           (r["signal"],level,sealed,q["tick_ms"],obs.encode(ctx),obs.encode(value)))
