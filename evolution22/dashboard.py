"""Adaptive panel rendered by the supervised observer."""
import json
import pandas as pd
from .status import OUT,ROOT,inspect,readonly
from contextlib import closing


def section():
    from evolution20.dashboard import table
    from specialist_lab.observer import publish
    snapshot=inspect()
    with closing(readonly(ROOT/"evolution20/results/shadow.sqlite3")) as db:
        exists=db.execute("select 1 from sqlite_master where name='advice_exits22'").fetchone()
        exits=db.execute("select count(*) from advice_exits22").fetchone()[0] if exists else 0
    snapshot["exit_observations"]=exits
    publish(OUT/"learning_status.json",snapshot)
    registry=json.loads((OUT/"intelligence_registry.json").read_text())
    rb=json.loads((ROOT/"evolution21/results/registry.json").read_text())
    source=snapshot["hypothetical_by_source"]
    text=['<h2>Inteligencia adaptativa 2.2</h2>',
          '<p><a href="../../evolution22/INFORME_2_2.md">Informe de validación</a> · <a href="../../evolution22/INVENTARIO_IA.md">Inventario de IA</a></p>',
          table([dict(Modelo="Return Boost y Ridge EURUSD",Uso="Consultivo",Versiones=len(rb["versions"]),Champion=rb["champion"]),
                 dict(Modelo="Entry AI y Context AI",Uso="Consultivo",Versiones=len(registry["versions"]),Champion=registry["champion"]),
                 dict(Modelo="Exit AI",Uso="Consejos de salida registrados",Observaciones=exits)]),
          table([dict(Origen=k,**v) for k,v in source.items()]),
          table([dict(Predicciones_22=snapshot["sealed22"],Entradas_MT5_últimas_24h=snapshot["confirmed_demo_entries_24h"],
                      Cierres_MT5=snapshot["confirmed_demo_closes"],Meta_diaria="5 a 10",**snapshot["eligibility"])]),
          '<h3>Aprendizaje prospectivo por oportunidad</h3>']
    if snapshot["quality"]:text.append(table([dict(Modelo=k,**v) for k,v in snapshot["quality"].items()]))
    else:text.append('<p>Esperando oportunidades adicionales con señal técnica válida.</p>')
    for p in snapshot["recent"][:5]:
        text.append(table([dict(UTC=p["decision_utc"],Oportunidad=p["id"],Decisión=p["action"],Motivo=p["reason"],
                    Retorno_estimado_R=p["return_boost"],Entrada=(p["entry"] or {}).get("action"),
                    Contexto=(p["context"] or {}).get("action"),Salida=(p["exit"] or {}).get("action"))]))
    metric_files=[OUT/"portfolio_metrics.csv",OUT/"portfolio_coordinated_metrics.csv"]
    frames=[pd.read_csv(p).query("cost==1") for p in metric_files if p.exists()]
    if frames:
        text.extend(['<h3>Validación histórica con capital compartido</h3>',table(pd.concat(frames)[["policy","n","per_market_day","net_usd","delta_core_usd","dd_pct"]])])
    exits=pd.read_csv(OUT/"exits_summary.csv").query("cohort=='all' and fold=='pooled'")
    text.extend(['<h3>Calidad de salida en los mismos ticks</h3>',table(exits[["policy","trades","modified","delta","profit_forgone"]])])
    review=OUT/"intelligence_live_review.json"
    if review.exists():
        feedback=json.loads(review.read_text())
        text.append(table([dict(Revisión=feedback["status"],Etiquetas=feedback["eligible"],
                Nuevas=feedback["new_since_fit"],Versiones_entrenadas=len(registry["versions"]),Comparación=feedback["prospective_pairs"])]))
    return "".join(text)
