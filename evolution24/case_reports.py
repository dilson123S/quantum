"""Publish paired case evidence and compact walk-forward forecasts for Command Center."""
from collections import Counter
import json
import math
import os
from pathlib import Path
import tempfile
import numpy as np
import pandas as pd
from .models import OUT
from .trajectories import IDS, NASDAQ

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT/"data/experiments"
E_FIELDS = ("action","context_action","eligible","expected_net_r","uncertainty_r","stop_probability",
            "target_probability","false_break_probability","context_expected_net_r","regime_compatibility",
            "entry_quality","version","training_cutoff_ms","support")
X_FIELDS = ("decision_ms","threshold_r","action","expected_hold_net_r","available_net_r","uncertainty_r",
            "retracement_probability","continuation_probability","incremental_hold_cost_r","eligible","version")


def key(r):
    return tuple(r[k] for k in IDS)


def clean(v):
    if hasattr(v,"item"):
        v = v.item()
    return None if isinstance(v,float) and not math.isfinite(v) else v


def take(r,fields):
    return {k:clean(r.get(k)) for k in fields}


def write(path, records, lines=False):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        if lines:
            for r in records:
                f.write(json.dumps(r,ensure_ascii=False,allow_nan=False)+"\n")
        else:
            json.dump(records,f,indent=2,ensure_ascii=False,allow_nan=False)
    os.replace(tmp,path)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def run():
    source=pd.read_pickle(ROOT/"evolution21/results/candidates.pkl").query("cost==1")
    money=source[source.arm.isin(("B1-NE/60",NASDAQ,"session_expansion/M15/USDJPY"))].set_index(IDS)
    e = pd.read_csv(OUT/"entry_walk.csv").query("cost==1")
    x = pd.read_pickle(OUT/"exit_walk.pkl").query("cost==1").sort_values("decision_ms")
    alternatives = pd.read_pickle(OUT/"entry_alternatives.pkl").query("cost==1")
    ea = {ids:list(d.to_dict("records")) for ids,d in alternatives.groupby(IDS)}
    xa = {ids:[take(row,X_FIELDS) for row in d.to_dict("records")] for ids,d in x.groupby(IDS)}
    forecasts = {}
    for r in e.to_dict("records"):
        ids = key(r)
        waits = [take(a,("action","tradable","net_r","fill_ms","exit_ms","label_ms","entry_price","stop","target"))
                 for a in ea.get(ids,[])]
        forecasts[ids] = dict(take(r,IDS),entry=take(r,E_FIELDS),exit=xa.get(ids,[]),entry_alternatives=waits)
    write(OUT/"historical_forecasts.jsonl",list(forecasts.values()),True)
    diagnoses=[json.loads(line) for line in (OUT/"diagnoses.jsonl").read_text(encoding="utf8").splitlines()]
    # Recompute added labels on every run and preserve underlying observed facts.
    for c in diagnoses:
        facts = c["facts"]
        hypothesis = set(c["hypotheses"])
        r = forecasts[key(c)]
        better = [a for a in r["entry_alternatives"] if a["tradable"] and a["net_r"] > c["net_r"]+.15]
        if c["net_r"]<0:
            if any(a["action"] in ("WAIT_PULLBACK","BETTER_PRICE") for a in better):
                hypothesis.add("Posible entrada tardía tras extensión del precio")
            if any(a["action"]=="WAIT_CONFIRM" for a in better):
                hypothesis.add("Posible entrada prematura")
            if (c.get("momentum") or 0)>1.5 and facts["price_mfe_r"]<.25:
                hypothesis.add("Posible agotamiento")
            if not (hypothesis-{"Causa indeterminada"}) and c.get("quality") is not None:
                hypothesis.add("Pérdida compatible con la variación normal de la estrategia")
        c["hypotheses"] = sorted(hypothesis)
        facts["signal_to_fill_seconds"] = (facts["fill_ms"]-c["signal_ms"])/1000
        facts["execution_evidence"] = "Replay hipotético con cotizaciones históricas"
        facts["market_context_asof_ms"] = c.get("bar_close_ms")
        facts["risk_evolution"] = "Stop y objetivo originales constantes hasta liquidación"
        m=money.loc[key(c)]
        facts["gross_per_lot"]=float(m.gross)
        facts["net_per_lot"]=float(m.net)
        facts["cash_risk_reserved_per_lot"]=float(m.unit_risk)
        for point in c["trajectory"]:
            point["remaining_price_risk_r"] = max(0.,point["r"]+1.)
        c["demonstrated_causes"] = (["Los costes convirtieron una ganancia bruta en pérdida neta"]
                                      if m.gross>0 and m.net<0 else [])
        for a in r["entry_alternatives"]:
            if not any(x["action"]==a["action"] for x in c["alternatives"]):
                c["alternatives"].append(dict(action=a["action"],decision_ms=c["decision_ms"],
                                    net_r=a["net_r"],tradable=a["tradable"],fill_ms=a["fill_ms"]))
    write(OUT/"diagnoses.jsonl",diagnoses,True)
    status=read(OUT/"training_status.json")
    status["pattern_counts"] = dict(Counter(h for c in diagnoses for h in c["hypotheses"]))
    write(OUT/"training_status.json",status)
    nominal = pd.read_pickle(OUT/"entry_labels.pkl").query("cost==1")
    session = nominal[nominal.symbol=="USDJPY"].groupby(["arm","session"]).net_r.agg(["size","sum","mean"]).reset_index()
    attribution=read(EXP/"atribucion_perdidas_lotaje_automatico_pre_evolution23.json")
    source=read(EXP/"capital_lote_minimo_pre_evolution23.json")
    scenarios = {}
    for capital in ("10000","20000"):
        rows=[v["scenarios"][capital+"_auto"] for v in source["results"]]
        scenarios[capital]=dict(Counter(v["reason"] for v in rows))
    # Reuse the original risk-blocked opportunity inventory; subsequent valid triggers need independent geometry.
    raw = pd.read_pickle(ROOT/"strategy_lab/results/signals.pkl")
    rejected = raw[(raw.strategy=="mean_reversion")&(raw.minutes==30)&(raw.symbol=="US Tech 100")&~raw.accepted]
    valid = nominal[nominal.arm==NASDAQ].sort_values("signal_ms")
    links = []
    for r in rejected.itertuples():
        deadline = int(r.signal_ms + r.minutes*r.hold_bars*60000)
        later=valid[(valid.signal_ms>r.signal_ms)&(valid.signal_ms<=deadline)&(valid.side==r.side)]
        if len(later):
            links.append(dict(blocked_signal_ms=int(r.signal_ms),later_signal_ms=int(later.iloc[0].signal_ms),
                              blocker=r.reason,deadline_ms=deadline))
    ledger=pd.read_csv(ROOT/"evolution22/results/portfolio_decisions.csv").query("policy=='core' and cost==1")
    write(OUT/"context_recovery.json",dict(
        context_usdjpy=session.to_dict("records"),
        evidence_usdjpy={c:{k:v for k,v in report["groups"].items() if "USDJPY" in k}
                         for c,report in attribution["results"].items()},
        explanation="USDJPY: entradas B1 distribuidas entre sesiones; la muestra de expansión M15 sólo opera Tokio. Comparar dentro de Tokio y considerar escasa muestra y distintas reglas.",
        min_lot_cases=len(source["results"]),min_lot_auto_scenarios=scenarios,
        prior_allocator_blockers=dict(ledger.reason.value_counts().items()),prior_allocator_capital_usd=7980.61,
        regime_context_blocks=dict(rejected.reason.value_counts().items()),
        subsequent_links=links,distinct_subsequent_signals=len(set(link["later_signal_ms"] for link in links)),
        eligibility="Se conserva el veto inicial. Una señal posterior con plan propio vuelve a pasar todos los controles del asignador.",
        prior_exit_study="data/experiments/prueba_salida_nasdaq_medio_r_pre_evolution23.json",
        recovered_cash_in_links=0,source="Archived original signals, core eligible paths and published minimum-lot capital audit."))
    print("Published",len(forecasts),"walk-forward case forecasts,",len(links),"later signal links.")


if __name__=="__main__":
    run()
