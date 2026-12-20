"""Read-only intelligence, research and provenance views for the local Command Center."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = "evolution23/results/"
MEM = OUT + "experience.sqlite3"
LIVE = "evolution/runtime/demo-live.sqlite3"
OPS = OUT + "operations.sqlite3"
TRAIN = OUT + "reports/entrenamientos.sqlite3"
REG22 = "evolution22/results/intelligence_registry.json"
REG21 = "evolution21/results/registry.json"
REG13 = "specialist_lab/results/models/registry.json"
STATUS = OUT + "learning.json"
INV = "evolution22/INVENTARIO_IA.md"
BOGOTA = timezone(timedelta(hours=-5))
UTC = timezone.utc


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="seconds") if ms else None


def stamp(path):
    return iso(int((ROOT / path).stat().st_mtime * 1000))


def obj(path):
    if not (ROOT / path).is_file():
        return {}
    return json.loads((ROOT / path).read_text(encoding="utf-8-sig"))


def connect(name):
    db = sqlite3.connect((ROOT / name).resolve().as_uri() + "?mode=ro", uri=True, timeout=.5)
    db.row_factory = sqlite3.Row
    db.execute("pragma query_only=on")
    return db


def query(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def sheet(path):
    if not (ROOT / path).is_file():
        return []
    with (ROOT / path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def pick(d, keys):
    return {k: d[k] for k in keys.split() if k in d}


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def clean(s):
    s = re.sub(r"(?i)\b[A-Z]:[\\/][^\s|<>]+|(?<!\w)/(?:home|Users)/[^\s|<>]+|\\\\[^\s|]+", "[ruta privada]", s)
    s = re.sub(r"(?i)\b(password|passwd|contraseña|secret|api[_ -]?key|token|login)\s*[\"']?\s*[:=#]\s*[\"']?[^\s,;\"'|]+", r"\1 [protegido]", s)
    s = re.sub(r"(?i)\bbearer\s+[a-z0-9._~+/=-]+", "Bearer [protegido]", s)
    s = re.sub(r"(?i)\b(cuenta(?:\s+MT5)?|account(?:[_\s]+(?:id|number))?|login)\s*[:=#]?\s*\d{5,}",r"\1 [protegido]",s)
    return re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[correo privado]", s)


# Architecture and authority documented by the Evolution inventory and the indicated source.
COMPONENTS = [
    ("entry","Entry AI","Consultivo","Ridge de retorno y logística calibrada","Evalúa retorno neto, incertidumbre y falsa ruptura.","2.2",REG22),
    ("context","Context AI","Consultivo","Medias condicionales con contracción","Estima compatibilidad por estrategia, régimen y sesión.","2.2",REG22),
    ("exit","Exit AI","Consultivo","Reglas causales y Ridge multisalida contextual","Compara políticas de salida y sella consejos para trayectorias.","2.3","evolution23/exit_informe.md"),
    ("decision","Decision Engine","Consultivo","Reglas de decisión y presupuesto","Combina Entry, Context, capacidad y prioridad del núcleo.","2.2","evolution22/decisions.py"),
    ("return","Return Boost","Consultivo","Gradient boosting de regresión","Predice retorno incremental del candidato adicional.","2.1",REG21),
    ("ridge","EURUSD Ridge","Consultivo","Regresión Ridge","Estima el retorno del especialista EURUSD.","2.3","evolution23/eur_informe.md"),
    ("logit","Regresión logística de Evolution B1","Consultivo","Regresión logística regularizada","Evalúa un subconjunto histórico de operaciones aceptadas.","B1","evolution/results/models/evaluation.json"),
    ("logit21","Regresión logística 2.1","Consultivo","Regresión logística","Estima probabilidad favorable del selector.","2.1",REG21),
    ("tree","Árbol de decisión","Consultivo","Árbol clasificador","Clasifica oportunidades adicionales.","2.1",REG21),
    ("boost","Gradient Boosting","Consultivo","Boosting de clasificación","Estima probabilidad favorable y compara señales.","2.1",REG21),
    ("ridge21","Ridge de retorno","Consultivo","Regresión lineal regularizada","Referencia de retorno neto por oportunidad.","2.1",REG21),
    ("select13","Selector contextual 1.1","Consultivo","Estadística condicional por especialista","Referencia contextual del observador de especialistas.","1.1",REG13),
    ("select13_ml","Logística y árbol de especialistas","Consultivo","Logística y árbol","Compara aspirantes y estima resultados por especialista.","1.3",REG13),
    ("select20","Selector contextual 2.0","Consultivo","Prior histórico y medias por contexto","Actualiza el rendimiento esperado con resultados maduros.","2.0","evolution20/results/models/registry.json"),
    ("context21","Medias contextuales 2.1","Consultivo","Media por contexto","Referencia del selector de oportunidades.","2.1",REG21),
    ("xgb","XGBoost de oro","Experimental","Árboles potenciados XGBoost","Predicción tabular en el universo de oro.",None,INV),
    ("torch","PyTorch de Quantum D","Experimental","Modelos neuronales PyTorch","Inferencia en sombra del perfil D.",None,INV),
    ("gru","GRU experimental","Experimental","GRU temporal con atención","Evalúa secuencias de mercado en replays.",None,INV),
    ("six","Filtro de seis velas","Experimental","Filtro de ruptura con ventana previa","Revisa rupturas en el perfil de oro D.",None,INV),
    ("slm","Quantum SLM","En cuarentena","Modelo de lenguaje entrenado con ejemplos locales","Genera evaluaciones sobre el contexto de trading.",None,"data/experiments/quantum_q2/Q2_AI_LEAKAGE_AUDIT.md"),
    ("nano","NanoJev","En cuarentena","Red residual / proveedores System One","Puntúa evidencia, alineación de tesis y trampas.",None,"data/experiments/quantum_q2/Q2_AI_LEAKAGE_AUDIT.md"),
    ("tab","Predictor tabular legado","En cuarentena","Predicción supervisada tabular","Evalúa probabilidad de éxito.",None,"data/experiments/quantum_q2/Q2_AI_LEAKAGE_AUDIT.md"),
    ("kev","Kev","Pendiente de validación","Proveedor System One","Evalúa hipótesis de mercado.","", "filters/system_one/kev_provider.py"),
    ("jev","Jev","Pendiente de validación","Proveedor System One","Registra opiniones externas en sombra.",None,"filters/jev_filter.py"),
    ("kronos","Kronos","Pendiente de validación","Modelo preentrenado de series financieras","Produce previsiones de mercado.",None,"ml/kronos_oracle.py"),
    ("radar","MarketRadar","Inactivo en Evolution","Reglas de análisis","Evalúa el contexto desde las fuentes del copiloto.",None,"monitoring/copilot_engine.py"),
    ("lab","Learning Lab","Inactivo en Evolution","Diagnóstico y registro","Analiza experiencias del sistema legado.",None,"learning/learning_lab.py"),
    ("copilot","Copiloto","Inactivo en Evolution","Motor de análisis y explicación","Resume información del mercado y del bot.",None,"monitoring/copilot_engine.py"),
    ("strategy","Estrategias del núcleo","Operativo","B1-NE, Nasdaq M30, USDJPY Tokio M15","Generan señales según reglas autorizadas.","2.3","evolution23/INFORME_2_3.md"),
    ("risk","Risk Guardian","Operativo","Reglas de riesgo monetario","Comprueba protección, exposición y límites antes de la ejecución demo.",None,"evolution/demo_live.py"),
    ("execute","Ejecutor demo","Operativo","Coordinador único con reconciliación","Transporta las intenciones autorizadas al broker demo.",None,"evolution/demo_live.py"),
    ("memory","Experience Engine","Operativo","Índice SQLite con procedencia","Indexa sellos, decisiones, desenlaces y diagnósticos.","2.3","evolution23/experience.py"),
]
EDGES = [
    ("entry","decision","recomendación"),("context","decision","compatibilidad"),("return","decision","retorno previsto"),
    ("strategy","risk","validación previa"),("risk","execute","admisión autorizada"),("execute","memory","deals conciliados"),
    ("decision","memory","sello hipotético"),("exit","memory","consejos de salida"),("ridge","memory","pronóstico EURUSD"),
    ("select13","memory","sello del especialista"),("select13_ml","memory","pronóstico del especialista"),
    ("select20","memory","sello del observador"),("logit21","memory","referencia 2.1"),("tree","memory","referencia 2.1"),
    ("boost","memory","referencia 2.1"),("ridge21","memory","referencia 2.1"),("context21","memory","referencia 2.1"),
    ("radar","copilot","contexto de mercado"),
]
PRED = {"entry":"adaptive22.entry","context":"adaptive22.context","decision":"adaptive22","ridge":"adaptive22.eur23",
        "return":"selector21.return_boost","tree":"selector21.tree","boost":"selector21.boost","logit21":"selector21.logistic",
        "ridge21":"selector21.return_ridge","context21":"selector21.context","select13":"contextual_v11",
        "select13_ml":"forecasts","select20":"champion_expected_r"}


def brain(params):
    learning = obj(STATUS)
    permissions = {r["ai"]:r["level"] for r in learning.get("permissions", [])}
    regs = {k:obj(k) for k in [REG22, REG21, REG13, "evolution20/results/models/registry.json","evolution/results/models/evaluation.json"]}
    eur, ex = obj(OUT+"eur_model.json"), obj(OUT+"exit_model.json")
    rows = []
    with closing(connect(MEM)) as db:
        for ident, name, status, arch, purpose, ver, source in COMPONENTS:
            reg = regs.get(source, {})
            authority = {"strategy":"Generación de señales demo","risk":"Admisión y protección demo","execute":"Transporte demo","memory":"Registro"}.get(ident,"Sin autoridad operativa")
            level = permissions.get(ident)
            if level is not None:
                authority = f"Nivel {level} registrado"
            row = dict(id=ident,nombre=name,estado=status,arquitectura=arch,función=purpose,versión=ver,
                       autoridad=authority,fuente=source,champion=reg.get("champion"),challenger=reg.get("challenger",reg.get("challengers")),
                       entrenamiento=None,datos=None,experiencias=None,métricas=None,predicciones=None,última_decisión=None,
                       inferencia_ms=None,mejora=None,limitaciones=None,dependencias=[a for a,b,_ in EDGES if b==ident])
            if ident in ("entry","context"):
                row.update(datos="Ajuste y calibración cronológicos sobre oportunidades históricas",
                           experiencias=pick(reg,"fit_n calibration_n"), entrenamiento=reg.get("training_day"),
                           métricas=[r for r in sheet("evolution22/results/entry_context_evaluation.csv") if r["policy"]==ident],
                           mejora=learning.get("paired") or "Sin pares prospectivos elegibles de versiones distintas")
            elif source==REG21:
                row.update(datos=reg.get("origins"),experiencias=sum(reg.get("origins",{}).values()),entrenamiento=iso(reg.get("asof")),
                           métricas=[r for r in sheet("evolution21/results/model_metrics.csv") if r["model"]=={"return":"return_boost","tree":"tree","boost":"boost","logit21":"logistic","ridge21":"return_ridge","context21":"context"}.get(ident)])
            elif source==REG13:
                history=(reg.get("version_history") or [{}])[-1]
                row.update(datos=history.get("training_origins"),experiencias=pick(history,"n_fit n_cal"),entrenamiento=history.get("timestamp"))
            elif ident=="logit":
                row.update(datos=reg.get("evaluation"),experiencias=reg.get("observations"),entrenamiento=reg.get("trained_at"),
                           métricas=reg.get("aggregate"),challenger=reg.get("model_hash"),limitaciones=reg.get("economics"),mejora=reg.get("promotion"))
            elif ident=="ridge":
                row.update(versión=eur.get("version",ver),datos=eur.get("training"),experiencias=eur.get("model",{}).get("train_n"),
                           métricas=[r for r in sheet(OUT+"eur_metrics.csv") if r.get("policy")=="ridge"])
            elif ident=="exit":
                row.update(versión=ex.get("version",ver),datos="Trayectorias históricas emparejadas",métricas=sheet(OUT+"exit_metrics.csv"))
                advice=db.execute("select sealed_ms,advice from exit_advice order by sealed_ms desc limit 1").fetchone()
                row.update(predicciones=db.execute("select count(*) from exit_advice").fetchone()[0])
                if advice: row["última_decisión"]={"fecha":iso(advice[0]),"políticas":{k:v.get("action") for k,v in json.loads(advice[1]).items() if isinstance(v,dict)}}
            if ident in PRED:
                key="$."+PRED[ident]
                count = db.execute("select count(*) from experiences where json_extract(prediction,?) is not null",(key,)).fetchone()[0]
                last = db.execute("select sealed_ms,symbol,json_extract(prediction,?) from experiences where json_extract(prediction,?) is not null order by sealed_ms desc limit 1",(key,key)).fetchone()
                row["predicciones"]=count
                if last:
                    val=last[2]
                    if isinstance(val,str) and val.startswith("{"):
                        val=json.loads(val)
                        val=pick(val,"action recommendation reason expected_net_r version") or "Registro sellado"
                    row["última_decisión"]={"fecha":iso(last[0]),"instrumento":last[1],"valor":val}
            if status=="En cuarentena":
                row["limitaciones"]="Fuga de información posterior al resultado en corpus de esa procedencia. Excluido de Evolution."
            elif status=="Pendiente de validación":
                row["limitaciones"]="Procedencia del corpus, fecha de ajuste y validación independiente incompletas."
            elif status=="Experimental":
                row["limitaciones"]={"gru":"El manifiesto del candidato de oro identifica secuencias de longitud uno.",
                                       "six":"El filtro disponible se ajustó después de parte del período reservado."}.get(ident,"Fuera del selector de Evolution. Falta certificación del artefacto y período.")
            rows.append(row)
    if params.get("id"):
        rows=[r for r in rows if r["id"]==params["id"]]
        if not rows: raise ValueError("Componente desconocido")
    return dict(title="Quantum Brain",source=INV+" · "+MEM,asof=learning.get("utc"),rows=rows,
                sections={"conexiones":[{"desde":a,"hasta":b,"relación":v} for a,b,v in EDGES]})

def memory(params):
    l, review = obj(STATUS), obj("evolution22/results/intelligence_live_review.json")
    with closing(connect(MEM)) as db:
        rows = query(db,"select origin procedencia, state estado, count(*) experiencias, sum(eligible) elegibles from experiences group by origin,state order by origin,state")
        exclusions = query(db,"select source fuente,origin procedencia,reason motivo,count(*) cantidad from experiences where eligible=0 group by source,origin,reason order by cantidad desc")
        changes = query(db,"select at_ms,ai,old_level,new_level from permission_events order by at_ms desc limit 100")
        for change in changes: change["fecha"]=iso(change.pop("at_ms"))
        timeline = query(db,"""select date(sealed_ms/1000,'unixepoch','-5 hours') fecha,origin procedencia,count(*) selladas
                            from experiences where sealed_ms is not null group by fecha,origin order by fecha""")
        links = obj(OUT+"capture_audit.json")
    fits=[]
    if (ROOT/TRAIN).exists():
        with closing(connect(TRAIN)) as db:
            fits=query(db,"select fecha,modelo,version,detalle from entrenamientos order by fecha desc")
            for v in fits: v["fecha"]=iso(v["fecha"])
    registry=obj(REG22)
    paired=l.get("paired",[])
    return dict(title="Experience Engine", source=MEM+" · "+STATUS,asof=l.get("utc"),rows=rows,sections={
        "Progreso de entrenamiento":[{"elegibles":review.get("eligible"),"objetivo_inicial":60,"nuevas_desde_ajuste":review.get("new_since_fit"),
            "nuevas_por_revisión":30,"faltan_para_próximo_ajuste":l.get("next_labels"),"estado":review.get("status")}],
        "Exclusiones":exclusions, "Evolución temporal · Bogotá":timeline,
        "Señales relacionadas verificadas entre observadores":links.get("overlapping_signals",[]),
        "Auditoría de coincidencias":[pick(links,"asof_utc legacy_reused")],
        "Historial de entrenamientos":fits,"Registro Entry y Context":[pick(registry,"champion challenger fit_n calibration_n validation excluded authority cutoff_ms")],
        "Decisiones de versión Entry y Context":[pick(event,"asof_ms action version historical_rows fit_ids calibration_ids") for event in registry.get("decisions",[])],
        "Champion y Challenger · prospectivo":paired,"Cobertura comparativa":[dict(pares=sum(r.get("n",0) for r in paired),
            evidencia="Predicciones de versiones distintas selladas antes del resultado. PF y neto USD requieren cierres y tamaños comparables.")],
        "Evaluación histórica Entry y Context · R":sheet("evolution22/results/entry_context_evaluation.csv"),
        "Permisos registrados":l.get("permissions",[]),"Cambios de autoridad":changes})


STUDIES = [
    ("strategy_lab/INFORME_1_1.md","Estrategias"),("specialist_lab/INFORME_1_2.md","Estrategias"),
    ("specialist_lab/INFORME_1_3.md","Estrategias"),("evolution/README.md","Investigación"),
    ("evolution20/INFORME_2_0.md","Rendimiento"),("evolution21/INFORME_2_1.md","Investigación"),
    ("evolution22/INFORME_2_2.md","Rendimiento"),(INV,"IA"),("evolution23/INFORME_2_3.md","Aprendizaje"),
    ("evolution23/eur_informe.md","Estrategias"),("evolution23/exit_informe.md","IA"),("evolution23/CAPTURA.md","Auditoría"),
    ("strategy_lab/RULES.md","Riesgo"),("specialist_lab/PROTOCOL.md","Investigación"),
    ("docs/diagnostico_integral_flota_2026-09-22.md","Diagnóstico"),("docs/diagnostico_rentabilidad_2026-09-22.md","Rendimiento"),
]
TABLES = {
    "evolution23/eur_informe.md": [("Comparación de carteras",OUT+"eur_metrics.csv"),("Cortes temporales",OUT+"eur_folds.csv"),
                                   ("Rechazos",OUT+"eur_rejections.csv"),("Sesiones",OUT+"eur_arm_session.csv")],
    "evolution23/exit_informe.md":[("Sensibilidad a costos",OUT+"exit_metrics.csv"),("Calibración",OUT+"exit_calibration.csv"),("Trimestres",OUT+"exit_quarters.csv")],
    "evolution21/INFORME_2_1.md":[("Frontera de frecuencia y rendimiento","evolution21/results/frontier.csv"),("Modelos","evolution21/results/model_metrics.csv")],
    "evolution22/INFORME_2_2.md":[("Carteras y estrés de costos","evolution22/results/portfolio_coordinated_metrics.csv"),("Entry y Context","evolution22/results/entry_context_evaluation.csv")],
    "evolution20/INFORME_2_0.md":[("Monte Carlo y comparación de carteras","evolution20/results/ranking.csv")],
    "strategy_lab/INFORME_1_1.md":[("Validación por instrumento","strategy_lab/results/final_by_instrument.csv"),("Monte Carlo","strategy_lab/results/portfolio_paired_monte_carlo.csv")],
}
STAGES={"quantum_q71":"Q7.1","quantum_q72":"Q7.2","strategy_lab":"1.1","specialist_lab":"1.2–1.3",
        "evolution":"Evolution B1","evolution20":"2.0","evolution21":"2.1","evolution22":"2.2","evolution23":"2.3"}
PERIOD = re.compile(r"(diario|semanal)_(\d{4}-\d{2}-\d{2})\.md$")


def catalog(reports=False):
    docs=list(STUDIES)
    for phase in ("q1","q2","q3","q4","q5","q6","q7","q71","q72"):
        folder=ROOT/"data/experiments"/("quantum_"+phase)
        for path in sorted(folder.glob("*.md")):
            docs.append((path.relative_to(ROOT).as_posix(),"Auditoría" if "AUDIT" in path.name else "Investigación"))
    if reports:
        for path in (ROOT/OUT/"reports").glob("*.md"):
            match=PERIOD.fullmatch(path.name)
            if match: docs.append((path.relative_to(ROOT).as_posix(),match[1].capitalize()))
    index={}
    for rel,kind in docs:
        path=ROOT/rel
        if not path.is_file() or not path.resolve().is_relative_to(ROOT):continue
        with path.open(encoding="utf-8-sig",errors="replace") as f: header=f.read(700)
        title=clean(next((s[2:].strip() for s in header.splitlines() if s.startswith("# ")),path.stem))
        period=PERIOD.fullmatch(path.name)
        cutoff=re.search(r"\bhasta ([\dT:,.+\-]+)",header) if period else None
        if period:
            ident=path.stem
        else:
            ident="doc-"+hashlib.sha256(rel.encode()).hexdigest()[:16]
        phase=path.parent.name if rel.startswith("data/experiments/") else rel.split("/")[0]
        index[ident]=dict(id=ident,título=title,tipo=kind,etapa=STAGES.get(phase,phase.replace("quantum_","").upper()),
                          fecha=cutoff[1].rstrip(",") if cutoff else stamp(rel),
                          fecha_de="corte del informe" if cutoff else "modificación del archivo",fuente=rel)
    if reports:
        for path in sorted((ROOT/"evolution/results/reports").glob("*.json")):
            if not re.fullmatch(r"(daily|weekly)_\d{4}-\d{2}-\d{2}\.json",path.name) or not path.resolve().is_relative_to(ROOT):
                continue
            rel=path.relative_to(ROOT).as_posix()
            archive=obj(rel)
            for kind in ("Rendimiento","Incidentes","Diagnóstico","Riesgo"):
                if kind=="Riesgo" and not archive.get("operation",{}).get("risk_limits"):
                    continue
                ident=path.stem+"_"+norm(kind)
                cutoff=(archive.get("operational_snapshot_utc") or archive.get("operation",{}).get("heartbeat_utc")) if kind=="Riesgo" else archive.get("end_utc")
                index[ident]=dict(id=ident,título=f"{kind} · {'día' if path.stem.startswith('daily') else 'semana'} {path.stem.split('_')[1]} UTC",
                                  tipo=kind,fecha=cutoff,fecha_de="corte del archivo",etapa="Evolution B1",fuente=rel)
    return index


def table_text(title,summary,tables):
    parts=[f"# {title}",summary]
    for label,rows in tables.items():
        cols=list(dict.fromkeys(k for row in rows for k in row))
        parts.append("## "+label)
        if not cols:
            parts.append("Sin registros en la ventana.")
            continue
        parts+=["| "+" | ".join(cols)+" |","| "+" | ".join(["---"]*len(cols))+" |"]
        for row in rows:
            parts.append("| "+" | ".join("sin dato" if row.get(c) is None else str(row[c]).replace("|"," / ") for c in cols)+" |")
    return "\n".join(parts)


def archived_report(meta):
    data=obj(meta["fuente"])
    kind=meta["tipo"]
    tables={}
    op=data.get("operation",{})
    metric_keys="closes net_usd profit_factor win_rate expectancy_r realized_drawdown_usd costs_usd decisions rejected"
    if kind=="Riesgo":
        tables["Límites autorizados"]=[{"límite":k,"fracción":v} for k,v in op.get("risk_limits",{}).items()]
        tables["Estado del ejecutor"]=[pick(op,"heartbeat_utc heartbeat_fresh mode connection positions confirmed_closes unresolved_intents draining")]
    else:
        for scope,facts in data.get("activity",{}).items():
            if kind=="Rendimiento":
                tables[scope]=[pick(facts,metric_keys)]
                tables[f"{scope} · instrumentos"]=[{"instrumento":k,**pick(v,metric_keys)} for k,v in facts.get("by_instrument",{}).items()]
            else:
                entries=facts.get("technical_incidents" if kind=="Incidentes" else "diagnoses",[])
                if isinstance(entries,dict):
                    entries=[{"hecho":k,"valor":v} for k,v in entries.items()]
                tables[scope]=[clean_record(e) if isinstance(e,dict) else {"detalle":clean(str(e))} for e in entries]
    summary=f"Ventana UTC del {data.get('start_utc')} al {data.get('end_utc')}. Corte del informe: {meta['fecha']}."
    return table_text(meta["título"],summary,tables),tables


def clean_record(record):
    private={"login","account","account_id","account_number","token","password","order_ticket","deal_ticket","ticket","email","path"}
    def scrub(value):
        if isinstance(value,dict):
            return {k:scrub(v) for k,v in value.items() if k.lower() not in private}
        if isinstance(value,list):return [scrub(v) for v in value]
        return clean(value) if isinstance(value,str) else value
    return scrub(record)


def markdown_tables(body):
    """Keep column headings and values for data export and period-to-period comparisons."""
    sections={}
    heading="Datos"
    headers=[]
    for line in body.splitlines():
        if line.startswith("#"):heading=line.strip("# ");headers=[]
        elif line.startswith("|"):
            values=[c.strip() for c in re.split(r"(?<!\\)\|",line.strip("| "))]
            if not headers:headers=values
            elif all(re.fullmatch(r"[:\-\s]+",v) for v in values):continue
            elif len(headers)==len(values):sections.setdefault(heading,[]).append(dict(zip(headers,values)))
        else:headers=[]
    return sections


def monthly_reports(index):
    months = {r["id"][7:14] for r in index.values() if r["tipo"]=="Diario"}
    for month in months:
        periods=[r for r in index.values() if r["tipo"]=="Diario" and r["id"].startswith("diario_"+month)]
        cutoff=max(r["fecha"] for r in periods)
        key="mensual_"+month
        index[key]=dict(id=key,título=f"Informe mensual · {month}",tipo="Mensual",fecha=cutoff,fecha_de="último corte diario incluido",
                        etapa="2.3",fuente="Informes diarios de Evolution 2.3")


def document(meta,index):
    if meta["fuente"].endswith(".json"):
        return archived_report(meta)
    if meta["tipo"]=="Mensual":
        month=meta["id"].removeprefix("mensual_")
        sections={}
        for d in sorted(index.values(),key=lambda m:m["id"]):
            if not d["id"].startswith("diario_"+month):continue
            tables=markdown_tables(clean((ROOT/d["fuente"]).read_text(encoding="utf-8-sig")))
            for row in tables.get("Ejecución demo confirmada por MT5",[]):
                sections.setdefault("Resultados demo por día",[]).append({"día":d["id"][7:],**row})
            for row in tables.get("Experiencias y etiquetas prospectivas",[]):
                sections.setdefault("Experiencias por día",[]).append({"día":d["id"][7:],**row})
        daily=sections.get("Resultados demo por día",[])
        total=sum(int(r["Cierres valorados"]) for r in daily)
        body=(f"# {meta['título']}\n\nCorte: {meta['fecha']}. Incluye {len(daily)} jornadas con archivo diario. "
              f"Se registraron {total} cierres demo valorados en las jornadas cubiertas.")
        return table_text(meta["título"],body.split("\n\n",1)[1],sections),sections
    path=meta["fuente"]
    body=clean((ROOT/path).read_text(encoding="utf-8-sig",errors="replace"))
    tables=markdown_tables(body)
    for label,file in TABLES.get(path,[]):tables[label]=sheet(file)
    return body,tables


def library(params,reports=False):
    items=catalog(reports)
    if reports:monthly_reports(items)
    ident=params.get("id")
    if ident:
        meta=items[ident]
        body,tables=document(meta,items)
        if params.get("compare"):
            other=items[params["compare"]]
            second,other_tables=document(other,items)
            comparable={}
            for label in tables.keys() | other_tables.keys():
                comparable[label]=[{"informe":m["título"],**r} for m,t in [(meta,tables),(other,other_tables)] for r in t.get(label,[])]
            tables={"comparación":[meta,other],**comparable}
            body+=f"\n\n────────\n\n{second}"
        return dict(title=meta["título"],source=meta["fuente"],asof=meta["fecha"],rows=[meta],text=body,sections=tables)
    q=norm(params.get("q",""))
    rows=[v for v in items.values() if q in norm(" ".join(str(i) for i in v.values())) and
          (not params.get("tipo") or norm(params["tipo"])==norm(v["tipo"]))]
    from .analytics import date_range, in_window
    bounds=date_range(params)
    kind=params.get("type")
    rows=[v for v in rows if (not kind or norm(kind)==norm(v["tipo"])) and
          in_window(datetime.fromisoformat(v["fecha"]).timestamp()*1000 if v["fecha"] else None,bounds)]
    rows.sort(key=lambda v:datetime.fromisoformat(v["fecha"]).timestamp() if v["fecha"] else 0,reverse=True)
    return dict(title="Report Center" if reports else "Quantitative Research Lab",source="Archivos de informes y estudios del proyecto",
                asof=rows[0]["fecha"] if rows else None,rows=rows)

QUESTIONS = [
    "¿Qué está haciendo Quantum ahora?", "¿Por qué no ha realizado operaciones?",
    "¿Cuál es la estrategia más rentable?", "¿Qué está aprendiendo cada IA?", "¿Qué errores ocurrieron hoy?",
    "¿Qué oportunidades rechazó?", "¿Qué modelos mejoraron?", "¿Cuánto riesgo está utilizando?",
    "¿Qué falta para alcanzar cinco operaciones diarias?", "¿Por qué se cerró la operación con este identificador?",
]


def assistant(params):
    raw=params.get("q",params.get("question","")).strip()
    q=norm(raw)
    now=datetime.now(UTC)
    at=now.isoformat(timespec="seconds")
    today=now.astimezone(BOGOTA).date().isoformat()
    title="Quantum Assistant"
    prompts=[{"consulta":p} for p in QUESTIONS]

    def answer(text,source,evidence=(),cutoff=at):
        return dict(title=title,source=source,asof=cutoff,rows=list(evidence),text=text,sections={"Consultas disponibles":prompts})

    if not q:return answer("Seleccione una consulta para revisar sus registros y fecha de corte.","Consultas estructuradas locales")
    if any(w in q for w in ("cerró","cerro","cerrada","cierre de la operacion","closed trade","why did the trade close")) or params.get("id"):
        key=params.get("id")
        with closing(connect(MEM)) as c:
            if not key:
                found=c.execute("select id from experiences where length(id)>0 and instr(?,id)>0 order by length(id) desc limit 1",(raw,)).fetchone()
                key=found[0] if found else None
            if not key:
                recent=query(c,"select id,source fuente,origin procedencia,symbol instrumento,end_ms from experiences where end_ms is not null order by end_ms desc limit 6")
                for r in recent:r["fecha"]=iso(r.pop("end_ms"))
                return answer("Incluya el identificador del expediente en la pregunta. Estos son los últimos desenlaces registrados.",MEM,recent)
            rows=query(c,"select source fuente,origin procedencia,id,symbol instrumento,state estado,end_ms,outcome from experiences where id=?",(key,))
        if not rows:return answer("No se encontró ese identificador en el índice de experiencias.",MEM)
        for r in rows:
            out=json.loads(r.pop("outcome") or "{}")
            r.update(fecha=iso(r.pop("end_ms")),motivo=out.get("exit_reason") or out.get("reason") or (out.get("broker_report") or {}).get("exit_reason"),
                     neto_usd=out.get("net"),destino="experience")
        row=rows[0]
        msg=f"{row['instrumento']} · {row['procedencia']}. Estado registrado: {row['estado']}. "
        msg+="Motivo de cierre registrado: "+str(row["motivo"])+"." if row["motivo"] else "La fuente no documenta un motivo de cierre."
        return answer(msg,MEM,rows,row["fecha"] or at)
    if any(w in q for w in ("aprend","entren","learn","modelos mejora","models improv","deterior","mejoraron")):
        l=obj(STATUS)
        improving=any(w in q for w in ("mejor","deterior","improv"))
        paired=l.get("paired",[])
        if improving:
            msg="El registro carece de pares prospectivos maduros de versiones distintas para demostrar una mejora." if not paired else "Resultados emparejados de versiones distintas con predicción anterior al desenlace."
            evidence=paired
        else:
            msg=f"Entry y Context disponen de {l.get('eligible')} etiquetas elegibles. Faltan {l.get('next_labels')} para el siguiente ajuste según la revisión. Exit compara salidas en sombra."
            evidence=[{"modelo":"Entry / Context","último_ajuste":l.get("last_fit"),"versión":l.get("version"),"criterio":l.get("review")},
                      {"modelo":"Exit AI","fuente":"evolution23/exit_informe.md","objetivo":"Diferencia de retorno frente al bracket de salida original"}]
        return answer(msg,STATUS,evidence,l.get("utc"))
    if any(w in q for w in ("rentab","profitab","ranking","profitable","mejor estrategia","best strategy")):
        scope="historical_replay" if any(w in q for w in ("histor","backtest")) else "mt5_demo_fill"
        with closing(connect(MEM)) as c:
            rows=query(c,"""select strategy estrategia,count(*) cierres,sum(json_extract(outcome,'$.net')) neto_usd,
                      max(end_ms) fin from experiences where origin=? and end_ms is not null and
                      json_type(outcome,'$.net') in ('integer','real') group by strategy order by neto_usd desc""",(scope,))
        for r in rows:r["fecha"]=iso(r.pop("fin"))
        msg=(f"{rows[0]['estrategia']} encabeza la muestra {scope} por beneficio neto acumulado, con {rows[0]['neto_usd']:.2f} USD en {rows[0]['cierres']} cierres valorados."
             if rows else "Todavía no hay cierres demo confirmados con resultado valorado para ordenar las estrategias por beneficio neto.")
        return answer(msg,MEM,rows)
    if any(w in q for w in ("riesgo","risk","exposicion")):
        from .data import dispatch as operational
        data=operational("risk",{})
        exposure=data.get("exposure")
        msg=(f"El diario registra {exposure:.2f} USD de riesgo reservado en intenciones activas." if isinstance(exposure,(int,float)) else "La fuente no publica el riesgo reservado.")
        if not data.get("online"):msg+=" El estado actual del broker está sin confirmar."
        return answer(msg,data["source"],data.get("sections",{}).get("Presupuesto agregado",[])+data.get("rows",[]),data["asof"])
    if any(w in q for w in ("haciendo","ahora","status","doing","estado actual","actividad actual")):
        hb=obj("evolution/results/observer.json")
        last=hb.get("at_utc")
        fresh=last and 0<=(now-datetime.fromisoformat(last)).total_seconds()<=90
        if not fresh:return answer("El heartbeat está ausente o vencido. La actividad actual del ejecutor queda sin confirmar.","evolution/results/observer.json",cutoff=last)
        evidence=[pick(hb,"mode connection pid at_utc evolution_positions unresolved_intents confirmed_closes")]
        msg=f"El último heartbeat del ejecutor registró modo {hb.get('mode')}, conexión {hb.get('connection')} y {hb.get('evolution_positions')} posiciones de Evolution."
        return answer(msg,"evolution/results/observer.json",evidence,last)
    if any(w in q for w in ("cinco","5 oper","five","5 trade","error","fallo","incident","rechaz","reject","no ha","no oper","no abri","no trad","traded","why hasn't")):
        rel=OUT+f"reports/diario_{today}.md"
        if not (ROOT/rel).exists():return answer("El informe de la jornada de Bogotá todavía no está publicado.",rel)
        body=clean((ROOT/rel).read_text(encoding="utf-8-sig"))
        cutoff=re.search(r"\bhasta ([\dT:,.+\-]+)",body)
        tables=markdown_tables(body)
        if any(w in q for w in ("cinco","5 oper","five","5 trade")):
            rows=[r for r in tables.get("Frecuencia por estrategia y meta de cinco operaciones rentables por jornada",[]) if r.get("Día hábil")==today]
            msg=(f"Hay {rows[0]['Cierres']} cierres en la jornada. Faltan {rows[0]['Faltan para 5 cierres']} para cinco cierres y {rows[0]['Faltan para 5 ganadoras']} para cinco ganadoras." if rows else "La jornada no dispone de un tramo hábil autorizado en el informe.")
        elif any(w in q for w in ("error","fallo","incident")):
            rows=tables.get("Fallos observados",[])+tables.get("Alertas del supervisor",[])
            msg=f"El informe documenta {len(rows)} grupos de fallos o transiciones de alerta en la ventana de Bogotá."
        else:
            rows=tables.get("Rechazos por motivo",[])
            selected=[r for r in rows if r.get("Modalidad")=="decisiones demo"]
            msg=(f"El motivo más frecuente en decisiones demo del informe fue {selected[0].get('Motivo registrado')}, con {selected[0].get('Cantidad')} registros." if selected else "El informe no contiene motivos de rechazo de decisiones demo para la ventana consultada.")
            confirmed=re.search(r"\d+ operaciones con entrada confirmada y \d+ con cierre completo",body)
            if confirmed:msg+=" La reconciliación registra "+confirmed[0]+"."
            if any(w in q for w in ("rechaz","reject")) and cutoff:
                start=int(datetime.fromisoformat(today).replace(tzinfo=BOGOTA).timestamp()*1000)
                stop=int(datetime.fromisoformat(cutoff[1].rstrip(",")).timestamp()*1000)
                with closing(connect(MEM)) as c:
                    rows=query(c,"""select id,source,origin procedencia,strategy estrategia,symbol instrumento,sealed_ms,decision,
                                 coalesce(json_extract(cost,'$.ticket.reason'),json_extract(features,'$.reason'),
                                          json_extract(cost,'$.reason'),decision) motivo
                                 from experiences where accepted=0 and origin!='historical_replay'
                                 and sealed_ms>=? and sealed_ms<? order by sealed_ms desc limit 25""",(start,stop))
                for row in rows:
                    row.update(fecha=iso(row.pop("sealed_ms")),destino="experience")
                msg=f"Se muestran las {len(rows)} oportunidades rechazadas más recientes de los diarios cubiertos hasta el corte. "+msg
        return answer(msg,rel,rows,cutoff[1].rstrip(",") if cutoff else stamp(rel))
    return answer("No hay una consulta estructurada para esa pregunta. Seleccione una de las consultas documentadas.","Consultas estructuradas locales")


def dispatch(name,params):
    if name=="brain":return brain(params)
    if name=="memory":return memory(params)
    if name=="research":return library(params)
    if name=="reports":return library(params,True)
    if name=="assistant":return assistant(params)
    raise KeyError(name)
