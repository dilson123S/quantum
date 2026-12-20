"""Route newly sealed technical decisions through the single demo coordinator."""
from contextlib import closing
import json
import math
from decimal import Decimal, ROUND_FLOOR
from . import demo
from .demo_live import FLAGS, CRYPTO_PRIORITY, CRYPTO, effective_epoch, crypto_window, authority, crypto_epoch, pilot_enabled, submit_demo
from .memory import save, now_ms
from evolution22.status import ROOT, readonly
from evolution26.pricing import bracket, session_ok

SOURCE = ROOT/"evolution26/results/shadow.sqlite3"

def protections(mt,snap,side,distance,bound):
    spec=snap["contract"]
    q=snap["quote"]
    info=mt.symbol_info(snap["symbol"])
    if (not info or info.currency_profit!="USD" or not info.path.startswith("Crypto"+chr(92))
            or not session_ok(bound) or not 0<q["bid"]<q["ask"]
            or not math.isfinite(distance) or distance<=0):
        raise ValueError("invalid_crypto_contract_or_session")
    p=bracket(dict(side=1 if side=="BUY" else -1,dist=distance),q["bid"],q["ask"],spec,1)
    if not p:
        raise ValueError("spread_exceeds_protection_geometry")
    reserve=p["fee"]+2*spec["point"]*spec["trade_contract_size"]
    return p["stop"],p["target"],reserve


def size_crypto(mt,snap,side,sl,tp,cost,limit):
    # MT5 returns USD rounded to cents even when valuing the minimum lot.
    # Cap the grid using linear USD contract economics before broker revaluation.
    spec=snap["contract"]
    entry=snap["quote"]["ask" if side=="BUY" else "bid"]
    unit=abs(entry-sl)*spec["trade_contract_size"]+cost
    raw=Decimal(str(limit/unit))
    minimum=Decimal(str(spec["volume_min"]))
    step=Decimal(str(spec["volume_step"]))
    if raw<minimum:raise ValueError("minimum_lot_exceeds_budget")
    cap=minimum+((raw-minimum)/step).to_integral_value(rounding=ROUND_FLOOR)*step
    contract=dict(spec,volume_max=min(spec["volume_max"],float(cap)))
    return demo.size_packet(mt,dict(snap,contract=contract),side,sl,tp,cost,limit)


def poll(memory,ledger,mt,read_clock,source=SOURCE):
    auth=authority(ledger,mt)
    status={}
    with closing(readonly(source)) as src:
        for symbol,arms in CRYPTO_PRIORITY.items():
            arm=arms[0]
            epoch=crypto_epoch(ledger,symbol)
            enabled=pilot_enabled(ledger,auth,arm)
            conditional=ledger.execute("select value from controls where key=?",("crypto_conditional_"+symbol,)).fetchone()
            if not epoch or not (enabled or conditional and conditional[0]==auth["login"]):
                status[symbol]="disabled"
                continue
            at=now_ms()
            rows=src.execute("""SELECT * FROM signals WHERE market='crypto' AND symbol=?
                AND ms>=? AND ms>? AND ms<=seal AND seal<=? AND reason='natural'
                ORDER BY ms DESC""",(symbol,epoch,at-180000,at)).fetchall()
            status[symbol]="waiting" if enabled else "pending_natural_risk_check"
            eligible={}
            for r in rows:
                if r["arm"] not in arms:continue
                if r["arm"].split("/")[1]=="pullback" and ledger.execute(
                    "select 1 from controls where key='crypto_original_pullback_paused'").fetchone():continue
                since=effective_epoch(ledger,symbol,r["arm"])
                if since and r["ms"]>=since and r["ms"]%crypto_window(r["arm"])==0:
                    eligible[r["arm"]]=r
            if not eligible:continue
            arm=next(name for name in arms if name in eligible)
            row=eligible[arm]
            bound=row["ms"]
            key=f"demo:crypto:{symbol}:{bound}"
            if memory.execute("SELECT 1 FROM opportunities WHERE id=?",(key,)).fetchone():
                status[symbol]="processed"
                continue
            f=json.loads(row["features"])
            if (f["side"] not in (-1,1) or f["arm"]!=arm or f["ms"]!=bound or not session_ok(bound)
                    or bound%crypto_window(arm) or not math.isfinite(f["dist"]) or f["dist"]<=0):
                status[symbol]="invalid_source"
                continue
            vote=json.loads(row["vote"])
            if symbol in ("SOLUSD","XRPUSD"):
                with closing(readonly(ROOT/"evolution261/results/alpha.sqlite3")) as alpha:
                    advice=alpha.execute("select vote,seal from signals where id=? and seal<=?",
                                         (row["id"]+"|AI",at)).fetchone()
                if advice:vote["selective_ai"]=dict(seal=advice["seal"],**json.loads(advice["vote"]))
            with memory:
                save(memory,key,"demo",symbol,arm,at,"pending","technical_crypto",f,
                     dict(signal_ms=bound,side=f["side"],source_seal=row["seal"],source_id=row["id"]),
                     "evolution26/sealed",prediction=vote)
                memory.execute("UPDATE opportunities SET strategy=? WHERE id=?",(arm,key))
            try:
                if not enabled:
                    from .crypto_gate import check
                    check(ledger,symbol,f)
                    authority(ledger,mt)
                    with ledger:
                        ledger.execute("insert or ignore into controls values(?,?)",(FLAGS[arm],auth["login"]))
                res=submit_demo(ledger,mt,candidate=arm,symbol=symbol,signal=key,bar_close_ms=bound,
                    side="BUY" if f["side"]==1 else "SELL",sl=None,tp=None,cost_per_lot=None,
                    signal_context=dict(f,uncertainty=vote.get("uncertainty")),expected_net_r=vote.get("expected_r"),
                    crypto_seal=row["seal"],pilot_distance=f["dist"],read_clock=read_clock)
                status[symbol]=res["state"]
            except (ValueError,RuntimeError) as exc:
                if not ledger.execute("SELECT 1 FROM intents WHERE signal=?",(key,)).fetchone():
                    with memory:
                        memory.execute("UPDATE opportunities SET decision='rejected',reason=? WHERE id=?",(str(exc),key))
                status[symbol]=str(exc)
    return status
