"""Read models for Evolution 2.4. Published model files and source journals are read-only."""
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json

from evolution24.memory import arm_name
from .access import ROOT
from .analytics import date_range, in_window, matches, result
from .data import MEM, dated, query


RESULTS = ROOT / "evolution24" / "results"
ORIGINS = {
    "historical_replay": "Histórico simulado",
    "prospective_hypothetical": "Prospectivo hipotético",
    "demo_decision": "Observación del ejecutor demo",
    "mt5_demo_fill": "Operación demo confirmada",
}
HISTORY = "historical_replay"
REASONS = {
    "missed_window": "Venció la ventana de entrada", "no_trigger": "Sin señal de entrada",
    "regime_veto": "Régimen incompatible", "insufficient_context": "Contexto insuficiente",
    "minimum_lot": "Lote mínimo fuera de presupuesto", "risk_budget": "Presupuesto de riesgo insuficiente",
    "risk_halt": "Pausa de riesgo", "daily_gate": "Límite diario", "symbol_occupied": "Instrumento ocupado",
    "stale_quote": "Cotización vencida", "technical_veto": "Filtro técnico", "reject_context": "Filtro contextual",
    "reject_technical": "Filtro técnico", "reject_cost": "Filtro de costos", "exposure": "Límite de exposición",
    "margin": "Margen insuficiente", "spread": "Spread fuera de presupuesto",
}


def published(filename):
    path = RESULTS / filename
    try:
        stat = path.stat()
    except FileNotFoundError:
        return [] if filename.endswith(".jsonl") else {}
    return _published(path, stat.st_mtime_ns, stat.st_size)


def capital_sections():
    import csv
    folder=ROOT/"evolution25/results"
    feed=folder/"observer.json"
    if not feed.is_file():
        return {}
    live=json.loads(feed.read_text(encoding="utf8"))
    audit=live.get("capture24",{})
    sections={"Capital & Profit Intelligence · observador 2.5":[dict(
        autoridad=live.get("authority"),heartbeat=live.get("utc"),pid=live.get("pid"),
        predicciones_selladas=sum(live.get("counts",{}).values()),entrenamiento=live.get("training",{}).get("status"),
        fallos=live.get("errors",{}))],
        "Cobertura de captura 2.4":[dict(motivo=k,registros=v) for k,v in audit.get("raw",{}).items()],
        "Decisiones económicas prospectivas":[dict(estrategia=r["arm"],instrumento=r["symbol"],estado=r["state"],
            acción=r["prediction"].get("action"),modelo=r["prediction"].get("version"),
            mejora_esperada_R=r["prediction"].get("expected_incremental_r")) for r in live.get("recent",[])]}
    deployment=folder/"deployment.json"
    forward=folder/"forward.json"
    if deployment.is_file() and forward.is_file():
        deployed=json.loads(deployment.read_text(encoding="utf8"))
        current=json.loads(forward.read_text(encoding="utf8"))
        worker=json.loads((ROOT/"evolution/results/observer.json").read_text(encoding="utf8"))
        supervisor=json.loads((ROOT/"evolution/results/supervision.json").read_text(encoding="utf8"))
        health=json.loads((ROOT/"evolution23/results/operations.json").read_text(encoding="utf8"))["status"]["salud"]
        sections["Ejecución demo y sincronización"]=[dict(versión=deployed["version"],cuenta=worker.get("connection"),
            ejecutor=worker.get("pid"),supervisor=supervisor.get("supervisor_pid"),heartbeat=worker.get("at_utc"),
            reloj=health.get("details",{}).get("clock") or health.get("unknown",{}).get("clock.status"),
            pendientes=worker.get("unresolved_intents"),errores=worker.get("errors"))]
        books=current["books"]
        sections["Champion B · MT5 demo conciliado"]=[{k:v for k,v in books["B"].items() if k!="first_fill"}]
        sections["Primera ejecución natural · MT5"]=[books["B"]["first_fill"]] if books["B"]["first_fill"] else []
        sections["Comparación prospectiva · carteras hipotéticas"]=[dict(cartera=k,**books[k]) for k in ("A","D")]
        sections["Frecuencia diaria demo observada"]=[dict(meta=n,observada=books["B"]["trades_per_calendar_day"],
            avance_pct=round(100*books["B"]["trades_per_calendar_day"]/n,2)) for n in (3,5,10)]
        sections["Admisiones y lotes virtuales"]=current["last_decisions"]
        evidence=current["learning"]
        sections["IA de entrada y contexto · incremental hipotético por unidad de riesgo"]=[evidence["entry_context"]]
        sections["Exit AI · resultado incremental frente a mantener"]=evidence.get("exit_pairs",[])
        sections["Entrenamiento prospectivo por estrategia"]=[dict(estrategia=k,**v) for k,v in live["training"]["by_arm"].items()]
        sections["Candidatos económicos por estrategia"]=current.get("candidates",[])
        sections["Versiones candidatas y último entrenamiento prospectivo"]=evidence["fits"]
        model=json.loads((folder/"profit_model.json").read_text(encoding="utf8"))
        sections["Aprendizaje 2.5 y autoridad"]=[dict(componente=k,actividad=v,campeón="2.5-B técnico",
            candidato=model["version"] if k in ("Entry AI","Context AI","Exit AI","Profit Intelligence") else None)
            for k,v in (("Entry AI","Predicción por señal"),("Context AI","Predicción contextual por señal"),
                ("Exit AI","Observación Nasdaq en umbrales reales"),("Profit Intelligence","Comparación con gestión técnica"),
                ("Capital Intelligence","Admisión y riesgo paralelo A/D"),("Experience Engine","Sellado y maduración"),
                ("Champion–Challenger",live["training"]["status"]))]
    for file,title,cols in [
        ("comparison.csv","Histórico simulado · comparación A–F",("capital","cost","mode","trades","net_usd","delta_usd","dd_pct","frequency")),
        ("frequency.csv","Histórico simulado · objetivos diarios",("capital","cost","cap","trades","frequency","net_usd","cost_usd","delta_usd"))]:
        path=folder/file
        if path.is_file():
            with path.open(encoding="utf-8-sig",newline="") as f:
                sections[title]=[{k:r[k] for k in cols if k in r} for r in csv.DictReader(f)]
    return sections


@lru_cache(maxsize=12)
def _published(path, modified, size):
    with path.open(encoding="utf-8-sig") as stream:
        if path.suffix == ".jsonl":
            return [json.loads(line) for line in stream if line.strip()]
        return json.load(stream)


def timestamp(name):
    path = RESULTS / name
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat() if path.is_file() else None


def reason_label(code, decision):
    for text in (str(code or "").lower(), str(decision or "").lower()):
        if text in REASONS:
            return REASONS[text]
        for key in ("stale_quote", "minimum_lot", "risk_budget", "symbol_occupied", "exposure", "margin", "spread"):
            if key in text:
                return REASONS[key]
    return "Aceptación registrada" if decision.lower() == "accepted" else "Motivo específico sin documentar"


def decision_rows(records):
    groups = {}
    for row in records:
        facts = json.loads(row.pop("features") or "{}")
        costs = json.loads(row.pop("cost") or "{}")
        ticket = costs.get("ticket") or {}
        decision = row["decision"] or ""
        code = ticket.get("reason") or facts.get("reason") or ticket.get("error") or costs.get("error")
        direction = facts.get("side", ticket.get("side"))
        if row["origin"] == "mt5_demo_fill":
            category = "Operación demo confirmada"
        elif row["accepted"]:
            category = "Señal aceptada"
        elif code == "no_trigger" or direction == 0:
            category = "Ausencia de señal"
        elif direction in (-1, 1) and (decision.upper().startswith("REJECT") or code == "regime_veto" or decision == "technical_veto"):
            category = "Señal bloqueada"
        else:
            category = "Señal sin verificar"
        if code == "eligible":
            code = decision
        reason = reason_label(code, decision)
        ref = dict(source=row["source"], id=row["id"], origin=row["origin"], código_original=code)
        # The same arm can be recorded by the executor and several observers.
        # Keep independently defined arms, evidence categories and directions separate.
        if row["signal_ms"] and row["origin"] in ("demo_decision", "prospective_hypothetical"):
            arm = arm_name(facts, row["strategy"], row["symbol"], facts.get("minutes"))
            key = (arm, row["symbol"], row["signal_ms"], category, direction)
        else:
            key = (row["source"], row["id"])
        if key not in groups:
            groups[key] = dict(**row, clasificación=category, motivo=reason, registros=0,
                               procedencia=ORIGINS.get(row["origin"],row["origin"]), referencias=[])
        item = groups[key]
        item["referencias"].append(ref)
        item["registros"] += 1
        item["motivo"] = " · ".join(dict.fromkeys([*item["motivo"].split(" · "), reason]))
        item["procedencia"] = " · ".join(dict.fromkeys([*item["procedencia"].split(" · "), ORIGINS.get(row["origin"],row["origin"])]))
    return list(groups.values())


def decisions(params):
    bounds = date_range(params)
    clauses, args = [], []
    for key in ("origin", "symbol", "strategy", "state"):
        if params.get(key):
            clauses.append(key + "=?")
            args.append(params[key])
    for bound, op in zip(bounds, (">=", "<")):
        if bound is not None:
            clauses.append("sealed_ms" + op + "?")
            args.append(bound)
    where = " where " + " and ".join(clauses) if clauses else ""
    rows = query(MEM, """select source,id,origin,symbol,strategy,state,decision,accepted,signal_ms,sealed_ms,
                      features,cost from experiences""" + where + " order by sealed_ms desc,source,id", args)
    rows = decision_rows(rows)
    needle = params.get("q", "").strip().casefold()
    if needle:
        rows = [r for r in rows if needle in str(r).casefold()]
    return result("Explorador de decisiones", "Experience Engine · observaciones agrupadas por barra",
                  rows, params, {}, dated((ROOT / MEM).stat().st_mtime * 1000))


def economics():
    validation = published("validation.json")
    scenarios = validation.get("scenarios", [])
    return validation, scenarios


def capital_name(scenario):
    capital = scenario.get("capital")
    if capital is None:
        return "Patrimonio demo sin verificar" if scenario.get("capital_label") == "demo" else "Sin capital documentado"
    value = f"{capital:,.2f}".replace(",", " ").replace(".", ",") + " USD"
    return "Patrimonio demo · " + value if scenario.get("capital_label") == "demo" else value


def capital_comparison(scenarios):
    rows = []
    for s in scenarios:
        for version, key in (("2.3", "baseline"), ("2.4", "challenger")):
            m = s.get(key) or {}
            rows.append(dict(capital=capital_name(s), versión=version, costo_pct=round(100*s["cost"]),
                             neto_usd=m.get("net_usd"), drawdown_pct=m.get("dd_pct"), ganadoras=m.get("wins"),
                             perdedoras=m.get("losses"), expectativa_usd=m.get("expectancy_usd"),
                             profit_factor=m.get("pf"), frecuencia_diaria=m.get("per_calendar_day"),
                             costos_usd=m.get("cost_usd"), ámbito="Replay histórico"))
    return rows


def strategy_groups(scenarios, params):
    if params.get("origin") not in (None, "", HISTORY) or any(params.get(k) for k in ("from","to")):
        return []
    rows = []
    for s in scenarios:
        if s["cost"] != 1:
            continue
        for group in s.get("groups", []):
            arm = group.get("arm") or ""
            row = dict(strategy=arm, symbol=group.get("symbol"), regime=group.get("regime"), capital=capital_name(s))
            if params.get("strategy") and params["strategy"].casefold() not in (arm.casefold(), arm.split("/")[0].casefold()):
                continue
            if any(params.get(k) and row[k] != params[k] for k in ("symbol","regime")):
                continue
            for label, key in (("2.3","baseline"),("2.4","challenger")):
                m = group.get(key) or {}
                rows.append(dict(**row, versión=label, operaciones=m.get("n"), neto_usd=m.get("net_usd"),
                                 ámbito="Replay histórico", ganadoras=m.get("wins"), perdedoras=m.get("losses")))
    return rows


def paired_results(scenarios):
    rows = []
    for s in scenarios:
        if s["cost"] != 1:
            continue
        p = s.get("paired") or {}
        rows.append(dict(capital=capital_name(s), pérdidas_evitadas=p.get("avoided_losses"),
                         convertidas_en_ganancia=p.get("converted_losses"), ganancias_sacrificadas_usd=p.get("sacrificed_profit_usd"),
                         beneficio_incremental_usd=p.get("delta_usd"), nuevas_operaciones=p.get("new_trades"),
                         nuevas_pérdidas=p.get("new_losses"), contribución_ia_usd=s.get("incremental_usd")))
    return rows


def validation_status(document):
    value = document.get("evaluation_status")
    if value == "walk_forward_research_only":
        return "Walk-forward histórico · uso experimental"
    return value or "Pendiente de publicación"


def historical_id(row):
    identity = json.dumps([row["arm"], row["symbol"], row["signal_ms"]], ensure_ascii=False)
    return hashlib.sha256(identity.encode()).hexdigest()


def historical_index():
    return [(historical_id(r), r) for r in published("diagnoses.jsonl")]


def case_row(row, source, ident, origin, time, net):
    return dict(id=ident, source=source, origin=origin, procedencia=ORIGINS.get(origin, origin),
                symbol=row.get("symbol"), strategy=row.get("arm") or row.get("strategy"), time=dated(time),
                signal_ms=time, regime=row.get("regime"), neto_r=net)


def autopsies(params):
    live = published("live.json")
    rows = [case_row(r, "evolution24_history", ident, HISTORY, r["signal_ms"], r.get("net_r"))
            for ident, r in historical_index()]
    for r in live.get("recent", []):
        origin = r.get("origin")
        if r.get("outcome") and origin != HISTORY:
            outcome = r["outcome"]
            rows.append(case_row(r, "evolution24_live", r["id"], origin, r["decision_ms"],
                                 outcome.get("net_r") if isinstance(outcome,dict) else None))
    # Preserve the original confirmed MT5 dossiers even before a 2.4 prediction exists.
    fills = query(MEM, "select source,id,origin,symbol,strategy,state,sealed_ms,outcome from experiences where origin='mt5_demo_fill'")
    for r in fills:
        out = json.loads(r["outcome"] or "{}")
        rows.append(case_row(r,r["source"],r["id"],r["origin"],r["sealed_ms"],out.get("net_r")))
    bounds = date_range(params)
    rows = sorted((r for r in rows if matches(r,params) and in_window(r["signal_ms"],bounds)),
                  key=lambda r:r["signal_ms"] or 0, reverse=True)
    return result("Autopsia de operaciones", "Replay histórico · experiencias prospectivas · operaciones demo conciliadas",
                  rows, params, {}, live.get("updated_utc") or timestamp("diagnoses.jsonl"))


def historical_detail(ident):
    row = next((r for key,r in historical_index() if key == ident), None)
    if row is None:
        raise KeyError("case")
    forecast = next((r for r in published("historical_forecasts.jsonl") if historical_id(r) == ident), {})
    alternatives = list(row.get("alternatives",[])) + list(forecast.get("entry_alternatives",[]))
    return dict(title=f"{row['symbol']} · {row['arm']}", source="Replay histórico · simulación",
                asof=dated(row["signal_ms"]), rows=[dict(régimen=row.get("regime"), sesión=row.get("session"),
                fold=row.get("fold"), resultado_neto_r=row.get("net_r"))], trajectory=row.get("trajectory",[]),
                alternatives=alternatives, sections={
                    "Entry AI · predicción walk-forward":[forecast["entry"]] if forecast.get("entry") else [],
                    "Exit AI · predicciones walk-forward":forecast.get("exit",[]),
                    "Hechos observados":[row.get("facts") or {}],
                    "Hipótesis":[{"hipótesis":v} for v in row.get("hypotheses",[])],
                    "Causas demostradas":[{"causa":v} for v in row.get("demonstrated_causes",[])]})


def live_detail(ident):
    live = published("live.json")
    row = next((r for r in live.get("recent", []) if r["id"] == ident), None)
    if row is None:
        raise KeyError("case")
    outcome = row.get("outcome") or {}
    checkpoints = row.get("alternatives") or []
    return dict(title=f"{row.get('symbol')} · {row.get('arm')}", source=ORIGINS.get(row.get("origin"),row.get("origin")),
                asof=dated(row.get("decision_ms")), rows=[{"id":ident,"acción_ejecutada":row.get("executed_action")}],
                trajectory=outcome.get("trajectory",[]) if isinstance(outcome,dict) else [],
                alternatives=[dict(time=dated(c["sealed_ms"]), nivel_r=c["level"], **(c.get("prediction") or {})) for c in checkpoints], sections={
                    "Contexto previo":[row.get("context")], "Predicción original sellada":[row.get("prediction")],
                    "Hitos originales observados":[row.get("trajectory") or {}],
                    "Acción del observador de origen":[{"decisión":row.get("source_action"),"estado":row.get("state")}],
                    "Diagnóstico":[row.get("diagnosis")], "Resultado posterior":[outcome]})


def adaptive(params):
    live = published("live.json")
    training = published("training_status.json")
    validation, scenarios = economics()
    history = published("diagnoses.jsonl")
    diagnosed = [r for r in history if r.get("net_r") is not None and r["net_r"] < 0]
    patterns = Counter(h for r in diagnosed for h in (r.get("hypotheses") or []))
    counts = live.get("counts") or {}
    tracking = live.get("training") or {}
    rows = []
    bounds = date_range(params)
    for r in live.get("recent", []):
        origin = r.get("origin")
        p = r.get("prediction") or {}
        row = dict(id=r["id"],source="evolution24_live",origin=origin,procedencia=ORIGINS.get(origin,origin),
                   symbol=r.get("symbol"),strategy=r.get("arm"),time=dated(r.get("decision_ms")),
                   recomendación=p.get("action"), expectativa_r=p.get("expected_net_r"), incertidumbre_r=p.get("uncertainty_r"),
                   revisiones_de_salida=len(r.get("alternatives") or []),
                   acción_ejecutada=r.get("executed_action"))
        if matches(row,params) and in_window(r.get("decision_ms"),bounds):
            rows.append(row)
    status = validation_status(validation)
    confidence = (training.get("validation") or {}).get("confidence")
    walk = sorted(published("historical_forecasts.jsonl"), key=lambda r:r["signal_ms"], reverse=True)
    historical_entry, historical_exit = [], []
    for f in walk:
        if not matches({"symbol":f["symbol"],"strategy":f["arm"],"origin":HISTORY},params) or not in_window(f["signal_ms"],bounds):
            continue
        case = {"id":historical_id(f),"source":"evolution24_history","symbol":f["symbol"],"strategy":f["arm"]}
        e = f.get("entry") or {}
        if e.get("eligible"):
            historical_entry.append(dict(time=dated(f["signal_ms"]), symbol=f["symbol"], acción=e.get("action"),
                expectativa_r=e.get("expected_net_r"), incertidumbre_r=e.get("uncertainty_r"),
                prob_sl=e.get("stop_probability"), prob_tp=e.get("target_probability"), **{k:case[k] for k in ("strategy","id","source")}))
        for x in f.get("exit",[]):
            if x.get("eligible"):
                historical_exit.append(dict(time=dated(x.get("decision_ms")), symbol=f["symbol"], acción=x.get("action"),
                    mantener_r=x.get("expected_hold_net_r"), prob_retroceso=x.get("retracement_probability"),
                    prob_continuación=x.get("continuation_probability"), **{k:case[k] for k in ("strategy","id","source")}))
    sections = {
        "Estado del aprendizaje":[dict(champion=tracking.get("champion","Evolution 2.3"), challenger=training.get("version") or "Evolution 2.4",
            autoridad=live.get("authority") or "Pendiente de lectura", seguimiento=live.get("status"),
            validación=status, confianza=confidence, muestras_de_entrada=training.get("entry_n"), muestras_de_salida=training.get("exit_n"))],
        "Entry AI · predicciones históricas walk-forward":historical_entry,
        "Exit AI · predicciones históricas walk-forward":historical_exit,
        "Seguimiento prospectivo":[dict(indicador=k,valor=v) for k,v in counts.items()],
        "Entrenamiento prospectivo":[dict(indicador=k,valor=v) for k,v in tracking.items()] if isinstance(tracking,dict) else [{"estado":tracking}],
        "Patrones en operaciones perdedoras · hipótesis históricas":[dict(hipótesis=k,operaciones=n) for k,n in patterns.most_common()],
        "Alternativas frente a Evolution 2.3 · replay histórico":paired_results(scenarios),
        "Evolución por ventana de entrenamiento":training.get("folds") or [],
        "Validación y confianza de los modelos":[dict(métrica=k,evidencia=v) for k,v in (training.get("validation") or {}).items()],
    }
    sections.update(capital_sections())
    recovery = live.get("recovery") or []
    sections["Oportunidades de mejora y recuperación"] = ([dict(motivo=k,**v) for k,v in recovery.items()]
                                                            if isinstance(recovery,dict) else recovery)
    sections["Auditoría de duplicados por motivo"] = [dict(motivo=k,registros=v.get("raw"),únicos=v.get("unique"),
                                                      repetidos=v.get("repeated")) for k,v in (live.get("duplicate_audit") or {}).items()]
    sections["Límites de la validación"] = [{"detalle":v} for v in validation.get("limitations",[])]
    return result("Adaptive Intelligence","Evolution 2.4 · Experience Engine y validación de cartera",rows,params,
                  sections,live.get("updated_utc") or timestamp("training_status.json"), version="2.4",
                  summary=dict(diagnosed_losses=len(diagnosed) if history else None,
                               diagnosed_trades=len(history) if history else None,entry_n=training.get("entry_n"),
                               exit_n=training.get("exit_n"),validation=status))


def research_sections():
    validation, scenarios = economics()
    recovery = published("context_recovery.json")
    context = [dict(strategy=r["arm"], sesión=r["session"], operaciones=r["size"], resultado_total_r=r["sum"],
                    expectativa_r=r["mean"]) for r in recovery.get("context_usdjpy",[])]
    mc = []
    for s in scenarios:
        for key, window in (("monte_carlo","Archivo completo"),("walk_forward_monte_carlo","Walk-forward")):
            stats=s.get(key) or {}
            if stats:
                mc.append(dict(capital=capital_name(s), costo_pct=round(100*s["cost"]), período=window,
                               simulaciones=stats.get("replications"), delta_p05_usd=stats.get("delta_p05_usd"),
                               delta_p95_usd=stats.get("delta_p95_usd"), prob_delta_negativo=stats.get("p_delta_negative")))
    return {"Comparación por capital y costos · replay histórico":capital_comparison(scenarios),
            "Alternativas emparejadas a costo base":paired_results(scenarios),
            "Monte Carlo por bloques · beneficio incremental":mc,
            "USDJPY por sesión y estrategia · trayectorias históricas":context,
            "Recuperación histórica":[dict(rechazos_estudiados_por_lote_mínimo=recovery.get("min_lot_cases"),
                vínculos_con_señales_posteriores=len(recovery.get("subsequent_links",[])),
                señales_posteriores_distintas=recovery.get("distinct_subsequent_signals"),
                beneficio_recuperado_por_vínculos=recovery.get("recovered_cash_in_links"))] if recovery else [],
            "Validación económica 2.4":[dict(estado=validation_status(validation),fecha=validation.get("generated_utc"),
                autoridad=validation.get("effective_authority"),oos_independiente=validation.get("independently_sealed_oos"))]}
