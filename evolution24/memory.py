"""Read-only Experience Engine adapters and canonical opportunity diagnostics."""
import hashlib
import json
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from bisect import bisect_right

from evolution22.status import readonly
from evolution23.experience import diagnose

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evolution24/results"
B1 = "B1-NE/60"
NASDAQ = "mean_reversion/M30/US Tech 100"
TOKYO = "session_expansion/M15/USDJPY"
CORE = {B1, NASDAQ, TOKYO}


def obj(value):
    return json.loads(value) if value else {}


def arm_name(features, strategy, symbol, minutes):
    if strategy.startswith("B1-NE"):
        return B1
    arm = features.get("arm") or strategy
    if symbol=="US Tech 100" and arm in ("mean_reversion/M30","mean_reversion/M30/US Tech 100"):
        return NASDAQ
    if symbol=="USDJPY" and (arm in ("volatility_expansion/M15/Tokyo",TOKYO) or
            (arm=="volatility_expansion" and minutes==15 and str(features.get("session",features.get("session_utc",""))).lower()=="tokyo")):
        return TOKYO
    return arm if "/" in arm else f"{arm}/M{minutes}/{symbol}"


def identity(arm, symbol, stamp, side):
    raw = json.dumps([arm, symbol, int(stamp), int(side)], separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def category(reason, side):
    reason = str(reason).lower()
    if "no_trigger" in reason:
        return "sin_señal"
    if "missed_window" in reason or "expired" in reason:
        return "ventana_vencida" if side in (-1, 1) else "ventana_sin_señal_verificable"
    if "minimum" in reason or "minimum_lot" in reason:
        return "lote_mínimo"
    if "opposite" in reason:
        return "señal_opuesta"
    if any(x in reason for x in ("exposure", "budget", "occupied", "duplicate", "correlated")):
        return "exposición"
    if "cost" in reason:
        return "costos"
    if any(x in reason for x in ("regime", "technical_veto", "reject_technical", "expansion_excluded")):
        return "régimen"
    if "context" in reason or "model" in reason:
        return "contexto"
    if "wait" in reason or "confirm" in reason:
        return "espera_confirmación"
    return reason


def summarize_index():
    rows = []
    duplicates = defaultdict(list)
    raw = Counter()
    with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as original:
        reasons=dict(original.execute("SELECT id,reason FROM opportunities"))
    with closing(readonly(ROOT / "evolution23/results/experience.sqlite3")) as db:
        for item in db.execute("SELECT * FROM experiences"):
            f, cost, outcome = (obj(item[k]) for k in ("features", "cost", "outcome"))
            ticket = cost.get("ticket", {})
            side = f.get("side", ticket.get("side"))
            reason = (reasons.get(item["id"]) if item["source"]=="evolution" else None) or ticket.get("reason") or item["decision"]
            label = category(reason, side)
            stamp = item["signal_ms"]
            arm = arm_name(f, item["strategy"], item["symbol"], f.get("minutes"))
            if not stamp:
                continue
            key = identity(arm, item["symbol"], stamp, side or 0)
            partition = "historical" if item["origin"] == "historical_replay" else "prospective"
            raw[label] += 1
            duplicates[(partition, key, label)].append(item["id"])
            if side not in (-1, 1) or label in ("sin_señal", "ventana_sin_señal_verificable"):
                continue
            diagnosis = obj(item["diagnosis"])
            rows.append(dict(id=key, source_id=item["id"], source=item["source"], origin=item["origin"],
                             arm=arm, symbol=item["symbol"], signal_ms=stamp, sealed_ms=item["sealed_ms"],
                             end_ms=item["end_ms"], state=item["state"], reason=label, action=item["decision"],
                             cost=cost if not ticket else {k:ticket.get(k) for k in ("fee","risk","volume")},
                             context=f, diagnosis=diagnosis, outcome=outcome))
    audit = {name:dict(raw=count, unique=sum(k[2]==name for k in duplicates),
                       repeated=count-sum(k[2]==name for k in duplicates))
             for name,count in sorted(raw.items())}
    return rows, audit


def diagnostics(features, cost, outcome):
    result = diagnose(features, cost, outcome, features.get("signal_ms"), outcome.get("exit_reason"), None)
    mse = outcome.get("mfe_r")
    if outcome.get("net") is not None and outcome["net"] < 0:
        if mse is not None and mse >= .5:
            result["hechos"].append("alcanzó_al_menos_medio_R_y_cerró_en_pérdida")
            result["hipótesis"].append("beneficio_flotante_desaprovechado")
        if features.get("h1_direction") == features.get("h4_direction") == -features.get("side", 0):
            result["hipótesis"].append("contexto_direccional_desfavorable")
    return result


def recovery_links(records):
    """Subsequent observed signals within the original horizon, never a delayed fill of a stale signal."""
    blocked={"lote_mínimo","régimen","contexto","costos","exposición","señal_opuesta",
             "ventana_vencida","espera_confirmación"}
    tradable=defaultdict(dict)
    for r in records:
        if r["action"] not in ("accepted","SIMULATE","ACCEPT") or r["origin"]=="demo_decision":
            continue
        if r["origin"]=="mt5_demo_fill" and not r["outcome"].get("broker_report",{}).get("entry_deals"):
            continue
        channel="historical" if r["origin"]=="historical_replay" else "prospective"
        k=(channel,r["symbol"],r["context"].get("side"))
        tradable[k][r["signal_ms"],r["id"]]=r
    series={k:sorted(v) for k,v in tradable.items()}
    found={}
    for r in records:
        if r["reason"] not in blocked:
            continue
        f=r["context"]
        horizon=7*86400000 if r["arm"]==B1 else (f.get("hold_bars") or 0)*(f.get("minutes") or 0)*60000
        channel="historical" if r["origin"]=="historical_replay" else "prospective"
        k=(channel,r["symbol"],f.get("side"))
        stamps=series.get(k,[])
        i=bisect_right(stamps,(r["signal_ms"],chr(0x10ffff)))
        if i<len(stamps) and stamps[i][0]<=r["signal_ms"]+horizon:
            other=tradable[k][stamps[i]]
            found[(channel,r["id"])]=dict(id=r["id"],subsequent_id=other["id"],origin=other["origin"],
                initial_reason=r["reason"],arm=r["arm"],later_arm=other["arm"],symbol=r["symbol"],
                delay_min=(other["signal_ms"]-r["signal_ms"])/60000,
                classification="nueva_señal_misma_estrategia" if other["arm"]==r["arm"] else "nueva_señal_otra_estrategia")
    return list(found.values())


def fresh_candidates(since):
    sources = (ROOT/"evolution20/results/shadow.sqlite3", ROOT/"specialist_lab/prospective/memory.sqlite3")
    for path in sources:
        with closing(readonly(path)) as db:
            for r in db.execute("SELECT * FROM opportunities WHERE signal_ms>=? ORDER BY sealed_ms", (since,)):
                f = obj(r["features"])
                yield f, obj(r["cost"]), dict(r), path.parent.parent.name
    with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as db:
        for r in db.execute("SELECT * FROM opportunities WHERE origin='demo' AND decision_ms>=?", (since,)):
            f, ticket = obj(r["features"]), obj(r["ticket"])
            stamp = ticket.get("signal_ms") or f.get("time")
            if not stamp or stamp < since:
                continue
            f.update(signal_ms=stamp, minutes=f.get("minutes") or 60)
            if r["strategy"].startswith("B1-NE") and ticket.get("stop") and ticket.get("entry_price") and ticket.get("deadline_ms"):
                gap = abs(ticket["stop"] - ticket["entry_price"])
                if gap and ticket.get("target") and ticket.get("fill_ms"):
                    f.update(stop_distance=gap,target_r=abs(ticket["target"]-ticket["entry_price"])/gap,
                             hold_bars=(ticket["deadline_ms"]-ticket["fill_ms"])/3600000)
            yield f, {}, dict(id=r["id"],symbol=r["symbol"],strategy=r["strategy"],minutes=f["minutes"],
                              signal_ms=stamp,sealed_ms=r["decision_ms"],decision=r["decision"],technical=r["reason"]), "demo_decision"
