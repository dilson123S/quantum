from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import sqlite3
import sys

import numpy as np
import pandas as pd

from .context import enrich, exit_context

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
LAB = ROOT.parent / "data" / "experiments"
Q71 = LAB / "quantum_q71"
sys.path.insert(0, str(LAB / "quantum_q7"))
import replay


def now_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def connect(path=None):
    RESULTS.mkdir(exist_ok=True)
    c = sqlite3.connect(path or RESULTS / "memory.sqlite3", timeout=20)
    c.row_factory = sqlite3.Row
    c.executescript("""
    PRAGMA journal_mode=WAL;
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS opportunities (
      id TEXT PRIMARY KEY, origin TEXT NOT NULL CHECK(origin IN ('historical','hypothetical','demo')),
      symbol TEXT NOT NULL, strategy TEXT NOT NULL, version TEXT NOT NULL, decision_ms INTEGER NOT NULL,
      decision TEXT NOT NULL, reason TEXT NOT NULL, features TEXT NOT NULL, ticket TEXT NOT NULL,
      prediction TEXT, source TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS outcomes (
      id TEXT PRIMARY KEY REFERENCES opportunities(id), exit_ms INTEGER NOT NULL, details TEXT NOT NULL,
      diagnostic TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS events (
      source TEXT NOT NULL,title TEXT NOT NULL,event_ms INTEGER NOT NULL,available_ms INTEGER NOT NULL,
      publication_ms INTEGER,kind TEXT NOT NULL,PRIMARY KEY(source,title,event_ms));
    CREATE TABLE IF NOT EXISTS feed_status (source TEXT PRIMARY KEY, fetched_ms INTEGER,status TEXT);
    """)
    return c


@lru_cache(maxsize=8)
def market(symbol):
    bars = pd.read_pickle(replay.Q5/"market"/symbol/"complete.pkl").sort_values("time")
    return market_features(bars, replay.SPECS[symbol]["point"])

def market_features(bars,point):
    features = replay.engine.prepare_features(bars, point)
    bars = bars.set_index("time")
    bars.index += replay.H
    upper = bars.high.shift().rolling(20).max()
    lower = bars.low.shift().rolling(20).min()
    features["breakout_up"] = bars.close > upper
    features["breakout_down"] = bars.close < lower
    features["failed_break"] = ((bars.high > upper) & (bars.close <= upper)) | ((bars.low < lower) & (bars.close >= lower))
    relative = features.atr / bars.close
    past = relative.shift().rolling(100)
    features["volatility"] = np.select([relative > past.quantile(.8),relative < past.quantile(.2)],["alta","baja"],default="normal")
    features["previous_regime"] = features.regime.shift()
    features["wide_bar"] = (bars.high-bars.low) > 3 * features.atr.shift()
    features["exhaustion_candidate"] = features.wide_bar & (abs(bars.close-bars.open) < .25*(bars.high-bars.low))
    return enrich(features,bars)


def clean(values):
    return {k: None if pd.isna(v) else v.item() if isinstance(v,np.generic) else v for k,v in values.items()}


def diagnose(ticket, features, outcome):
    side=ticket.get("side")
    stop,entry,target=(ticket.get(k) for k in ("stop","entry_price","target"))
    geometry=None if side not in (-1,1) or None in (stop,entry,target) else side*(entry-stop)>0 and side*(target-entry)>0
    aligned=None if side not in (-1,1) or features.get("macro") is None else features["macro"]==side
    regime=features.get("regime")
    checks=dict(gate=features.get("gate"),aligned_h4=aligned,protection_geometry=geometry,
                nonexpansion=regime!="expansión" if regime else None)
    if "side" in features:
        checks["signal_direction"]=features["side"]==side
    if "warm" in features:
        checks["history_ready"]=features["warm"]
    labels=[]
    hypotheses=[]
    if any(v is False for v in checks.values()):
        labels.append("BAD_ENTRY")
    after=outcome.get("exit_regime")
    if regime and after and after!=regime:
        labels.append("REGIME_CHANGE")
        hypotheses.append("Comparar el valor incremental de anticipar transiciones en señales posteriores.")
    false_break=outcome.get("failed_break_after_entry")
    if false_break:
        labels.append("FALSE_BREAKOUT")
        hypotheses.append("Contrastar el retorno al nivel de ruptura en ventanas temporales posteriores.")
    error=outcome.get("technical_error") or (outcome.get("execution") or {}).get("verified_error")
    if error:
        labels.append("EXECUTION_ERROR")
    start=ticket.get("fill_ms") or ticket.get("decision_ms") or features.get("time")
    decision=ticket.get("decision_ms") or start
    end=outcome.get("exit_ms")
    events=[e for e in features.get("events") or [] if start is not None and end is not None
            and e.get("source") and e.get("at",e.get("available_ms",float("inf")))<=decision
            and start<=e.get("event_ms",-1)<=end]
    if events or outcome.get("verified_event_overlap"):
        labels.append("NEWS_EXPOSURE")
        hypotheses.append("Comparar operaciones expuestas a eventos con controles del mismo régimen.")
    risk=ticket.get("risk")
    net=outcome.get("net")
    fee,swap=outcome.get("fee"),outcome.get("swap")
    gross=outcome.get("gross")
    if gross is not None and net is not None:
        cost=gross-net
        basis="attribution from replay midpoint gross versus net"
    else:
        cost=fee-swap if None not in (fee,swap) else None
        basis="broker commission and net funding; entry estimates and exit spread excluded"
    if outcome.get("unexpected_cost_verified") or (cost is not None and risk and risk>0 and
            (cost>=.10*risk or (net is not None and net<0<net+cost))):
        labels.append("COST_IMPACT")
    mfe=outcome.get("mfe_usd")
    mae=outcome.get("mae_usd")
    if mfe is not None and net is not None and risk and risk>0 and mfe>=risk and mfe-net>=risk:
        labels.append("EXIT_INEFFICIENCY")
        hypotheses.append("Reproducir una salida alternativa después de alcanzar 1R y descontar sus costos.")
    if all(v is True for v in checks.values()) and not error and net is not None and net!=0:
        if net>0:
            labels.insert(0,"GOOD_WIN")
        elif not labels:
            labels.append("GOOD_LOSS")
    return dict(version=2,labels=labels or ["UNKNOWN"],confidence="reglas observadas" if all(
                v is not None for v in checks.values()) else "evidencia parcial",
                rules_observed=list(checks.values()),aligned_h4=aligned,valid_stop_target=geometry,
                prior_market_regime=regime,exit_regime=after,spread_cost=outcome.get("spread"),
                exit_reason=outcome.get("reason"),known_news=features.get("events"),technical_error=error,
                available_before_entry=dict(checks=checks,market_regime=regime,events=features.get("events"),
                    momentum=features.get("momentum_3_closed_bars"),d1_trend=features.get("d1_trend_utc"),
                    exposure=features.get("correlated_exposure"),break_level=features.get(
                    "range_high_before_bar" if side==1 else "range_low_before_bar")),
                observed_after_entry=dict(exit_regime=after,exit_regime_bar_ms=outcome.get("exit_regime_bar_ms"),
                    failed_break=false_break,overlapping_known_events=events,reported_overlap=outcome.get("verified_event_overlap"),
                    cost_usd=cost,cost_basis=basis,cost_threshold_r=.10,execution=outcome.get("execution")),
                exit_management_evidence=dict(mfe=mfe,mae=mae,net=net,risk=risk,excursion_basis=outcome.get("excursion_basis"),
                    criterion="MFE >= 1R and giveback >= 1R; possible improvement requires executable replay"),
                alternative="La coincidencia temporal o excursión observada admite variación ordinaria del precio.",
                hypotheses=hypotheses,hypothesis=hypotheses[0] if hypotheses else None)


def save(c, key, origin, symbol, version, at, decision, reason, features, ticket, source, outcome=None, prediction=None):
    if features.get("time",at)>at:
        raise ValueError("Contexto posterior a la decisión")
    c.execute("INSERT INTO opportunities VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
              (key,origin,symbol,"B1-NE",version,at,decision,reason,encode(features),encode(ticket),encode(prediction) if prediction else None,source))
    if outcome is not None:
        if outcome["exit_ms"]<at: raise ValueError("Cierre anterior a la decisión")
        outcome["duration_s"]=(outcome["exit_ms"]-ticket.get("fill_ms",at))/1000
        c.execute("INSERT INTO outcomes VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING",
                  (key,outcome["exit_ms"],encode(outcome),encode(diagnose(ticket,features,outcome))))


def import_history(c):
    src=Q71/"outputs"/"robustness_closes.csv"
    df=pd.read_csv(src).query("scenario=='30s_x1'")
    for symbol, group in df.groupby("symbol"):
        book=market(symbol)
        for raw in group.to_dict("records"):
            r=clean(raw)
            key=f"Q71:30s_x1:{symbol}:{r['signal_ms']}"
            if c.execute("SELECT 1 FROM outcomes WHERE id=?",(key,)).fetchone(): continue
            f=clean(book.loc[r["signal_ms"]].to_dict())
            f.update(session_utc_hour=datetime.fromtimestamp(r["signal_ms"]/1000,timezone.utc).hour,events=None)
            ticket={k:r[k] for k in ("signal_ms","fill_ms","quote_ms","side","entry_price","stop","target","volume","risk","initial_balance")}
            out={k:r[k] for k in ("exit_ms","exit_price","reason","net","gross","r","spread","fee","slip","swap")}
            out.update(exit_context(f, book, r["exit_ms"]))
            # Mark-to-liquidation excursion from the same tick rule as the sealed replay.
            quote=replay.quote_pair(symbol,r["signal_ms"])[1]
            d=dict(ticket,symbol=symbol,status="accepted",signal_id=key,fee=r["fee"],bid=quote["bid"],ask=quote["ask"],
                   entry_mid=(quote["ask"]+quote["bid"])/2,deadline_ms=r["fill_ms"]+replay.engine.HORIZON,
                   initial_peak=r["initial_balance"],initial_max_drawdown=0.)
            spec=replay.SPECS[symbol]
            d["fill_equity"]=float(replay.engine.mark_values(d,spec,d["bid"],d["ask"]))
            d["gold"]=float(replay.gold_history().asof(r["signal_ms"]-replay.H)) if symbol!="XAUUSD" else d["entry_mid"]
            p=replay.mature(d,spec,r["exit_ms"])
            if not p["closed"] or not np.isclose(p["net"],r["net"]): raise ValueError(f"Replay discrepante {key}")
            out.update(mfe_usd=p["max_gain"],mae_usd=-p["min_gain"])
            save(c,key,"historical",symbol,"Q71:30s_x1",r["fill_ms"],"accepted","eligible",f,ticket,str(src),out)
    c.commit()


def import_shadow(c,predict=None):
    for path in sorted((Q71/"live"/"accounts").glob("*/*.sqlite3")):
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as src:
            sql="SELECT kind,data_json,trade_id FROM events WHERE kind IN ('SIGNAL_EVALUATED','POSITION_CLOSED') ORDER BY seq"
            for kind,data,sid in src.execute(sql):
                key=f"Q71:{path.parent.name}:{path.stem}:{sid}"
                obj=json.loads(data)
                if kind=="SIGNAL_EVALUATED":
                    if c.execute("SELECT 1 FROM opportunities WHERE id=?",(key,)).fetchone(): continue
                    d=obj["decision"]; f=obj["features"]
                    if f.get("time",0)>d["decision_ms"]: continue
                    # Retrospective imports must not backdate a newly generated forecast.
                    save(c,key,"hypothetical",path.stem,d["config_hash"],d["decision_ms"],d["status"],d["reason"],f,d,str(path))
                else:
                    row=c.execute("SELECT * FROM opportunities WHERE id=?",(key,)).fetchone()
                    if row:
                        out=obj["attribution"]
                        out.update(mfe_usd=out.get("max_gain"),mae_usd=-out["min_gain"] if "min_gain" in out else None)
                        save(c,key,"hypothetical",row["symbol"],row["version"],row["decision_ms"],row["decision"],row["reason"],json.loads(row["features"]),json.loads(row["ticket"]),row["source"],out)
    c.commit()


