"""Daily and weekly UTC summaries and self-refreshing local dashboard."""
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from html import escape
from pathlib import Path
import json
import os
import tempfile

from .memory import RESULTS, now_ms, utc
from .fundamentals import known


def record_process(role,source_sha256):
    import psutil
    process=psutil.Process()
    record=dict(role=role,pid=process.pid,parent=process.ppid(),created_utc=utc(int(process.create_time()*1000)),
                verified_utc=utc(now_ms()),source_sha256=source_sha256)
    with (RESULTS/f"{role}_starts.jsonl").open("a",encoding="utf8") as stream:
        stream.write(json.dumps(record)+"\n")
        stream.flush()
        os.fsync(stream.fileno())


def publish(path, text):
    path.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=path.parent,delete=False) as fp:
        fp.write(text)
    os.replace(fp.name,path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def metrics(outcomes):
    returns=[o["net"] for o in outcomes]
    losses=-sum(n for n in returns if n<0)
    gains=sum(n for n in returns if n>0)
    equity=peak=dd=0.
    for n in returns:
        equity+=n;peak=max(peak,equity);dd=max(dd,peak-equity)
    components={k:dict(observations=sum(o.get(k) is not None for o in outcomes),
                       usd=sum(o[k] for o in outcomes if o.get(k) is not None)
                       if any(o.get(k) is not None for o in outcomes) else None)
                for k in ("spread","slip","fee","swap")}
    return dict(closes=len(returns),cost_components=components,net_usd=sum(returns) if returns else None,gross_wins=gains if returns else None,
                gross_losses=losses if returns else None,profit_factor=gains/losses if losses else None,
                win_rate=sum(n>0 for n in returns)/len(returns) if returns else None,
                expectancy_r=(sum(o["r"] for o in outcomes)/len(outcomes)) if outcomes and all(o.get("r") is not None for o in outcomes) else None,
                realized_drawdown_usd=dd if returns else None,
                costs_usd=sum(o["fee"]+o["slip"]+o["spread"]-o["swap"] for o in outcomes)
                    if outcomes and all(all(o.get(k) is not None for k in ("fee","slip","spread","swap")) for o in outcomes) else None)


def period(c,start,end):
    report={}
    for origin in ("demo","hypothetical","historical"):
        base="FROM opportunities o WHERE origin=? AND decision_ms>=? AND decision_ms<?"
        args=(origin,start,end)
        rejects=dict(c.execute("SELECT reason,count(*) "+base+" AND decision='rejected' GROUP BY reason",args))
        incidents=[dict(r) for r in c.execute(
            "SELECT id,symbol,decision_ms,reason,json_extract(ticket,'$.error') AS detail "+base+
            " AND (reason='technical_error' OR json_extract(ticket,'$.error') IS NOT NULL) ORDER BY decision_ms",args)]
        rows=c.execute("""SELECT o.*, x.details,x.diagnostic,x.exit_ms FROM opportunities o JOIN outcomes x USING(id)
                          WHERE origin=? AND exit_ms>=? AND exit_ms<? ORDER BY exit_ms,o.id""",args)
        counts={r[0]:(r[1],r[2]) for r in c.execute("SELECT symbol,count(*),sum(decision='rejected') "+base+" GROUP BY symbol",args)}
        closed=[]; groups=defaultdict(list); instruments=defaultdict(list); diagnoses=[];patterns=Counter()
        for r in rows:
            o=json.loads(r["details"]);f=json.loads(r["features"]);d=json.loads(r["diagnostic"])
            closed.append(o)
            instruments[r["symbol"]].append(o)
            for g in (r["symbol"],r["strategy"],f.get("regime") or "unknown"): groups[g].append(o)
            patterns.update(d["labels"])
            diagnoses.append(dict(d,id=r["id"],net=o["net"],symbol=r["symbol"],exit_ms=r["exit_ms"]))
        report[origin]=dict(**metrics(closed),decisions=c.execute("SELECT count(*) "+base,args).fetchone()[0],
                            rejected=rejects,technical_incidents=incidents,diagnoses=diagnoses,patterns=patterns,by_group={g:metrics(v) for g,v in groups.items()},
                            by_instrument={s:dict(metrics(instruments[s]),decisions=counts.get(s,(0,0))[0],
                                                  rejections=counts.get(s,(0,0))[1])
                                           for s in sorted(set(SYMBOLS)|set(counts)|set(instruments))})
    return report



SYMBOLS = ("EURUSD","GBPUSD","USDJPY","XAUUSD","XAGUSD","US SP 500","US Tech 100","Wall Street 30")
# Display freshness only. The executor independently validates every quote at order time.
FRESH_MS = 90_000


def stamp(value):
    try:
        return int(datetime.fromisoformat(value.replace("Z","+00:00")).timestamp()*1000)
    except (ValueError,TypeError,AttributeError):
        return None


def live_status(state,preflight,at):
    observed = stamp(state.get("at_utc"))
    fresh = observed is not None and 0<=at-observed<=FRESH_MS
    connected = fresh and state.get("connection")=="Deriv-Demo"
    demo = connected and state.get("mode") in ("demo","demo_autorizada")
    symbols = {}
    for symbol in SYMBOLS:
        latest = (state.get("preflight_symbols") or {}).get(symbol)
        check = latest if isinstance(latest,dict) else preflight.get(symbol,{})
        checked = stamp(check.get("utc") or check.get("at_utc"))
        current = checked is not None and 0<=at-checked<=FRESH_MS
        blockers = list(check.get("blockers") or [])
        errors = state.get("errors") or {}
        if fresh and errors.get(symbol): blockers.append(str(errors[symbol]))
        if not fresh: status="Heartbeat sin confirmar"
        elif not connected: status="Conexión sin confirmar"
        elif state.get("management_only"): status="Solo gestión"
        elif not current or "blockers" not in check: status="Preflight sin confirmar"
        elif blockers: status="Bloqueado"
        elif not demo: status="Observación en sombra"
        else: status="Superó el último preflight"
        symbols[symbol]=dict(status=status,last_check_utc=check.get("utc") or check.get("at_utc"),
                             observed_blockers=blockers,regime=(state.get("regimes") or {}).get(symbol) if fresh else None)
    return dict(management_only=state.get("management_only") if fresh else None,
                active_strategies=state.get("active_strategies") if fresh else None,
                heartbeat_utc=state.get("at_utc"),heartbeat_fresh=fresh,mode=state.get("mode") if fresh else None,
                connection=state.get("connection") if fresh else None,pid=state.get("pid") if fresh else None,
                account=(state.get("account") or {}) if connected else {},positions=state.get("evolution_positions") if connected else None,
                unresolved_intents=state.get("unresolved_intents") if connected else None,
                confirmed_closes=state.get("confirmed_closes") if connected else None,draining=state.get("draining",False) if demo else None,
                risk_limits=state.get("risk_limits") if demo else None,
                observer_errors=state.get("errors") if fresh else None,error=state.get("error") if fresh else None,symbols=symbols)


def learning_status(review,progress,evaluation):
    mature=review.get("mature_demo")
    last_fit=len(progress.get("ids",[]))
    new=review.get("new_since_last_fit")
    if last_fit and review.get("status")=="new_shadow_candidate":
        new=max(0,mature-last_fit) if mature is not None else None
    need=30 if last_fit else 60
    observed=new if last_fit else mature
    return dict(champion="evolution-b1-ne-v1",challenger_hash=review.get("model_hash") or evaluation.get("model_hash"),
                trained_at=evaluation.get("trained_at"),status=review.get("status"),mature_demo=mature,
                next_review_basis="nuevos cierres demo maduros" if last_fit else "cierres demo maduros",
                next_review_target=need,remaining=max(0,need-observed) if observed is not None else None,
                historical_comparison=evaluation.get("aggregate"),demo_comparison=review.get("paired"),
                authority="IA en sombra; cualquier promoción requiere autorización")


def display(value):
    if value is None: return "Sin confirmar"
    if isinstance(value,float): return f"{value:,.4f}".rstrip("0").rstrip(".")
    if isinstance(value,(list,dict)): return escape(json.dumps(value,ensure_ascii=False)) if value else "—"
    return escape(str(value))


def grid(headers,rows):
    return "<div class='scroll'><table><thead><tr>"+''.join("<th>"+escape(h)+"</th>" for h in headers)+"</tr></thead><tbody>"+''.join(
        "<tr>"+''.join("<td>"+display(v)+"</td>" for v in row)+"</tr>" for row in rows)+"</tbody></table></div>"


def render(c,asof=None):
    at=now_ms() if asof is None else asof
    day=datetime.fromtimestamp(at/1000,timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    week=day-timedelta(days=day.weekday())
    review=load(RESULTS/"models/daily_review.json")
    learning=learning_status(review,load(RESULTS/"models/candidate_progress.json"),load(RESULTS/"models/evaluation.json"))
    live=live_status(load(RESULTS/"observer.json"),load(RESULTS/"preflight_symbols.json"),at)
    alerts=[dict(r) for r in c.execute("SELECT * FROM feed_status")]
    hypotheses={"estrategia":["Evaluar protección durante eventos conocidos al decidir.",
                              "Evaluar por separado oportunidades tras la publicación."],
                "IA":["Contrastar expectativa neta del Challenger con el Champion en cierres demo emparejados."],
                "estado":"pendientes de validación; requieren revisión del operador"}
    if live["management_only"]:
        hypotheses={}
        learning.update(champion=None, status="Memoria histórica conservada", authority="Sin autoridad operativa")
    links=[]
    for name,start,length in (("daily",day,1),("weekly",week,7)):
        for when in (start-timedelta(days=length),start):
            begin=int(when.timestamp()*1000)
            end=min(at,begin+length*86400000)
            data=dict(start_utc=utc(begin),end_utc=utc(end),activity=period(c,begin,end))
            if name=="weekly":
                data["accumulated_demo"]=period(c,0,end)["demo"]
                prev=period(c,begin-7*86400000,begin)["demo"]
                data["previous_week_demo"]={k:prev[k] for k in ("closes","costs_usd","net_usd","expectancy_r")}
            filename=f"{name}_{when.date()}.json"
            path=RESULTS/"reports"/filename
            if when==start:
                data.update(operation=live,learning=learning,feed_status=alerts,proposed_hypotheses=hypotheses)
                links.append(f'<a href="reports/{filename}">'+("Informe diario" if name=="daily" else "Revisión semanal")+"</a>")
            elif path.exists():
                # Retain status observed at the previous report's own cutoff.
                previous=load(path)
                for key in ("operation","learning","feed_status","proposed_hypotheses"):
                    if key in previous:
                        data[key]=previous[key]
                if "operation" in previous:
                    data["operational_snapshot_utc"]=previous.get("operational_snapshot_utc",previous.get("end_utc"))
            publish(path,json.dumps(data,ensure_ascii=False,indent=2))
    all_data=period(c,0,at)
    a=live["account"]
    content="<h1>Quantum Evolution</h1><p>Informe generado "+escape(utc(at))+"</p>"
    if live["management_only"]:
        content+="<p><strong>Solo gestión · 0 estrategias activas · Entradas bloqueadas</strong></p>"
    cutoff=(stamp(live["heartbeat_utc"]) or 0)+FRESH_MS
    content+=f'<p id="health" data-until="{cutoff}">'+("Heartbeat vigente" if live["heartbeat_fresh"] else "Heartbeat sin confirmar")+"</p>"
    content+="<h2>Cuenta demo y supervisión</h2>"+grid(["Lectura","Valor al corte"],[
        ("Heartbeat UTC",live["heartbeat_utc"]),("Modo",live["mode"]),("Conexión",live["connection"]),("PID observado",live["pid"]),
        ("Balance USD",a.get("balance")),("Equity USD",a.get("equity")),("Posiciones abiertas Evolution",live["positions"]),
        ("Cierres confirmados por conciliación",live["confirmed_closes"]),("Órdenes pendientes de resolución",live["unresolved_intents"]),
        ("Parada con seguimiento de posiciones",live["draining"]),("Límites de riesgo vigentes (fracciones)",live["risk_limits"]),
        ("Incidencia del ejecutor",live["error"]),("Errores por instrumento",live["observer_errors"])])
    content+="<h2>Preflight por instrumento</h2>"+grid(["Instrumento","Estado al corte","Hora UTC de la comprobación","Bloqueos observados","Régimen"],
        [(s,d["status"],d["last_check_utc"],d["observed_blockers"],d["regime"]) for s,d in live["symbols"].items()])
    for origin,title in (("demo","Ejecución demo"),("hypothetical","Observación hipotética"),("historical","Replay histórico · ocho cuentas independientes")):
        summary=all_data[origin]
        content+="<h2>"+title+"</h2>"+grid(["Indicador","Resultado"],[(label,summary[k]) for label,k in (
            ("Decisiones","decisions"),("Cierres","closes"),("Ganancia neta USD","net_usd"),("Profit factor","profit_factor"),
            ("Expectativa R","expectancy_r"),("Win rate (fracción)","win_rate"),("Drawdown realizado USD","realized_drawdown_usd"),
            ("Costo total USD","costs_usd"),("Componentes de costo observados USD","cost_components"),("Rechazos por motivo","rejected"))])
        content+="<h3>Resultados por instrumento</h3>"+grid(["Instrumento","Decisiones","Rechazadas","Cierres","Neto USD","PF","Costo USD"],[
            (s,g["decisions"],g["rejections"],g["closes"],g["net_usd"],g["profit_factor"],g["costs_usd"]) for s,g in summary["by_instrument"].items()])
        content+="<details><summary>Diagnósticos de ganancias y pérdidas</summary>"+grid(["Instrumento","Cierre UTC","Neto USD","Etiquetas","Confianza"],[
            (d["symbol"],utc(d["exit_ms"]),d["net"],d["labels"],d.get("confidence")) for d in reversed(summary["diagnoses"])])+"</details>"
    hist=learning["historical_comparison"] or {}
    content+="<h2>Aprendizaje y versiones</h2>"+grid(["Indicador","Valor"],[
        ("Champion",learning["champion"]),("Versión Challenger",learning["challenger_hash"]),("Última revisión UTC",utc(review["asof_ms"]) if review.get("asof_ms") else None),
        ("Estado de aprendizaje",learning["status"]),("Cierres demo maduros",learning["mature_demo"]),
        ("Próxima revisión",f'{learning["next_review_target"]} {learning["next_review_basis"]}'),("Cierres que faltan",learning["remaining"]),
        ("Champion histórico · USD",hist.get("champion_net_usd")),("Challenger histórico · USD",hist.get("challenger_net_usd")),
        ("Diferencia histórica · USD",hist.get("incremental_net_usd")),("Comparación emparejada demo",learning["demo_comparison"]),("Autoridad",learning["authority"])])
    content+="<h2>Calendario y fuentes</h2>"+grid(["Dato","Observación"],[
        ("Próximos eventos conocidos UTC",[(utc(e["event_ms"]),e["title"]) for e in known(c,at,30*86400000) if e["event_ms"]>=at][:8]),
        ("Fuentes con incidencias",[r["source"] for r in alerts if r["status"]!="ok"])])
    content+="<p>"+" · ".join(links+['<a href="models/evaluation.json">Evaluación de modelos</a>'])+"</p>"
    html="""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="refresh" content="60"><title>Quantum Evolution</title><style>body{max-width:1100px;margin:2em auto;padding:0 1em;color:#182f35;background:#fafaf7;font:16px system-ui}h2{border-top:2px solid #45827b;padding-top:.8em}.scroll{overflow:auto}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.5em;border-bottom:1px solid #ddd;overflow-wrap:anywhere}th{background:#e6f0ed}summary{cursor:pointer;padding:.8em}a{color:#27655c}#health{font-weight:bold}</style></head><body>"""
    script="""<script>function checkHeartbeat(){const el=document.querySelector('#health');if(Date.now()>Number(el.dataset.until)){el.textContent='Heartbeat vencido. Las lecturas siguientes corresponden al último corte.';el.style.color='#963901';}}checkHeartbeat();setInterval(checkHeartbeat,1000);</script>"""
    publish(RESULTS/"dashboard.html",html+content+script+"</body></html>")
