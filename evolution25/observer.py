"""Prospective research only; source scans and confirmed deals remain in their own journals."""
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import time

from evolution24 import feedback, live
from evolution24.memory import ROOT, CORE, arm_name, identity, fresh_candidates, obj
from evolution22.status import readonly
from specialist_lab import observer as obs

OUT=Path(__file__).resolve().parent/"results"


def laboratory_sources(since):
    import pandas as pd
    from strategy_lab.signals import generate
    from strategy_lab.market import archive
    from .opportunities import FAMILIES
    yield from fresh_candidates(since)
    end=obs.now()
    bound=end//900000*900000
    if bound<since:return
    for symbol in archive.SPECS:
        path=obs.DIR/(symbol+"_bars.pkl")
        if not path.exists():continue
        stamp=pd.Timestamp(bound,unit="ms",tz="UTC")
        bars=pd.read_pickle(path).loc[:stamp]
        if bars.empty or bars.index[-1]!=stamp:continue
        if scanned.get(symbol)==bound:continue
        hits=generate(bars,symbol,15,include_rejections=True)
        pending=[]
        for _,r in hits[hits.index==stamp].iterrows():
            if r.strategy not in FAMILIES:continue
            f=json.loads(r.to_json())
            f["arm"]=f"{r.strategy}/M15/{symbol}"
            if f["arm"]=="volatility_expansion/M15/USDJPY" and live.session([stamp])[0]=="Tokyo":
                f["arm"]="session_expansion/M15/USDJPY"
            now=obs.now()
            if now-bound>=live.WINDOW:break
            pending.append((f,{},dict(id=f'{f["arm"]}:{bound}',signal_ms=bound,sealed_ms=now,
                symbol=symbol,minutes=15,strategy=r.strategy,technical=r.reason,
                decision="technical_pass" if r.accepted else "technical_veto"),"closed_m15_lab"))
        yield from pending
        scanned[symbol]=bound


scanned={}


def audit24(now):
    path=ROOT/"evolution24/results/prospective.sqlite3"
    start=int(path.stat().st_birthtime*1000)
    events=Counter()
    eligible=set()
    for f,c,r,source in fresh_candidates(start):
        side=f.get("side")
        arm=arm_name(f,r["strategy"],r["symbol"],r["minutes"])
        if side not in (-1,1):reason="sin_disparo"
        elif arm not in CORE:reason="fuera_del_universo_2_4"
        elif not r["signal_ms"]<=r["sealed_ms"]<min(now+1,r["signal_ms"]+live.WINDOW):reason="ventana_o_reloj"
        else:
            reason="identidad_elegible_en_origen"
            eligible.add(identity(arm,r["symbol"],r["signal_ms"],side))
        events[reason]+=1
    with closing(readonly(path)) as db:
        sealed={r[0] for r in db.execute("select id from opportunities")}
        integrity=db.execute("pragma quick_check").fetchone()[0]
        states=dict(db.execute("select state,count(*) from paths group by state"))
    hb=json.loads((ROOT/"evolution24/results/live.json").read_text(encoding="utf8"))
    return dict(since_ms=start,raw=dict(events),eligible_unique=len(eligible),sealed=len(sealed),
                unmatched_source_ids=sorted(eligible-sealed),states=states,integrity=integrity,
                heartbeat=hb["updated_utc"],errors=hb.get("errors",{}))


def economic_vote(ctx,kind):
    from .profit import decide
    if kind=="exit" and ctx.get("threshold_r",0)>=1 and ctx.get("progress_r") is not None:
        from strategy_lab.market import archive
        spec=archive.SPECS[ctx["symbol"]]
        dist=abs(ctx["entry_price"]-ctx["stop"])
        ctx=dict(ctx,extend_feasible=(ctx["progress_r"]-.5)*dist >= max(spec["trade_tick_size"],spec["point"]*spec["trade_stops_level"])+spec["trade_tick_size"])
    result=decide(ctx,kind=kind)
    if kind=="entry":
        result=dict(result,context_ai=decide(ctx,kind="context"))
    return result


def sync_paths(db):
    from evolution.demo_live import authority
    from evolution24.settlement import review_path
    from evolution24.demo_positions import sample
    from evolution24.memory import B1
    import MetaTrader5 as mt
    active=list(db.execute("select * from opportunities join paths using(id) where state in ('PENDING','OPEN')"))
    mature=list(db.execute("""select o.*,p.* from opportunities o join paths p using(id)
        left join alternative_labels l using(id) where p.state='MATURE' and l.id is null limit 4"""))
    if active or mature:
        import psutil
        if not any((p.info["name"] or "").lower()=="terminal64.exe" for p in psutil.process_iter(["name"])):
            raise RuntimeError("MT5 cerrado")
        if not mt.initialize(timeout=3000):raise RuntimeError("MT5 lectura no disponible")
        try:
            with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as ledger:
                authority(ledger,mt,execution=False)
            for r in active:
                if r["state"]=="PENDING":
                    (live.b1_fill if r["strategy"]==B1 else obs.fill)(mt,db,r)
                else:
                    live.exit_observation(mt,db,r,economic_vote)
                    obs.mature(mt,db,r)
            for r in mature:
                evidence=review_path(mt,db,r)
                from .profit_settle import settle
                alternatives=[]
                for cp in db.execute("select * from exit_predictions where id=? order by sealed_ms",(r["id"],)):
                    if obj(cp["prediction"]).get("action")=="SKIPPED":continue
                    action_values=settle(mt,r,cp)
                    if action_values is None:break
                    alternatives.append(dict(sealed_ms=cp["sealed_ms"],values=action_values))
                else:
                    evidence["profit25"]=alternatives
                if "profit25" not in evidence:continue
                with db:
                    db.execute("insert or ignore into alternative_labels values(?,?,?)",(r["id"],obs.now(),obs.encode(evidence)))
        finally:mt.shutdown()
    sample(db,economic_vote)


def run(once=False):
    import msvcrt
    OUT.mkdir(exist_ok=True,parents=True)
    with (OUT/"observer.lock").open("a+b") as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except PermissionError:return
        with closing(live.initialize(OUT/"memory.sqlite3")) as db:
            last=0.;errors={}
            while not (OUT/"stop.request").exists():
                for name,fn in (("capture",lambda:live.capture(db,economic_vote,scope=None,sources=laboratory_sources)),("paths",lambda:sync_paths(db))):
                    try:
                        fn();errors.pop(name,None)
                    except Exception as exc:errors[name]=f"{type(exc).__name__}: {exc}"
                if once or time.monotonic()-last>=20:
                    from .forward import update
                    try:
                        if (OUT/"deployment.json").is_file():update(db)
                        errors.pop("forward_books",None)
                    except Exception as exc:errors["forward_books"]=f"{type(exc).__name__}: {exc}"
                    recent=[dict(arm=r["strategy"],symbol=r["symbol"],sealed_ms=r["sealed_ms"],decision=r["decision"],
                                 prediction=obj(r["prediction"]),state=r["state"],result=obj(r["outcome"]))
                            for r in db.execute("select * from opportunities join paths using(id) order by sealed_ms desc limit 12")]
                    state=dict(utc=datetime.now(UTC).isoformat(),pid=os.getpid(),authority="sombra",errors=errors,
                        capture24=audit24(obs.now()),counts=dict(db.execute("select state,count(*) from paths group by state")),
                        training=feedback.review(db,obs.now(),include_technical=True),recent=recent)
                    obs.publish(OUT/"observer.json",state)
                    last=time.monotonic()
                if once:return
                time.sleep(2)

if __name__=="__main__":
    import sys
    run("--once" in sys.argv)
