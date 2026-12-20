from pathlib import Path
import pandas as pd
from evolution20.dashboard import table
from specialist_lab.observer import publish
from .experience import OUT
from .learning import snapshot
from .authority import NAMES


def section():
    info=snapshot()
    publish(OUT/"learning.json",info)
    title="<h2>Aprendizaje y permisos 2.3</h2>"
    summary=dict(Elegibles=info["eligible"],Etiquetas_adicionales_para_revisión=info["next_labels"],
                 Último_entrenamiento=info["last_fit"],Revisión=info["review"],Última_actualización_UTC=info["utc"])
    pieces=[title,table([summary]),table([dict(IA=r["ai"],Nivel=r["level"],Permiso=NAMES[r["level"]]) for r in info["permissions"]])]
    if info["crypto_demo"]:pieces.extend(["<h3>Calibración consultiva cripto demo</h3>",table(info["crypto_demo"])])
    if info["latest_prediction"]:pieces+=["<h3>Última predicción sellada</h3>",table([info["latest_prediction"]])]
    if info["latest_mature"]:pieces+=["<h3>Última experiencia madura</h3>",table([info["latest_mature"]])]
    if info["errors"]:pieces+=["<h3>Errores conservados en los sellos originales</h3>",table(info["errors"])]
    pieces += [table(info["origins"]),table([dict(Motivo=k,Experiencias=n) for k,n in info["exclusions"].items()])]
    import json
    audit=OUT/"capture_audit.json"
    if audit.exists():
        data=json.loads(audit.read_text(encoding="utf8"))
        pieces+=['<h3>Auditoría de captura</h3>',table([dict(Origen=k,Sellos=v.get("total_seals"),
            Referencias_con_error_original=len(v.get("reference_errors",[])),Corte=data["asof_utc"])
            for k,v in data["sources"].items()])]
    for name,fname,cols in (("EURUSD","eur_metrics.csv",["policy","cost","per_market_day","delta_core_usd","dd_pct"]),
                       ("Exit AI","exit_metrics.csv",["cost","per_market_day","delta_usd","early_profit_forgone","dd_pct"])):
        if (OUT/fname).exists():pieces.extend(["<h3>"+name+" · replay histórico</h3>",table(pd.read_csv(OUT/fname)[cols])])
    if info["paired"]:pieces.append(table(info["paired"]))
    else:pieces.append("<p>El beneficio incremental prospectivo sigue sin pares maduros de campeón y aspirante.</p>")
    pieces.append('<p><a href="../../evolution23/INFORME_2_3.md">Informe 2.3</a> · <a href="../../evolution23/results/learning.json">Estado del aprendizaje</a></p>')
    return "".join(pieces)
