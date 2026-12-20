"""Informes operativos de Evolution. Las fechas de negocio corresponden a Bogotá."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
import json
import sqlite3

from evolution.reporting import metrics, publish
from evolution.demo_live import PILOT, TOKYO
from evolution.market_status import quote_diagnostic
from evolution22.status import ROOT, readonly
from .experience import DB, OUT
from .learning import paired

BOGOTA = timezone(timedelta(hours=-5), "America/Bogota")
REPORTS = OUT / "reports"
LIVE = ROOT / "evolution/runtime/demo-live.sqlite3"
ONE_DAY = timedelta(days=1)


def previous_usdjpy_note(path):
    """Preserve only the prior day's published observation, never a later tick."""
    if not path.is_file():
        return ""
    for line in reversed(path.read_text(encoding="utf8").splitlines()):
        if line.startswith("USDJPY B1-NE del 11 de diciembre a las 14:00 ·"):
            return "\n\n"+line
    return ""


def unpack(value):
    return json.loads(value) if value else {}


def ms(dt):
    return int(dt.timestamp() * 1000)


def local(stamp):
    return datetime.fromtimestamp(stamp / 1000, BOGOTA)


def number(value):
    return "sin muestra" if value is None else f"{value:.2f}"


def entry_funnel(db,start,stop):
    rows=db.execute("""select strategy,origin,count(*) as n,
        sum(case when json_extract(features,'$.side') in (-1,1) then 1 else 0 end),
        sum(case when json_extract(cost,'$.ticket.reason')='missed_window' then 1 else 0 end)
        from experiences where source='evolution' and origin in ('demo_decision','mt5_demo_fill')
        and sealed_ms>=? and sealed_ms<? group by strategy,origin order by strategy,origin""",(start,stop))
    return table(["Estrategia","Origen","Registros","Con dirección técnica","Fuera de ventana"],list(rows))


def table(headings, rows):
    def line(values):
        return "| " + " | ".join(str(x).replace("|", r"\|").replace("\n", " ") for x in values) + " |"
    return "\n".join([line(headings), line(["---"] * len(headings)), *map(line, rows)])


def ledger(live, start, stop):
    entries, closed = [], []
    for row in live.execute("select candidate,symbol,signal,packet,report from intents where report is not null"):
        report = unpack(row["report"])
        if not report.get("entry_deals"):
            continue
        when = report.get("entry_time_ms")
        if when and start <= when < stop:
            entries.append(row["candidate"])
        end = report.get("exit_time_ms")
        if report.get("state") != "CLOSED" or not report.get("exit_deals") or not end or not start <= end < stop:
            continue
        net = report["diagnostics"].get("realized_net")
        risk = unpack(row["packet"]).get("risk")
        closed.append(dict(end=end, strategy=row["candidate"], symbol=row["symbol"], id=row["signal"],
                           net=net, r=net / risk if net is not None and risk and risk > 0 else None))
    return entries, sorted(closed, key=lambda r: (r["end"], r["id"]))


def evidence(db, start, stop):
    counts = defaultdict(Counter)
    rejects, failures, hypotheses, versions = Counter(), Counter(), Counter(), Counter()
    for r in db.execute("""select * from experiences where origin!='historical_replay' and
          ((sealed_ms>=? and sealed_ms<?) or (end_ms>=? and end_ms<?))""", (start, stop, start, stop)):
        origin = "decisiones demo" if r["origin"] in ("demo_decision", "mt5_demo_fill") else "hipotéticas"
        key = (r["source"], origin)
        if start <= r["sealed_ms"] < stop:
            counts[key]["sellos"] += 1
            features, prediction, cost = map(unpack, (r["features"], r["prediction"], r["cost"]))
            ticket = cost.get("ticket") or {}
            session = ticket.get("reason") or quote_diagnostic(r["symbol"], ticket.get("error"), r["sealed_ms"])
            if not r["accepted"]:
                if r["source"] == "evolution":
                    reason = session or ("technical_error" if ticket.get("error") else r["decision"])
                else:
                    detail = (cost.get("reason") if r["decision"] == "REJECT_COST" else
                              features.get("reason") if "technical" in r["decision"].lower() else None)
                    reason = " / ".join(filter(None, (r["decision"], detail)))
                rejects[(*key, reason)] += 1
            reference = (prediction.get("reference_models") or {}).get("reason") or ""
            adaptive = prediction.get("adaptive22") or {}
            errors = [ticket.get("error"), prediction.get("error"), adaptive.get("error")]
            if session and session.startswith("market_closed_"):
                errors[0] = None
            if "NoneType" in reference or "error" in reference.lower():
                errors.append(reference)
            if ticket.get("reason") == "technical_error" and not any(errors):
                errors.append("technical_error")
            for error in set(str(e) for e in errors if e):
                failures[(r["source"], r["symbol"], error)] += 1
            for name in ("entry", "context"):
                model = adaptive.get(name) or {}
                if model.get("version"):
                    versions[(name, model["version"], (model.get("challenger") or {}).get("version", "sin versión distinta sellada"))] += 1
        if r["end_ms"] and start <= r["end_ms"] < stop and r["state"] in ("MATURE", "CLOSED"):
            counts[key]["maduras"] += 1
            counts[key]["elegibles"] += int(bool(r["eligible"]))
            for item in unpack(r["diagnosis"]).get("hipótesis", []):
                hypotheses[(r["source"], item)] += 1
    return counts, rejects, failures, hypotheses, versions


def training_log():
    # Los registros 2.1 y de evaluación retienen solo el último ajuste. Archivar las observaciones fechadas.
    def read(path):
        return json.loads((ROOT / path).read_text(encoding="utf-8-sig"))
    evaluation = read("evolution/results/models/evaluation.json")
    registry21 = read("evolution21/results/registry.json")
    registry22 = read("evolution22/results/intelligence_registry.json")
    events = [(ms(datetime.fromisoformat(evaluation["trained_at"])), "Evolution B1", evaluation["model_hash"],
               f"Evaluación histórica con {evaluation['observations']} observaciones"),
              (registry21["asof"], "Return Boost 2.1", registry21["challenger"],
               f"Ajuste con {registry21['origins']['historical']} históricas y {registry21['origins']['prospective']} prospectivas")]
    for item in registry22.get("decisions", []):
        if item.get("action") == "register_advisory_challenger":
            events.append((item["asof_ms"], "Entry / Context 2.2", item["version"],
                           f"Registro consultivo con {item.get('fit_ids')} de ajuste y {item.get('calibration_ids')} de calibración"))
    with closing(sqlite3.connect(REPORTS / "entrenamientos.sqlite3", timeout=10)) as db, db:
        db.execute("""create table if not exists entrenamientos(fecha integer,modelo text,version text,
                      detalle text, primary key(fecha,modelo,version))""")
        db.executemany("insert or ignore into entrenamientos values(?,?,?,?)", events)
        return db.execute("select * from entrenamientos order by fecha").fetchall()


def alertas(start, stop):
    path = OUT / "operations.sqlite3"
    if path.exists():
        with closing(readonly(path)) as db:
            if db.execute("select 1 from sqlite_master where type='table' and name='events'").fetchone():
                rows = db.execute("select at_ms,key,state,detail from events where at_ms>=? and at_ms<? order by at_ms,key", (start, stop))
                activity = [[local(t).isoformat(), key, state, detail] for t,key,state,detail in rows]
                return table(["Hora Bogotá", "Alerta", "Transición", "Detalle"], activity) if activity else "Sin transiciones documentadas en la ventana."
    return "Diario de alertas del supervisor aún sin registro disponible."


def local_section(begin, kind, limit):
    """Solo lee el informe publicado. Un hueco de telemetría nunca indica cero trades."""
    folder = REPORTS / "local"
    if not folder.is_dir():
        return ""
    link = "[Seguimiento acumulado y disponibilidad](local/actual.md)"
    if (folder / "conversion.md").is_file():
        link += " · [Conversión de propuestas y flotantes](local/conversion.md)"
    if kind != "diario":
        return link + " · Serie acumulada independiente de esta ventana."
    name = str(begin.date())
    try:
        d = json.loads((folder / (name + ".json")).read_text(encoding="utf-8"))
        if d["start"][:10] != name:
            raise ValueError("día de informe distinto")
        age = (limit - datetime.fromisoformat(d["until"])).total_seconds()
        flag = " · Corte incompleto" if age > 600 else ""
        summaries = [("Demo D002", d["demo"]["Hybrid V1 Flexible · D002"]),
                     ("Virtual · NanoJev V1 original", d["native"]["NanoJev V1"])]
        summaries.extend(("Virtual · " + k, v) for k, v in d["competition"].items()
                         if k.endswith("· Flexible"))
        rows = [[k, m["fills"], m["closed"], number(m["net"]), number(m["hours"]),
                 number(m["per_day"]), number(m["per_session"]), number(m["per_hour"])]
                for k, m in summaries]
        return "\n\n".join(["## Seguimiento local · Quantum y NanoJev",
            f"[Detalle del día](local/{name}.md) · {link} · Corte {d['until']}{flag}.",
            d.get("availability_note", "Consultar los permisos de entrada en el detalle local."),
            table(["Origen", "Entradas", "Cierres", "Neto USD", "Horas equivalentes", "Por día",
                   "Por sesión activa", "Por hora"], rows),
            "El día incluye las pausas del equipo. Las tasas activas usan entradas en cortes cubiertos. "
            "En la D002 las horas corresponden al canal neural. Cada libro conserva su inicio y ventana. "
            "Los resultados virtuales se presentan por separado."])
    except (OSError, ValueError, KeyError, TypeError):
        return link + " · Sin corte local verificable para este día."


def report(db, live, begin, end, now, kind, events):
    limit = min(end, now)
    start, stop = ms(begin), ms(limit)
    counts, rejects, errors, hypotheses, versions = evidence(db, start, stop)
    entries, closed = ledger(live, start, stop)
    valued = [r for r in closed if r["net"] is not None]
    values = metrics(valued) if len(valued) == len(closed) else metrics([])
    p = [f"# Informe {kind} de Evolution · {begin.date()}",
         f"Ventana de Bogotá (UTC−05), desde {begin:%Y-%m-%d %H:%M} hasta {limit.isoformat(timespec='milliseconds')}, extremo final excluido. Estado {'cerrado' if end <= now else 'parcial'}.",
         local_section(begin, kind, limit),
         "## Ejecución demo confirmada por MT5 · Cuenta principal",
         f"{len(entries)} operaciones con entrada confirmada y {len(closed)} con cierre completo. El resultado se atribuye al cierre e incluye comisión, tasas y swap.",
         table(["Cierres valorados", "Neto USD", "DD realizado máximo USD", "PF", "Expectativa R por cierre", "Ganadores"],
               [[len(valued), number(values['net_usd']), number(values['realized_drawdown_usd']),
                 ('sin pérdidas' if values['gross_wins'] and values['gross_losses'] == 0 else number(values['profit_factor'])),
                 number(values['expectancy_r']), sum(r['net'] > 0 for r in valued)]]),
         "El DD mide la caída desde el máximo acumulado de los cierres de esta ventana. R usa el riesgo presupuestado de la orden. El indicador de capital flotante requiere otra serie.",
         "### Frecuencia por estrategia y objetivos diarios de 5 y 10 operaciones"]
    by_entry = Counter(entries)
    by_exit = Counter(r["strategy"] for r in closed)
    authority = live.execute("select since,candidate from authority where id=1").fetchone()
    authorized = datetime.fromisoformat(authority["since"]).astimezone(BOGOTA) if authority else None
    p.append(f"Inicio de la autorización demo registrada: {authorized.isoformat() if authorized else 'sin registro'}.")
    daily = []
    profitable_days = winning_days = complete_days = 0
    day = begin
    while day < limit:
        if authorized and day + ONE_DAY > authorized:
            trades = [r for r in closed if local(r["end"]).date() == day.date()]
            wins = sum(r["net"] is not None and r["net"] > 0 for r in trades)
            net = sum(r["net"] for r in trades) if all(r["net"] is not None for r in trades) else None
            partial = day < authorized or day + ONE_DAY > limit
            complete_days += int(not partial)
            positive = len(trades) >= 5 and net is not None and net > 0
            profitable_days += int(positive)
            winning_days += int(wins >= 5)
            state = "parcial" if partial else "completa"
            if day + ONE_DAY > now:
                state += " · provisional"
            opened=live.execute("""select count(*) from intents where json_array_length(report,'$.entry_deals')>0
                and json_extract(report,'$.entry_time_ms')>=? and json_extract(report,'$.entry_time_ms')<?""",
                (ms(day),ms(min(day+ONE_DAY,limit)))).fetchone()[0]
            daily.append([day.date(), state, opened, max(0,5-opened), max(0,10-opened), len(trades), max(0, 5-len(trades)), max(0, 10-len(trades)), number(net),
                          "sí" if positive else "pendiente", wins, max(0, 5-wins)])
        day += ONE_DAY
    strategies = set(by_entry) | set(by_exit)
    if daily:
        strategies.update((authority["candidate"], PILOT, TOKYO))
    if strategies:
        p.append(table(["Estrategia", "Entradas", "Cierres", "Entradas por jornada natural autorizada"],
                       [[s, by_entry[s], by_exit[s], number(by_entry[s]/len(daily) if daily else None)] for s in sorted(strategies)]))
        p.append("La frecuencia incluye jornadas naturales parciales. Los pilotos figuran para identificar su actividad aunque su permiso individual pueda estar inactivo.")
    p.append(table(["Día natural", "Ventana autorizada", "Entradas", "Faltan para 5 entradas", "Faltan para 10 entradas", "Cierres", "Faltan para 5 cierres", "Faltan para 10 cierres", "Neto cartera USD",
                    "≥5 cierres y neto cartera positivo", "Ganadoras individuales", "Faltan para 5 ganadoras"], daily)
             if daily else "Sin jornada natural bajo autorización demo en esta ventana.")
    if kind == "semanal":
        label = "provisional" if limit < end else "cerrado"
        p.append(f"Balance semanal {label}: {len(daily)} jornadas naturales bajo autorización, {complete_days} completas y "
                 f"{len(daily)-complete_days} parciales. Jornadas con cinco o más cierres y neto de cartera positivo: "
                 f"{profitable_days}. Jornadas con cinco o más operaciones individualmente ganadoras: {winning_days}.")
    if closed:
        p.append(table(["Cierre Bogotá", "Estrategia", "Símbolo", "Neto USD", "R", "Señal"],
                       [[local(r["end"]).isoformat(), r["strategy"], r["symbol"], number(r["net"]), number(r["r"]), r["id"]] for r in closed]))
    p.extend(["## Experiencias y etiquetas prospectivas",
              "Las altas usan la hora del sello. Las maduras y las elegibles usan la del cierre, incluso si el sello es anterior. Los observadores pueden registrar la misma señal. Cada fila conserva su origen.",
              table(["Fuente", "Modalidad", "Selladas", "Maduras", "Elegibles en su modelo"],
                    [[s, o, c["sellos"], c["maduras"], c["elegibles"]] for (s, o), c in sorted(counts.items())])
              if counts else "Sin experiencias selladas ni maduras en la ventana.",
              "### Evaluaciones y direcciones técnicas antes de la orden",
              entry_funnel(db,start,stop),
              "Una evaluación H1 sin disparo cuenta como revisión de vela. Los fills demo tienen su propia procedencia; la razón de motivos registrados sobre el total de esta tabla no mide la conversión de señales válidas a órdenes.",
              "## Rechazos por motivo",
              table(["Fuente", "Modalidad", "Motivo registrado", "Cantidad"], [[*k, n] for k, n in rejects.most_common()])
              if rejects else "Sin rechazos sellados.",
              "## Fallos observados",
              table(["Fuente", "Símbolo", "Detalle original", "Sellos"], [[*k, n] for k, n in errors.most_common()])
              if errors else "Sin fallos identificados en los sellos del período.",
              "### Alertas del supervisor", alertas(start, stop),
              "## Entrenamientos documentados"])
    fits = [[local(t).isoformat(), name, version, detail] for t, name, version, detail in events if start <= t < stop]
    p.append(table(["Fecha Bogotá", "Modelo", "Versión", "Alcance"], fits) if fits else "Sin eventos de ajuste fechados en las fuentes conservadas para la ventana.")
    p.extend(["## Campeón y aspirante",
              table(["Modelo", "Campeón sellado", "Aspirante sellado", "Sellos"], [[*k, n] for k, n in versions.most_common()])
              if versions else "Sin versiones Entry/Context selladas en el período."])
    # Reusar la comparación prequential sobre los cierres elegibles de esta ventana.
    db.execute(f"create temp view experiences as select * from main.experiences where end_ms >= {start} and end_ms < {stop}")
    try:
        pairs = paired(db)
    finally:
        db.execute("drop view temp.experiences")
    p.append(table(["Modelo", "Campeón", "Aspirante", "Pares", "Delta R", "Expectativa R", "DD R"],
                   [[r["model"],r["champion"],r["challenger"],r["n"],number(r["incremental_r"]),number(r["expected_r"]),number(r["drawdown_r"])] for r in pairs])
             if pairs else "Sin pares maduros elegibles de versiones distintas. El efecto económico incremental prospectivo sigue sin estimación.")
    p.extend(["## Hipótesis para contrastar",
              table(["Fuente", "Hipótesis del diagnóstico", "Cierres"], [[*k, n] for k,n in hypotheses.most_common()])
              if hypotheses else "Sin hipótesis diagnósticas asociadas a cierres en la ventana.",
              "Contrastar si las pérdidas evitadas por el aspirante superan las ganancias descartadas en nuevas etiquetas elegibles. Verificar la frecuencia objetivo en cierres demo y su neto, DD y costos por jornada.",
              "## Fuentes y cobertura",
              "Ejecución: evolution/runtime/demo-live.sqlite3, tabla intents, historial de deals reconciliados del sistema. Experiencias: evolution23/results/experience.sqlite3, tabla experiences. Cada observador conserva sus vetos originales. Los silencios del diario no acreditan disponibilidad continua.",
              "Alertas: evolution23/results/operations.sqlite3, tabla events. OPEN indica apertura y RESOLVED indica resolución.",
              "Entrenamientos: evolution/results/models/evaluation.json, evolution21/results/registry.json y decisiones fechadas de evolution22/results/intelligence_registry.json. El archivo local conserva cada evento observado. El ajuste inicial 2.2 carece de fecha de ejecución en el registro.",
              "El replay histórico tiene su propia ventana y sus métricas en evolution23/eur_informe.md y evolution23/exit_informe.md. Las simulaciones históricas y las experiencias hipotéticas quedan fuera del neto y de la frecuencia demo."])
    p.extend(continuous_summary(db, live, start, stop, valued))
    return "\n\n".join(p) + "\n"


def continuous_summary(db, live, start, stop, closed):
    _, cumulative = ledger(live, 0, stop)
    def financial(group):
        data=metrics(group)
        wins=sum(r["net"]>0 for r in group)
        losses=sum(r["net"]<0 for r in group)
        return [len(group),wins,losses,number(sum(r["net"] for r in group)),
                "sin pérdidas" if wins and not losses else number(data["profit_factor"]),
                number(data["expectancy_r"]),number(data["realized_drawdown_usd"])]
    headings=["Cierres","Ganadoras","Perdedoras","Neto USD","Profit Factor","Expectativa R","DD realizado USD"]
    parts=["## Resultado acumulado hasta el corte",table(headings,[financial(cumulative)])]
    groups=defaultdict(list)
    for r in closed:
        arm=r["strategy"].split("/")
        strategy=arm[1] if len(arm)==3 else r["strategy"]
        tf=arm[2] if len(arm)==3 else "M30" if strategy==PILOT else "M15" if strategy==TOKYO else "H1"
        groups[(r["symbol"],strategy,tf)].append(r)
    if groups:
        parts.extend(["## Rendimiento del período por instrumento, estrategia y temporalidad",
            table(["Instrumento","Estrategia","Temporalidad",*headings],
                  [[*key,*financial(rows)] for key,rows in sorted(groups.items())])])
    opens=[]
    for raw, in live.execute("select report from intents where report is not null"):
        r=unpack(raw)
        if r.get("entry_deals") and r["entry_time_ms"]<stop and (not r["exit_time_ms"] or r["exit_time_ms"]>=stop):
            opens.append([r["symbol"],r["candidate"],local(r["entry_time_ms"]).isoformat(),r["packet"]["risk"]])
    parts.extend(["## Posiciones demo abiertas al corte",table(["Instrumento","Estrategia","Entrada Bogotá","Riesgo inicial USD"],opens) if opens else "Ninguna."])
    with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem:
        veto=mem.execute("""select reason,count(*) from opportunities where origin='demo' and decision='rejected'
            and decision_ms>=? and decision_ms<? group by reason order by count(*) desc""",(start,stop)).fetchall()
    parts+=["## Motivos del diario del ejecutor demo",table(["Motivo","Oportunidades"],veto) if veto else "Sin rechazos.",
            f"Rechazos por lote mínimo en el período: {dict(veto).get('minimum_lot_exceeds_budget',0)}."]
    detail=[]
    for r in closed:
        e=db.execute("select reason,diagnosis,prediction,outcome from experiences where source='evolution' and id=? and state='CLOSED'",(r["id"],)).fetchone()
        if not e:
            detail.append([r["id"],"pendiente de sincronización","—","—","—","—","—"]);continue
        reason,diagnosis,pred,out=e
        d=unpack(out).get("broker_report",{}).get("diagnostics",{})
        detail.append([r["id"],reason," / ".join(unpack(diagnosis).get("hechos",[])),number(unpack(pred).get("expected_r")),
                       number(d.get("commission")),number(d.get("swap")),number(d.get("spread_cost_usd"))])
    parts.extend(["## Diagnóstico y costos por cierre",table(["Señal","Uso de la experiencia","Hechos","Predicción previa R","Comisión y tasas USD","Swap USD","Spread estimado USD"],detail) if detail else "Sin cierres."])
    rows=[]
    for arm,eligible in db.execute("""select strategy || coalesce('|'||json_extract(outcome,'$.broker_report.packet.exit_policy'),'') cohort,
        sum(eligible) from experiences where source='evolution' and origin='mt5_demo_fill'
        and id like 'demo:crypto:%' and state='CLOSED' and end_ms<? group by cohort""",(stop,)):
        last=db.execute("select max(n) from crypto_demo_reviews where arm=? and review_ms<?",(arm,stop)).fetchone()[0]
        rows.append([arm,eligible,last or 0,last+30 if last else 60])
    parts.extend(["## Aprendizaje cripto con resultados demo",table(["Especialista","Elegibles al corte","Última revisión (n)","Próxima revisión (n)"],rows) if rows else "Sin cierres cripto al corte."])
    with closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as shadow:
        if shadow.execute("select 1 from sqlite_master where name='smart_paths'").fetchone():
            pairs=shadow.execute("""select a.arm,a.policy,count(*),sum(a.net_unit-b.net_unit)
                from smart_paths a join smart_paths b on b.id=a.id and b.policy='ORIGINAL'
                where a.policy like 'STRUCT_%' and a.net_unit is not null and b.net_unit is not null
                and max(a.end_ms,b.end_ms)>=? and max(a.end_ms,b.end_ms)<?
                group by a.arm,a.policy""",(start,stop)).fetchall()
            parts.extend(["## Objetivos estructurales hipotéticos",
                table(["Especialista","Objetivo","Pares valorados","Diferencia USD por lote"],pairs)
                if pairs else "Sin comparaciones nuevas con ambos cierres valorados."])
        models=[]
        for model in "ABCDE":
            seals,trained=shadow.execute("""select count(*),sum(json_extract(votes,?)) from context_votes
                where seal>=? and seal<?""",(f"$.{model}.trained",start,stop)).fetchone()
            fits=shadow.execute("select count(*) from context_reviews where model=? and seal>=? and seal<?",(model,start,stop)).fetchone()[0]
            comparisons=shadow.execute("""select count(*),sum(h.net*( (json_extract(v.votes,?)>0) -
                (json_extract(v.votes,'$.A.r')>0))) from context_votes v join signals s using(id) join holdings h using(id)
                where h.book='Crypto' and h.state='CLOSED' and v.seal<s.entry_ms and s.exit_ms>=? and s.exit_ms<?
                and json_extract(v.votes,?)=1""",(f"$.{model}.r",start,stop,f"$.{model}.trained")).fetchone()
            models.append([model,"original congelado" if model=="A" else "consultivo",seals,trained or 0,fits,comparisons[0],number(comparisons[1])])
        from evolution26.market_intelligence import context_progress,labelled,clock_status,clock_detail,multi_progress,multi_objective_scores
        market_rows=clock_status(shadow,start,stop)
        details,multi,multi_a30=clock_detail(shadow,start,stop,additional_baseline=True)
        if multi_a30:
            parts.extend(["## Alternativas frente a la entrada individual M30, incluidas referencias técnicas desconocidas",
                table(["Política","Pares","Entradas","Ganadoras","Neto R cartera","Incremento frente a A30","Ganadoras sin señal técnica comprobada"],
                    [[k,v["episodes"],v["filled"],v["wins"],number(v["net_book_r"]),number(v["increment_book_r"]),v["wins_without_technical"]] for k,v in multi_a30.items()])])
        tracking=multi_progress(shadow,start,stop)
        if shadow.execute("select 1 from sqlite_master where name='directional_forecasts'").fetchone():
            audit=shadow.execute("""select h,count(*),count(distinct bound),
                sum(state='mature' and available<?),sum(state='coverage_gap' and available<?)
                from directional_forecasts where seal>=? and seal<? group by h order by h""",
                (stop,stop,start,stop)).fetchall()
            if audit:
                parts.extend(["## Predicción direccional consultiva sobre mercado nuevo",
                    table(["Horizonte min","Pronósticos","Instantes","Maduros","Brechas"],[list(r) for r in audit])])
            valued=shadow.execute("""select result from directional_choices where available>=? and available<?""",(start,stop))
            books=defaultdict(list)
            for body, in valued:
                outcomes=json.loads(body)
                for k,v in outcomes.items():
                    if v.get("net_usd") is not None and outcomes["A"].get("net_usd") is not None:
                        books[k].append((v["net_usd"],outcomes["A"]["net_usd"],v["state"]=="virtual"))
            if books:
                parts.extend(["## Selección de entradas con cartera virtual de referencia",
                    table(["Política","Pares","Entradas","Neto USD","Incremental USD","Ganadoras añadidas","Ganadoras sacrificadas"],
                    [[k,len(v),sum(z for a,b,z in v),number(sum(a for a,b,z in v)),number(sum(a-b for a,b,z in v)),
                      sum(a>0>=b for a,b,z in v),sum(a<=0<b for a,b,z in v)] for k,v in books.items()])])
        from evolution26.market_intelligence import strategic_daily,c_entry_daily
        from evolution26.k2_validation import daily as k2_daily
        audit=k2_daily(shadow,start,stop)
        if audit and audit["menus"]:
            parts.extend(["## Selección prospectiva con K2 como referencia",
                f"Menús sellados {audit['menus']}, con elección múltiple {audit['multi']}, pendientes {audit['pending']}. Resultados virtuales en R por unidad de riesgo. Las últimas columnas simulan capital compartido inicial de 8.000 USD por ventana, una plaza y lotaje contractual sobre episodios resueltos.",
                table(["Política","Entradas","Ganadoras","Neto R","R/oportunidad pareada","PF","DD R","Dir 1m","Dir 5m","Dir 15m","+0,25R primero","Sin +0,25R","Nuevas","Convertidas","Amplificadas","Sacrificadas","Pérdidas nuevas","150 % R","200 % R","Brechas","Entradas cartera","Neto cartera USD"],audit["rows"])])
        strategic=strategic_daily(shadow,start,stop)
        if strategic:
            parts.extend(["## Selección estratégica prospectiva · cartera virtual · bloques de 35 minutos",
                table(["Política","Bloques maduros","Entradas","Ganadoras","Neto USD","Ganadoras nuevas","Convertidas","Ganadoras originales perdidas","DD flotante USD"],
                    [[v["policy"],v["blocks"],v["filled"],v["wins"],number(v["net_usd"]),v["new_wins"],v["converted"],v["missed_original"],number(v["floating_dd"])] for v in strategic])])
        targets=multi_objective_scores(shadow,start,stop)
        trials=c_entry_daily(shadow,start,stop)
        if trials:
            parts.extend(["## Selector C · alternativas prospectivas con presupuesto común",
                table(["Alternativa","Oportunidades comparables","Entradas","Ganadoras","Ganadoras nuevas vs C","Ganadoras de C perdidas","Neto USD","Diferencia vs C USD"],
                    [[v["policy"],v["pairs"],v["filled"],v["wins"],v["new"],v["missed"],number(v["net"]),number(v["increment"])] for v in trials])])
        if targets:
            parts.extend(["## Objetivos predictivos M30 frente al mercado, anclas horarias",
                table(["Versión","Variante","Objetivo","Bloques","Pares","Pronóstico","Observado","Métrica","Error"],
                    [[r["version"],r["variante"],r["objetivo"],r["bloques"],r["pares"],number(r["pronostico"]),number(r["observado"]),r["metrica"],number(r["error"])] for r in targets])])
        if tracking:
            parts.extend(["## Seguimiento de observaciones multitemporales selladas durante el período",
                table(["Versión","Sellos","Instantes","Maduros","Pendientes","Excluidos","Maduros en anclas horarias","Sin señal técnica","Técnica desconocida","Calidad de pronósticos crudos","Calidad tras corrección"],
                      [list(r.values()) for r in tracking])])
        if details:
            parts.extend(["## Modelos de mercado por instrumento y horizonte · acumulado al corte",
                table(["Instrumento","Min","Versión","Sellos","Bloques elegibles","Faltan","Revisiones","Inferencias actualizadas","Acierto","Compra prevista / observada ATR"],
                [[r["instrumento"],r["min"],r["version"],r["sellos"],r["bloques"],r["faltan"],r["revisiones"],r["inferencias_actualizadas"],
                  number(r["acierto"]),number(r["pronostico_compra_atr"])+" / "+number(r["observado_compra_atr"])] for r in details])])
        if multi:
            parts.extend(["## Comparación multitemporal consultiva M30 del período",
                table(["Política","Pares","Entradas","Ganadoras","Neto R cartera","Incremento vs D","Nuevas ganancias","Pérdidas convertidas","Oportunidades ganadoras omitidas","Ganancias amplificadas R","Ganancias sacrificadas R","DD R"],
                [[k,v["episodes"],v["filled"],v["wins"],number(v["net_book_r"]),number(v["increment_book_r"]),v["new_wins"],v["converted"],
                  v["missed_profitable"],number(v["amplified_book_r"]),number(v["sacrificed_book_r"]),number(v["dd_book_r"])] for k,v in multi.items()])])
        if market_rows:
            parts.extend(["## Observaciones prospectivas de mercado independientes de las entradas",
                table(["Horizonte min","Sellos","Estados","Bloques puntuados","Brier","Sesgo de calibración","Neto virtual ATR por bloque","Revisiones"],
                    [[r["horizonte_min"],r["sellos"],r["estados"],r["bloques_evaluados"],number(r["brier"]),number(r["sesgo_calibracion"]),
                      number(r["neto_atr_por_bloque"]),r["revisiones_prospectivas"]] for r in market_rows])])
        scope_rows=[list(row.values()) for row in context_progress(shadow,labelled(shadow,stop),"prospective_shadow",stop)]
        parts+=["## Evidencia para candidatos contextuales",
                table(["Ámbito virtual","Experiencias","Bloques independientes","Próxima revisión","Bloques pendientes"],scope_rows) if scope_rows else "Aún no hay grupos maduros elegibles. Primera revisión con 60 y siguientes cada 30 nuevos."]
        recent=shadow.execute("""select scope,model,n,fit from context_reviews where seal>=? and seal<? order by seal,scope,model""",(start,stop))
        comparisons_rows=[]
        for scope,model,n,payload in recent:
            fit=unpack(payload)
            comparisons_rows.append([scope,model,n,fit["origin"],fit["holdout"],number(fit["incremental_r"])])
        parts+=["## Revisiones especializadas y compartidas del período",
                table(["Ámbito","Modelo","Grupos","Procedencia","Validación","Incremento medio R"],comparisons_rows)
                if comparisons_rows else "Sin revisiones contextuales nuevas en la ventana."]
        parts+=["## Modelos de contexto y aporte incremental hipotético",
                table(["Modelo","Función","Sellos","Predicciones entrenadas","Revisiones del período","Cierres comparables","Delta USD frente a A"],models)]
    with closing(readonly(ROOT/"evolution23/results/lifecycle.sqlite3")) as life:
        advice=life.execute("select count(*),count(distinct ticket) from decisions where origin='live_advisory' and sealed>=? and sealed<?",(start,stop)).fetchone()
        parts+=["## Salidas consultivas y reconstrucciones retrospectivas",
                f"{advice[0]} recomendaciones prospectivas en {advice[1]} operaciones distintas.",
                table(["Política virtual","Valoraciones","Neto hipotético USD"],life.execute("""select policy,count(net),round(sum(net),2)
                    from alternatives where exit_ms>=? and exit_ms<? group by policy order by policy""",(start,stop)))]
    if closed:
        late=sum(item[1] in ("late_close_with_host_gap","host_offline_at_horizon") for item in detail)
        if late:parts+=["## Recomendación operativa",f"Comprobar conectividad y encendido durante posiciones abiertas. {late} cierres del período coincidieron con una interrupción documentada."]
    parts.extend(economic_validation(db, start, stop, closed))
    return parts


INITIAL_FUNDING = {
    "BTCUSD/pullback/M5/1796586300000","ETHUSD/pullback/M15/1796586300000",
    "ETHUSD/pullback/M5/1796586300000","XRPUSD/pullback/M5/1796586300000",
    "BTCUSD/expansion/M5/1796586900000","ETHUSD/expansion/M5/1796586900000",
    "SOLUSD/expansion/M5/1796586900000",
}


def capture_reference():
    path=REPORTS/"auditoria_decisiones_entrada_2026-12-06.json"
    if not path.exists():return []
    audit=json.loads(path.read_text(encoding="utf8"));rows=[]
    cohort=audit["demo_summary"]["total"]
    rows.append(dict(origen="MT5 demo",politica="Gestión efectiva de los tickets",episodios=cohort["n"],
        entradas=cohort["n"],neto_usd=cohort["net"],pf=cohort["profit_factor"],incremento_usd=None))
    for name,summary in audit["paired_summary"].items():
        rows.append(dict(origen="Reconstrucción TIME60 pareada",politica=name,episodios=summary["episodes"],
            entradas=summary["n"],neto_usd=summary["net"],pf=summary["profit_factor"],incremento_usd=summary["increment_usd"]))
    return rows

def level_and_close_report(memory,src,life,start,stop):
    parts=["### Aceptación y retesteo del nivel roto · prueba prospectiva"]
    matched=[json.loads(row[0]) for row in src.execute("""select json_extract(body,'$.level_test.results')
        from entry_trials where json_type(body,'$.level_test.results')='object'
        and json_extract(body,'$.mature_ms')>=? and json_extract(body,'$.mature_ms')<?""",(start,stop))]
    if matched:
        rows=[]
        for name in ("immediate","accept","retest"):
            pairs=[(b["immediate"]["net_usd"],b[name]["net_usd"]) for b in matched]
            rows.append([name,len(pairs),sum(b[name]["lots"]>0 for b in matched),number(sum(v for _,v in pairs)),
                number(sum(v-a for a,v in pairs)),number(sum(max(0,max(0,a)-max(0,v)) for a,v in pairs))])
        parts.append(table(["Entrada","Episodios","Entradas","Neto virtual USD","Incremento USD","Ganancia sacrificada USD"],rows))
    else:parts.append("Sin episodios prospectivos comparables maduros en la ventana.")
    parts.append("### Primer CLOSE con cotización directa posterior · cierres demo")
    rows=[]
    trajectories=life.execute("select 1 from sqlite_master where name='bracket_paths'").fetchone()
    decisions=life.execute("select 1 from sqlite_master where name='decisions'").fetchone()
    for signal,out in memory.execute("""select id,outcome from experiences where origin='mt5_demo_fill'
            and state='CLOSED' and end_ms>=? and end_ms<?""",(start,stop)):
        r=json.loads(out).get("broker_report") or {}
        entries=r.get("entry_deals") or []
        if len(entries)!=1 or len(r.get("exit_deals") or [])!=1:continue
        q=src.execute("select at,quote_ms,body from entry_checks where id=? and stage='first_close_direct' order by at limit 1",
                      (str(entries[0]),)).fetchone()
        if q is None:continue
        seal,qt,raw=q;b=json.loads(raw);p=r["packet"]
        terms=p.get("contract") or {}
        receipt=life.execute("select details from cases where ticket=? and signal=? and state='CLOSED'",(entries[0],signal)).fetchone()
        if not receipt or not terms.get("trade_contract_size") or not r["entry_time_ms"]<seal<qt<=b["received"]<r["exit_time_ms"]:continue
        deals=json.loads(receipt[0]).get("receipts",[])
        if {v["ticket"] for v in deals}!=set(entries+r["exit_deals"]) or b["volume"]!=r["volume"]:continue
        actual=r["diagnostics"]["realized_net"];side=1 if p["side"]=="BUY" else -1
        price=b["bid"] if side==1 else b["ask"]
        alt=side*(price-r["diagnostics"]["executed_price"])*terms["trade_contract_size"]*b["volume"]+b["swap"]+sum(v["commission"]+v["fee"] for v in deals)
        scale=terms["trade_contract_size"]*b["volume"]
        stressed=alt-terms["point"]*scale if terms.get("point") else None
        bracket=life.execute("select state,gap,last_tick from bracket_paths where ticket=?",(entries[0],)).fetchone() if trajectories else None
        follow="pendiente"
        if bracket:
            follow=f"{bracket[0]} · brecha máx {bracket[1]} ms"
            if bracket[2]<qt:follow+=" · cobertura termina antes de la marca"
        context="sin lectura posterior"
        if decisions:
            later=[json.loads(v) for v, in life.execute("""select payload from decisions where ticket=? and origin='live_advisory'
                and sealed>? and sealed<? order by sealed""",(entries[0],qt,r["exit_time_ms"]))]
            if any(v.get("intact") and v.get("favorable") for v in later):context="recuperación observada"
            elif any(v.get("intact") is False for v in later):context="deterioro estructural observado"
            elif later:context="sin confirmación posterior concluyente"
        rows.append([entries[0],local(qt).isoformat(),number(actual),number(alt),number(alt-actual),
                     number((b["ask"]-b["bid"])*scale),number(stressed),number(max(0,max(actual,0)-max(alt,0))),
                     number(max(0,min(alt,0)-min(actual,0))),context,follow])
    parts.append(table(["Deal","Cotización Bogotá","MT5 USD","CLOSE virtual USD","Incremento USD","Spread USD incluido","Neto con 1 punto adverso USD",
                        "Ganancia sacrificada USD","Pérdida reducida USD","Estructura posterior observada","Trayectoria virtual del bracket"],rows) if rows else
                 "Sin cierres valorados con la captura específica posterior al primer aviso en esta ventana.")
    return parts

def economic_validation(memory,start,stop,closed):
    from evolution26.entry_precision import WINDOWS,summary,capture_summary,capture_progress,financing_progress
    from .lifecycle import SPEED_LEGS,THESIS_LEGS,_shared_episodes
    parts=["## Validación económica prospectiva"]
    for path in sorted(REPORTS.glob("verificacion_operativa_*.json")):
        audit=unpack(path.read_text(encoding="utf8"))
        if start<=audit["observed_ms"]<stop:
            parts.extend(["### Verificación operativa puntual",audit["observacion"]])
    with closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src, closing(readonly(ROOT/"evolution23/results/lifecycle.sqlite3")) as life:
        src.execute("begin");life.execute("begin")
        parts.extend(level_and_close_report(memory,src,life,start,stop))
        from evolution26.market_intelligence import joint_metrics
        joint=joint_metrics(src,start,stop)
        if joint:
            parts.append("### Comparación virtual de objetivos sobre la misma entrada y stop")
            states=dict(src.execute("select state,count(*) from joint_targets where seal>=? and seal<? group by state",(start,stop)))
            first=src.execute("""select arm,seal,fill_ms,state from joint_targets
                where seal>=? and seal<? order by seal,id limit 1""",(start,stop)).fetchone()
            parts.append("Estados de las oportunidades selladas en el período: "+str(states))
            if first:
                stamp=lambda t:datetime.fromtimestamp(t/1000,BOGOTA).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] if t else "pendiente"
                parts.append(f"Primera oportunidad {first[0]} · sello {stamp(first[1])} · entrada virtual {stamp(first[2])} · {first[3]}.")
            lots={key:(arm,entry,volume) for key,arm,entry,volume in memory.execute(
                """select id,strategy,entry_ms,json_extract(outcome,'$.broker_report.packet.volume') from experiences
                where origin='mt5_demo_fill' and entry_ms is not null""")} if memory.execute(
                "select 1 from sqlite_master where name='experiences'").fetchone() else {}
            matched=defaultdict(list)
            for arm,seal,raw_plan,raw_out in src.execute("select arm,seal,plan,outcome from joint_targets where completed>=? and completed<?",(start,stop)):
                linked=lots.get(json.loads(raw_plan)["demo_key"])
                if linked and linked[0]==arm and linked[1]>seal and linked[2]:
                    legs=json.loads(raw_out)["legs"]
                    for k in "ABCDE":
                        if all(legs[j]["net_unit_usd"] is not None for j in (k,"A")):
                            matched[k].append(linked[2]*legs[k]["net_unit_usd"])
            if matched:
                parts.append(table(["Objetivo","Tickets demo vinculados","Neto virtual USD con lotaje demo"],
                    [[k,len(values),number(sum(values))] for k,values in sorted(matched.items())]))
            parts.append(table(["Objetivo","Pares","Neto R","Expectativa R","PF","DD realizado R","Máx. retroceso flotante individual R",
                                "Capturadas","Perdidas frente a A","Pérdidas convertidas","Ganancia sacrificada R","Incremento R","Frecuencia diaria"],
                [[k,g["n"],number(g["net_R"]),number(g["expected_R"]),number(g["profit_factor"]),number(g["realized_drawdown_R"]),
                  number(g["max_intratrade_giveback_R"]),g["profitable_captured"],g["profitable_missed_vs_A"],g["losses_to_gains"],
                  number(g["gains_sacrificed_R"]),number(g["incremental_target_R"]),number(g["frequency_per_day"])]
                 for k,g in joint["policies"].items()]))
            parts.append(f"Experiencias completas {joint['mature_eligible']}. Revisiones entrenadas {joint['reviews']}.")
            if joint["daily_equity"]:
                parts.append(table(["Día Bogotá","Política","DD flotante muestreado R, entradas del día","Muestras","Valoraciones incompletas"],
                    [[str(date(1970,1,1)+timedelta(days=d)),k,number(dd) if n else None,n,g] for d,k,dd,n,g in joint["daily_equity"]]))
            if joint["exposure"]:
                parts.append(table(["Incumbente","Segunda oportunidad","Correlación firmada","Ambas (2R iniciales)",
                    "Incumbente (1R inicial)","Mitad por entrada (1R total)","Incremento segunda R"],
                    [[e["first"],e["second"],number(e["rho"]),number(e["both_R"]),number(e["keep_incumbent_R"]),
                    number(e["reserved_half_each_R"]),number(e["marginal_second_R"])] for e in joint["exposure"]]))
            parts.append(table(["Predicción","Pronósticos puntuables","Brier","Acierto"],[[k,joint[k]["n"],number(joint[k]["brier"]),
                number(joint[k]["accuracy"])] for k in ("direction","continuation","reach")]))
        signals,opportunities=src.execute("""select count(*),count(distinct symbol||'/'||ms)
            from signals where market='crypto' and seal>=? and seal<?""",(start,stop)).fetchone()
        parts.append(f"Se sellaron {signals} señales cripto en {opportunities} combinaciones distintas de instrumento y vela.")
        trials=[json.loads(b) for b, in src.execute("""select body from entry_trials where state='mature'
            and json_extract(body,'$.mature_ms')>=? and json_extract(body,'$.mature_ms')<? order by bound,id""",(start,stop))]
        parts.extend(["### Entradas A–H en carteras virtuales",
            table(["Política","Oportunidades","Entradas","Neto R","R por oportunidad","PF","DD R por orden de señal","Incremento R frente a A","Ganancias sacrificadas R"],
                [[x["policy"],x["episodes"],x["entries"],number(x["net_r"]),number(x["expectancy_per_episode"]),
                  number(x["pf"]),number(x["drawdown_r"]),number(x["increment_r"]),number(x["forgone_gain_r"])] for x in summary(trials)])
            if trials else "Sin cohortes A–H maduras en la ventana."])
        capture=capture_summary(trials)
        parts.append("### Captura de beneficios A–F · evaluación prospectiva virtual")
        parts.append("A técnica, B mejor precio fijo, C confirmación original, D ejecución contextual, E dirección/especialista/objetivo, F gestión sobre E. "
                     "R usa el presupuesto virtual común por oportunidad. El vencimiento de investigación depende del marco nativo.")
        if capture[0]["episodes"]:
            parts.append(table(["Política","Pares","Entradas","Neto R","Expectativa R","PF","DD por señal R","Incremento R",
                "Nuevas ganancias R","Pérdidas convertidas","Ganancias ampliadas R","Ganancia sacrificada R"],
                [[x["policy"],x["episodes"],x["entries"],*[number(x[k]) for k in ("net_r","expectancy_r","pf","dd_signal_r","increment_r","new_gains_r")],
                  x["converted"],number(x["amplified_r"]),number(x["sacrificed_r"])] for x in capture]))
        else:parts.append("Sin oportunidades A–F maduras y comparables en esta ventana. La rentabilidad incremental sigue pendiente.")
        parts.append(table(["Cohorte","Detectadas","Abiertas","Maduras","Bloques independientes","Próxima revisión","Último ajuste UTC (ms)","Campeón","Aspirante","Solicitud"],
            [[r.get(k) for k in ("cohorte","detectadas","abiertas","maduras","bloques_independientes","siguiente_revision",
                "ultimo_ajuste_ms","campeon","aspirante","solicitud")] for r in capture_progress(src,stop)]))
        parts.append("### Alternativas prospectivas de financiación al lote mínimo")
        parts.append(table(["Política","Pares valorados","Pares sin valorar","Neto USD","Incremento USD","Ganancias sacrificadas USD"],
            [[r["politica"],r["pares"],r["sin_valoracion"],number(r["neto_usd"]),number(r["incremental_usd"]),
              number(r["ganancias_sacrificadas_usd"])] for r in financing_progress(src,start,stop)]))
        if start<=1796604845036<stop:
            reference=capture_reference()
            if reference:
                parts.extend(["Referencia congelada de la auditoría del 6 de diciembre, fuera del P&L de la jornada.",
                    table(["Procedencia","Política","Episodios","Entradas","Neto USD","PF","Incremento USD"],
                    [[r["origen"],r["politica"],r["episodios"],r["entradas"],number(r["neto_usd"]),
                      number(r["pf"]),number(r["incremento_usd"])] for r in reference])])
        if trials:
            economic=[]
            for k in "ABCDEFGH":
                returns=[r["legs"][k]["result"]["net_r"] for r in trials]
                refs=[r["legs"]["A"]["result"]["net_r"] for r in trials]
                economic.append([k,sum(n>0 for n in returns),number(sum(max(n,0) for n in returns)),
                    sum(n>0 and ref<=0 for n,ref in zip(returns,refs)),
                    sum(n<=0 and ref>0 for n,ref in zip(returns,refs)),
                    number(sum(max(0,min(-ref,n-ref)) for n,ref in zip(returns,refs) if ref<0))])
            parts.append(table(["Entrada","Oportunidades rentables capturadas","Ganancias positivas R",
                "Rentables adicionales frente a A","Rentables desaprovechadas frente a A","Pérdida evitada frente a A en R"],economic))
        epoch=src.execute("select at from rejection_epochs where name='coverage'").fetchone() if src.execute(
            "select 1 from sqlite_master where name='rejection_epochs'").fetchone() else None
        if epoch and epoch[0]<stop:
            sealed=src.execute("""select count(*) from entry_trials where json_extract(plan,'$.version')>=2
                and seal>=? and seal<?""",(start,stop)).fetchone()[0]
            window_rows=[]
            for window in WINDOWS:
                pairs=[]
                for trial in trials:
                    leg=((trial.get("timing") or {}).get("legs") or {}).get(window,{})
                    # Missing observations and unpriced fills cannot be scored as abstentions.
                    outcome=leg.get("result") or {}
                    if outcome.get("common_r") is not None:
                        pairs.append((leg, outcome["common_r"],trial["legs"]["A"]["result"]["net_r"]))
                window_rows.append([window,len(pairs),sum(leg["status"]=="filled" for leg,_,_ in pairs),
                    number(sum(net-ref for _,net,ref in pairs) if pairs else None),
                    number(sum(max(0,max(ref,0)-max(net,0)) for _,net,ref in pairs) if pairs else None)])
            parts.extend(["### Ventanas posteriores a confirmación",
                f"{sealed} comparaciones nuevas selladas en la ventana del informe. El resultado se atribuye al período de maduración.",
                table(["Política","Pares maduros valorados","Entradas virtuales","Incremento frente a A en R","Ganancia sacrificada en R"],window_rows)])
        funding=[]
        funding_groups=defaultdict(list)
        initial_results=[]
        for ident,seal,state,body in src.execute("select id,seal,state,body from financing_trials where seal<? order by seal,id",(stop,)):
            f=json.loads(body);end=(f.get("outcome") or {}).get("end")
            # Settlement waits for archive coverage through the common horizon.
            priced_after=(f.get("leg",{}).get("ms") or seal)+61*60000
            valued=state=="mature" and end and max(priced_after,f.get("state_ms",0))<stop
            bucket="Siete originales" if ident in INITIAL_FUNDING else "Otras señales"
            if valued and ident in INITIAL_FUNDING:
                initial_results.append((f["hypothetical_usd"],f.get("economic_usd")))
            entered=f.get("leg",{}).get("ms")
            status=("madura" if valued else "vencida" if state=="expired" and f["signal_expiry"]<stop
                    else "sin precio" if state=="unpriced" and priced_after<stop else "abierta" if entered and entered<stop else "en espera")
            funding_groups[bucket].append((f["symbol"],f["signal_ms"],f["side"],status))
            if seal<start and not (valued and start<=max(priced_after,f.get("state_ms",0))):continue
            funding.append([ident,status,f["decision"],number(f["volume"]),number(f["estimated_debit"]),
                number(f.get("hypothetical_usd") if valued else None), number(f.get("economic_usd") if valued else None)])
        parts.extend(["### Financiación hipotética al lote mínimo contractual",
            table(["Cohorte acumulada al corte","Señales","Episodios instrumento/vela/lado","Ventanas simultáneas","Abiertas","Maduras","Vencidas","Sin precio","En espera"],
                  [[k,len(v),len({x[:3] for x in v}),len({x[1] for x in v}),
                    *[sum(x[3]==status for x in v) for status in ("abierta","madura","vencida","sin precio","en espera")]]
                   for k,v in sorted(funding_groups.items())]) if funding_groups else "Sin cohortes registradas.",
            table(["Oportunidad","Cobertura","Admisión económica","Lotes","Débito estimado USD","Referencia USD","Admisión económica USD"],funding) if funding else "Sin altas ni valoraciones en la ventana."])
        archived,linked=src.execute("""select count(*),count(t.id) from signals s
            left join financing_trials t on t.id=s.id and t.seal<?
            where s.reason='financing_window' and s.seal<?""",(stop,stop)).fetchone()
        parts.append(f"Archivo acumulado al corte: {archived} señales con rechazo por financiación, de las cuales {linked} tienen una trayectoria comparativa registrada.")
        if initial_results:
            positive=sum(max(0,x) for x,_ in initial_results)
            negative=sum(min(0,x) for x,_ in initial_results)
            policy=sum(y for _,y in initial_results) if all(y is not None for _,y in initial_results) else None
            parts.append(f"Cohorte original al corte: {len(initial_results)} referencias virtuales valoradas. "
                f"{sum(x>0 for x,_ in initial_results)} ganadoras (+{number(positive)} USD) y "
                f"{sum(x<0 for x,_ in initial_results)} perdedoras ({number(negative)} USD). "
                f"Suma al lote mínimo por señal {number(positive+negative)} USD. Admisión económica virtual {number(policy)} USD. "
                "Estas referencias pueden compartir exposición simultánea.")
        cohorts=defaultdict(list)
        for source,ident,arm,seal,end,policy,version,deals in memory.execute("""select source,id,strategy,sealed_ms,end_ms,
                coalesce(json_extract(outcome,'$.crypto_calibration.policy'),json_extract(outcome,'$.target')),
                json_extract(prediction,'$.version'),json_extract(outcome,'$.broker_report.entry_deals')
                from experiences where eligible=1 and end_ms<? and
                ((source='evolution' and origin='mt5_demo_fill' and state='CLOSED' and reason in
                ('eligible_crypto_demo_calibration','eligible_crypto_bracket_calibration'))
                or (source='rejection_reference' and origin='prospective_hypothetical' and state='MATURE'))
                order by sealed_ms,id""",(stop,)):
            cohorts[source,policy,version].append(dict(ticket=ident,seal=seal,end=end,deals=set(json.loads(deals or "[]"))))
        coverage=[]
        for (source,policy,version),samples in sorted(cohorts.items()):
            seen=set();unique=[]
            for row in samples:
                if row["deals"] & seen:continue
                seen.update(row["deals"]);unique.append(row)
            blocks=len(_shared_episodes(unique))
            first,second=blocks*3//5,blocks*4//5
            coverage.append(["Demo MT5" if source=="evolution" else "Referencia virtual de rechazo",policy,version,
                             len(unique),blocks,f"{first} / {second-first} / {blocks-second}"])
        if coverage:
            parts.extend(["### Cobertura del aprendizaje compartido al corte",
                table(["Procedencia","Objetivo de salida","Versión de la previsión","Experiencias elegibles","Intervalos sin solapamiento","Ajuste / selección / prueba¹"],coverage),
                "¹ Partición de los intervalos hasta el cierre de la etiqueta en memoria. El revisor amplía cada intervalo demo si una etiqueta alternativa madura después. "
                "Se requieren 60 experiencias iniciales y bloques compatibles suficientes para ajuste, selección y prueba. "
                "Un registro de cobertura por sí solo no acredita entrenamiento."])
            review_rows=[]
            for name,n,payload in life.execute("""select arm,n,payload from shared_reviews where arm not like '%/coverage'
                    and json_extract(payload,'$.reviewed_ms')>=? and json_extract(payload,'$.reviewed_ms')<?""",(start,stop)):
                fit=json.loads(payload)
                review_rows.append([name,n,len(fit["comparisons"]),len(fit["objective_comparisons"])])
            if review_rows:
                parts.append(table(["Revisión compartida fechada","Experiencias","Comparaciones económicas en prueba","Comparaciones por objetivo en prueba"],review_rows))
        gaps=life.execute("""select ticket,bar,seal from bracket_reviews where seal>=? and seal<?
            and json_extract(payload,'$.advice')='DATA_GAP' order by seal,ticket""",(start,stop)).fetchall() if life.execute(
                "select 1 from sqlite_master where name='bracket_reviews'").fetchone() else []
        if gaps:
            parts.extend(["### Revisiones sin vela M5 cerrada",
                table(["Deal de entrada","Cierre de vela esperado (Bogotá)","Ausencia registrada (Bogotá)"],
                      [[ticket,local(bar).isoformat(),local(seal).isoformat()] for ticket,bar,seal in gaps])])
        groups=defaultdict(list)
        for raw, in life.execute("""select body from profit_tracks where state='MATURE'
                and json_extract(body,'$.eligible')=1 and json_extract(body,'$.actual_end') is not null
                and coalesce(json_extract(body,'$.awaiting_broker'),0)=0
                and max(json_extract(body,'$.mature'),json_extract(body,'$.actual_end'))>=?
                and max(json_extract(body,'$.mature'),json_extract(body,'$.actual_end'))<?""",(start,stop)):
            tr=json.loads(raw);p=tr["policies"];risk=tr["terms"]["risk"]
            cohorts=[("gestión original",{k:k for k in "ABCDE"})]
            if tr.get("thesis"):cohorts.append(("tesis",THESIS_LEGS))
            if tr.get("reaction",{}).get("paired"):cohorts.append(("velocidad",SPEED_LEGS))
            for family,keys in cohorts:
                base=p[keys["A"]]["net"]
                for label,k in keys.items():
                    leg=p[k];groups[family,label].append(dict(end=leg["end"],net=leg["net"],r=leg["net"]/risk,
                        delta=leg["net"]-base, captured=max(0,leg["net"]),forgone=max(0,min(max(0,base),base-leg["net"]))))
        rows=[]
        for (family,label),obs in sorted(groups.items()):
            m=metrics(sorted(obs,key=lambda x:x["end"]))
            rows.append([family,label,len(obs),number(m["net_usd"]),number(m["expectancy_r"]),
                "sin pérdidas" if m["gross_wins"] and not m["gross_losses"] else number(m["profit_factor"]),
                number(m["realized_drawdown_usd"]),number(sum(x["delta"] for x in obs)),
                number(sum(x["captured"] for x in obs)),number(sum(x["forgone"] for x in obs))])
        parts.extend(["### Gestión virtual sobre entradas demo comparables",
            table(["Familia","Política","Tickets","Neto USD","Expectativa R","PF","DD realizado USD",
                   "Incremento vs A USD","Ganancias positivas USD","Ganancia sacrificada USD"],rows)
            if rows else "Sin pares de gestión maduros y elegibles."])
        predicted=defaultdict(list)
        different_horizon=[]
        reversals=[]
        for trade in closed:
            row=memory.execute("""select eligible,reason,prediction,outcome,sealed_ms from experiences
                where source='evolution' and id=? and origin='mt5_demo_fill' and state='CLOSED'""",(trade["id"],)).fetchone()
            if not row:continue
            eligible,reason,pred,raw,seal=row
            out=unpack(raw);pred=unpack(pred);broker=out.get("broker_report") or {}
            if not broker:continue
            ticket=broker["entry_deals"][0];packet=broker["packet"];arm=broker["candidate"]
            peak=broker.get("sampled_mfe_usd")
            if peak is not None and peak>0 and trade["net"]<0:
                reversals.append((peak,ticket,arm,trade["net"]))
            group=(arm,pred.get("version","sin versión"),packet.get("exit_policy") or "original")
            if eligible and seal<broker["entry_time_ms"] and pred.get("expected_r") is not None and trade["r"] is not None:
                if (out.get("crypto_calibration") or {}).get("forecast_target")=="original_TIME60_reference":
                    different_horizon.append((pred["expected_r"],trade["r"]))
                else:
                    predicted[group].append((pred["expected_r"],trade["r"]))
            parts.extend(close_autopsy(src,life,trade,broker,pred,seal,reason,eligible,stop))
        if reversals:
            parts.extend(["### Beneficio flotante seguido de pérdida al cierre",
                f"{len(reversals)} cierres en la ventana. Ordenados por excursión favorable muestreada. "
                "Las autopsias anteriores contienen la evidencia sellada y las comparaciones por ticket.",
                table(["Deal de entrada","Especialista","Máximo muestreado USD","Cierre MT5 neto USD"],
                    [[ticket,arm,number(peak),number(net)] for peak,ticket,arm,net in sorted(reversals,reverse=True)])])
        parts.extend(["### Calibración de expectativa frente a cierres demo elegibles",
            table(["Especialista","Modelo","Gestión","Pares","R prevista media","R realizada media","Sesgo realizado − previsto R","Error absoluto medio R"],
                [[*group,len(vals),number(sum(x for x,y in vals)/len(vals)),number(sum(y for x,y in vals)/len(vals)),
                  number(sum(y-x for x,y in vals)/len(vals)),number(sum(abs(y-x) for x,y in vals)/len(vals))]
                 for group,vals in sorted(predicted.items())]) if predicted else "Sin predicciones comparables selladas antes de entradas elegibles."])
        if different_horizon:
            n=len(different_horizon)
            parts.append(f"{n} cierres SL/TP tenían referencia TIME60. Media prevista TIME60 {sum(x for x,y in different_horizon)/n:.3f} R y media realizada SL/TP {sum(y for x,y in different_horizon)/n:.3f} R. Los horizontes difieren y se excluyen del error de calibración.")
    return parts


def close_autopsy(src,life,trade,b,pred,seal,reason,eligible,stop):
    arm=b["candidate"];packet=b["packet"];ticket=b["entry_deals"][0]
    entered=b["entry_time_ms"];closed=b["exit_time_ms"];net=trade["net"]
    side=1 if packet["side"]=="BUY" else -1
    move=side*(b["exit_price"]-b["diagnostics"]["executed_price"])
    direction="favorable" if move>0 else "adverso" if move<0 else "plano"
    before=pred if seal<entered else {}
    th=before.get("entry_thesis") or {};probe=before.get("shadow_confirmations") or {}
    thesis=th.get("reason") or arm
    parts=[f"### Autopsia demo · {arm} · deal {ticket}",
        f"Quantum abrió {packet['side']} por {thesis}. Sello previo {local(seal).isoformat() if before else 'sin cobertura'}. "
        f"El desplazamiento entre los precios ejecutados fue {direction}. Neto confirmado {number(net)} USD.",
        f"Máximo flotante observado {number(b.get('sampled_mfe_usd'))} USD. Diferencia hasta el neto final "
        f"{number(max(0,b['sampled_mfe_usd']-net) if b.get('sampled_mfe_usd') is not None and net is not None else None)} USD. "
        "El máximo corresponde a las muestras disponibles.",
        f"Evidencia de entrada disponible al decidir · {json.dumps(th.get('entry_evidence') or probe.get('specialized') or {},ensure_ascii=False)}."]
    trial=src.execute("""select state,body from entry_trials where id=? and seal<?""",
        (f"{arm}/{packet['bar_close_ms']}",entered)).fetchone()
    if trial and trial[0]=="mature" and json.loads(trial[1])["mature_ms"]<stop:
        comparison=json.loads(trial[1]);legs=comparison["legs"];baseline=legs["A"]["result"]["net_r"]
        best=max(v["result"]["net_r"] for v in legs.values())
        names=[k for k,v in legs.items() if v["result"]["net_r"]==best]
        parts.append(f"Mejor resultado de entrada al horizonte común · {', '.join(names)} con {number(best)} R, "
            f"incremento {number(best-baseline)} R frente a A. " +
            " / ".join(f"{k} {legs[k]['status']} ({legs[k].get('reason','sin motivo')})" for k in names)+".")
        for k in names:
            leg=legs[k]
            if leg["status"]!="filled":
                parts.append(f"{k} · abstención virtual ({leg.get('entry_reason','sin condición de entrada')}).")
                continue
            decision=leg.get("seal");fill=leg.get("ms")
            if decision is None or fill is None or decision>=fill:continue
            events=[v for v in comparison.get("events",[]) if v.get("seal",fill)<=decision]
            last=max(events,key=lambda x:x["seal"],default={})
            parts.append(f"{k} · sello {local(decision).isoformat()}, entrada hipotética {leg['plan']['entry']}, "
                f"condición {leg.get('entry_reason')}, nivel disponible {last.get('level')}, "
                f"confirmación {last.get('confirmed','sin muestra')}.")
    else:parts.append("Mejor entrada · comparación A–H pendiente o sin plan prospectivo previo para este ticket.")
    # The lifecycle adviser and the profit manager seal decisions in separate journals.
    # Keep the first actionable recommendation from each class, alongside the coverage.
    live_decisions=life.execute("""select sealed,payload from decisions where ticket=? and origin='live_advisory'
        and sealed>? and sealed<? order by sealed""",(ticket,entered,closed)).fetchall()
    first_actions={}
    for ts,payload in live_decisions:
        vote=json.loads(payload)
        if vote["advice"] in ("PROTECT","CLOSE"):
            first_actions.setdefault(vote["advice"],(ts,vote))
    parts.append(f"Ciclo de posición · {len(live_decisions)} evaluaciones consultivas selladas durante el ticket.")
    for action,(ts,vote) in first_actions.items():
        structure="intacta" if vote["intact"] else "vulnerada al cierre de M5"
        parts.append(f"{local(ts).strftime('%H:%M:%S')} Bogotá · {action}, estructura {structure}, "
            f"momentum direccional {number(vote['momentum_atr'])} ATR y marca observada {number(vote['pnl_usd'])} USD.")
        recovery=next(((stamp,json.loads(raw)) for stamp,raw in live_decisions
                       if stamp>ts and json.loads(raw).get("favorable")),None) if action=="CLOSE" else None
        if recovery:
            stamp,context=recovery
            parts.append(f"Tras ese aviso de cierre, la estructura y el momentum volvieron a ser favorables a las "
                f"{local(stamp).strftime('%H:%M:%S')} de Bogotá. Marca observada {number(context['pnl_usd'])} USD.")
    if b.get("sampled_mfe_usd",0) and net<0:
        pairs={k:json.loads(raw) for k,raw in life.execute("""select policy,details from alternatives
            where ticket=? and policy in ('TIME60','PROTECT','PARTIAL_1R','ATR_TRAIL','INVALIDATION')
            and exit_ms<? and net is not null order by version""",(ticket,stop))}
        if "TIME60" in pairs:
            keys=("TIME60","PROTECT","PARTIAL_1R","ATR_TRAIL","INVALIDATION")
            parts.append("Valoración virtual sobre la misma entrada y el horizonte de referencia de 60 minutos. "
                "Los importes incorporan el bid/ask y la comisión de estrés del modelo. "
                "La ausencia de valoración del parcial deja su contribución indeterminada.")
            parts.append(table(["Mantener USD","Proteger USD","Parcial +1R USD","Trailing ATR USD","Invalidación USD"],
                [[number(pairs.get(k,{}).get("net_with_fee_stress")) for k in keys]]))
    acts=[]
    for t,raw in life.execute("select seal,body from profit_votes where ticket=? and seal>? and seal<? order by seal",(ticket,entered,closed)):
        v=json.loads(raw)
        actions={k:a for k,a in v.get("actions",{}).items() if a in ("PROTECT","EXIT","PARTIAL")}
        if actions:acts.append((t,actions,v))
    if acts:
        t,actions,v=acts[0]
        parts.append(f"Primer voto accionable del gestor de beneficios · {local(t).isoformat()} {actions}. "
            f"Tesis {v.get('thesis',{}).get('state','sin registro específico')}, indicadores {v.get('reason')}, "
            f"momentum {number(v.get('closed',{}).get('momentum'))} ATR.")
    else:parts.append("Gestor de beneficios · sin voto accionable en su propio registro durante la operación.")
    row=life.execute("select state,body from profit_tracks where ticket=?",(ticket,)).fetchone()
    tr=json.loads(row[1]) if row else {}
    if tr.get("partial_history"):parts.append("El gestor empezó a seguir el ticket con la operación en curso. Su tramo inicial carece de cobertura prospectiva completa.")
    if row and row[0]=="GAP":parts.append("Una brecha en las cotizaciones impide validar el resultado hasta el final del bracket original.")
    if row and row[0]=="MATURE" and tr.get("mature",stop)<stop:
        policies=tr["policies"];best=max(p["net"] for p in policies.values())
        names=[k for k,p in policies.items() if p["net"]==best];base=policies["A"]["net"]
        for k in names:
            causal=next(((t,v) for t,actions,v in acts if k in actions and t<policies[k]["end"]),None)
            if causal:
                t,v=causal
                parts.append(f"Primera decisión sellada de {k} · {local(t).isoformat()}, "
                    f"{v['actions'][k]}, motivo {v.get('reason')}, tesis {v.get('thesis',{}).get('state','sin registro específico')}.")
        parts.append(f"Mejor gestión virtual observada · {', '.join(names)}, {number(best)} USD, "
            f"incremento {number(best-base)} USD sobre el bracket original. "
            f"Salidas que sacrificaron ganancias del bracket · " +
            (", ".join(k for k,p in policies.items() if base>0 and p["net"]<base and (p["end"]<policies["A"]["end"] or p.get("partial_ms"))) or "ninguna observada")+
            f". Cobertura elegible para comparar gestión · {bool(tr.get('eligible') and not tr.get('awaiting_broker'))}. "
            "El orden económico se conoce al madurar las alternativas.")
    else:parts.append("Mejor gestión y ganancia sacrificada · comparación pendiente o trayectoria incompleta.")
    if reason=="manual_intervention":
        parts.append(f"Intervención humana · resultado de cierre manual {number(net)} USD. La memoria conserva el sello de entrada, "
            f"el ticket, la trayectoria registrada hasta la intervención y las excursiones muestreadas "
            f"(favorable {number(b.get('sampled_mfe_usd'))} USD y adversa {number(b.get('sampled_mae_usd'))} USD de magnitud). "
            "El entrenamiento de salida automática excluye este resultado.")
    else:parts.append(f"Aprendizaje demo · {'elegible' if eligible else 'excluida'} ({reason}). Una experiencia por operación.")
    return parts


def review_direction_windows(c,at):
    """Review mature new market observations. No demo labels or order authority."""
    if not c.execute("select 1 from sqlite_master where name='directional_forecasts'").fetchone():return
    c.execute("""create table if not exists directional_reviews(version text,h integer,n integer,seal integer,
        result text,primary key(version,h,n))""")
    # All four correlated symbols stay together. The longest horizon includes tick latency.
    ready=c.execute("""select version,h,count(distinct bound) from directional_forecasts
        where state='mature' and available<? and bound%(case when h=120 then 14400000 else 7200000 end)=0
        group by version,h having count(distinct bound)>=60""",(at,)).fetchall()
    for version,h,n in ready:
        last=c.execute('select max(n) from directional_reviews where version=? and h=?',(version,h)).fetchone()[0]
        if last and n-last<30:continue
        import numpy as np
        from sklearn.metrics import log_loss
        rows=c.execute("""select bound,forecast,result from directional_forecasts where version=? and h=? and
            state='mature' and available<? and bound%?=0 order by bound,symbol""",
            (version,h,at,(4 if h==120 else 2)*3600000)).fetchall()
        groups=np.array([r[0] for r in rows]);unique=np.unique(groups);cut=unique[3*len(unique)//4]
        train=groups<cut-(h+3)*60000;test=groups>=cut
        preds=[json.loads(r[1]) for r in rows];y=np.array([json.loads(r[2])['direction'] for r in rows])
        p=np.clip([[v['p_down'],v['p_neutral'],v['p_up']] for v in preds],1e-10,1.)
        weights=np.array([1/(groups==v).sum() for v in groups])
        def calibrated(temperature):
            adjusted=p**(1/temperature)
            return adjusted/adjusted.sum(axis=1,keepdims=True)
        def error(temp,mask):
            return log_loss(y[mask],calibrated(temp)[mask],labels=[-1,0,1],sample_weight=weights[mask])
        best=min((.75,1.,1.25,1.5,2.),key=lambda t:error(t,train))
        result=dict(temperature=best,fit_blocks=len(set(groups[train])),holdout_blocks=len(set(groups[test])),
                    original_log_loss=error(1.,test),candidate_log_loss=error(best,test),authority='advisory')
        c.execute("insert or ignore into directional_reviews values(?,?,?,?,?)",(version,h,n,at,json.dumps(result)))


def gold_timing_section():
    from .results.reports.controles_oro_20261211.controles_oro import run as measure
    try:
        summary = measure()
        net = summary["neto_R"]
        amounts = ", ".join(f"{arm} {value:+.3f}R" for arm, value in net.items()) if net else "sin resultado valorable"
        detail = f"{summary['senales']} planes naturales, {summary['ternas_completas']} ternas completas. {amounts}."
    except (OSError, RuntimeError, ValueError) as exc:
        detail = f"Medición no disponible ({type(exc).__name__}: {exc})."
    return ("\n\n## Oro D · controles virtuales de entrada, acumulado al publicar\n\n" + detail +
            "\n\nEn el contraste K2 de procedencia, los 76 menús legacy del corte del 11 de diciembre "
            "quedaron fuera del denominador de divergencia.")


def run():
    now = datetime.now(BOGOTA)
    today = datetime.combine(now.date(), time.min, BOGOTA)
    monday = today - timedelta(days=today.weekday())
    REPORTS.mkdir(parents=True, exist_ok=True)
    events = training_log()
    files = []
    with closing(readonly(DB)) as db, closing(readonly(LIVE)) as live:
        db.execute("begin")
        live.execute("begin")
        first = db.execute("select min(sealed_ms) from experiences where origin!='historical_replay'").fetchone()[0]
        first_day = local(first).date() if first else today.date()
        for kind, current, length in (("diario", today, ONE_DAY), ("semanal", monday, 7 * ONE_DAY)):
            begin = min(current - length, datetime.combine(first_day, time.min, BOGOTA))
            if kind == "semanal":
                begin -= timedelta(days=begin.weekday())
            while begin <= current:
                path = REPORTS / f"{kind}_{begin.date()}.md"
                needs_update = begin >= current - length or not path.exists()
                if not needs_update:
                    # Un reinicio tras varios días puede encontrar una ventana parcial ya antigua.
                    with path.open(encoding="utf8") as saved:
                        needs_update = "Estado parcial." in saved.read(512)
                if needs_update:
                    body = report(db, live, begin, begin + length, now, kind, events)
                    if kind == "diario":
                        body += previous_usdjpy_note(path)
                    publish(path, body)
                files.append(str(path))
                begin += length
    return files


if __name__ == "__main__":
    for filename in run():
        print(filename)


