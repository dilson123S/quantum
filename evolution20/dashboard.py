"""Local dashboard generated from three independent ledgers."""
from contextlib import closing
from datetime import datetime,UTC
from html import escape
import json
import os
import sqlite3
import tempfile
import pandas as pd
from .rules import OUT,ARMS,session
ROOT=OUT.parents[1]
def read(path):return json.loads(path.read_text(encoding="utf-8-sig"))
def table(items):
    return pd.DataFrame(items).to_html(index=False,border=0,float_format=lambda x:f"{x:,.2f}",escape=True)
def ro(p):return sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True,timeout=3)
def render():
    h=read(ROOT/"evolution/results/observer.json");equity=h.get("account",{}).get("equity")
    now=datetime.now(UTC); cutoff=now.timestamp()*1000
    with closing(ro(ROOT/"evolution/runtime/demo-live.sqlite3")) as c:
        deals=c.execute("select candidate,report from intents where state='CLOSED' and report is not null").fetchall()
        live=[(k,json.loads(r)) for k,r in deals]
        reserve=c.execute("select coalesce(sum(json_extract(packet,'$.risk')),0) from intents where state not in ('REJECTED','CLOSED')").fetchone()[0]
    html=['<h1>Quantum Evolution 2.3</h1>',f'<p>{now:%Y-%m-%d %H:%M:%S} UTC</p><h2>Deriv-Demo · coordinador compartido</h2>',
        table([dict(Ejecutor=h.get("pid"),Conexión=h.get("connection"),B1=h.get("champion"),Nasdaq=h.get("pilot_m30"),USDJPY_Tokio=h.get("tokyo_m15"),Equity=equity,Reserva_USD=reserve,Posiciones=h.get("evolution_positions"))])]
    html+=[table([dict(Estrategia=k,**{f'Cierres_{d}d':sum(v["exit_time_ms"]>cutoff-d*86400000 for v in g) for d in (1,7,30)},Neto_USD=sum(v["diagnostics"]["realized_net"] for v in g)) for k in sorted({k for k,_ in live}|{"Global"}) for g in [[v for s,v in live if k=="Global" or s==k]]])]
    lab=ROOT/"evolution21/results"
    from evolution22.dashboard import section
    html.append(section())
    from evolution23.panel import section as learning_panel
    html.append(learning_panel())
    if (lab/"live_review.json").exists():
        review=read(lab/"live_review.json");registry=read(lab/"registry.json")
        html+=['<h2>Selector económico experimental</h2>',table([dict(Versiones=len(registry["versions"]),Champion=registry["champion"],Challenger=registry["challenger"],Maduras_elegibles=review["eligible"],Reentrenamiento=review["status"])]),
               table([dict(Versión=k,**v) for k,v in review["scores"].items()]) if review["scores"] else '<p>Aún no hay etiquetas maduras con predicción 2.1 sellada.</p>']
    if (lab/"replay_1.json").exists():
        fr=pd.read_json(lab/"replay_1.json");fr=fr[fr.capital==fr.capital.min()]
        html+=['<h2>Frecuencia y utilidad simuladas frente a los tres especialistas demo</h2>',table(fr[["policy","n","per_market_day","net_usd","mean_r","delta","dd_pct","delta_p05_usd","delta_p95_usd"]])]
    if (lab/"frontier.csv").exists():
        html+=['<p><a href="../../evolution21/INFORME_2_1.md">Informe económico 2.1</a> · <a href="../../evolution21/results/frontier.csv">Frontera de frecuencia y beneficio</a></p>']
    html+=['<a href="../../evolution/results/dashboard.html">Panel de ejecución y reconciliación</a><h2>Histórico compartido · enero a septiembre de 2026</h2>']
    books=pd.concat([pd.read_json(f) for pat in ("books_*.json","breadth_*.json") for f in OUT.glob(pat)],ignore_index=True)
    cap=books.capital.min()
    main=books[(books.capital==cap)&(books.cost==1)].sort_values("net_usd",ascending=False)
    html+=['<p>Objetivo de cinco operaciones por jornada con ticks. Los nombres target indican amplitud del universo ensayado. La frecuencia obtenida aparece en la tabla.</p>',table(main[["book","n","per_market_day","net_usd","delta","mean_r","pf","dd_pct","cost_usd","delta_p05_usd","delta_p95_usd"]].rename(columns={"book":"Cartera","n":"Cierres","per_market_day":"Por jornada","net_usd":"Neto USD","delta":"Δ frente a 1.3","mean_r":"Expectativa R","pf":"PF","dd_pct":"Drawdown %","cost_usd":"Costos USD"}))]
    observations=OUT/"selectors_1.json"
    if observations.exists():
        comparison=pd.read_json(observations)
        html+=['<h2>Selector M15 S&amp;P 500 · comparación histórica</h2>',table(comparison[comparison.capital==cap][["policy","portfolio_net","closes","forgone_profit_r","avoided_loss_r","r_per_opportunity","r_per_accepted"]])]
    html+=['<h2>Regímenes observados por Evolution 1.3</h2>',table([{"Instrumento":s,"Régimen":r} for s,r in h.get("regimes",{}).items()])]
    ext=OUT/"external_ticks.json"
    if ext.exists():html+=['<h2>Octubre–noviembre · pruebas individuales con ticks de MT5</h2>',table(read(ext))]
    html+=['<h2>Observación prospectiva · simulaciones</h2>']
    hb=OUT/"heartbeat.json"
    if hb.exists():
        state=read(hb);html+=[table([dict(Observador=state["pid"],Heartbeat_UTC=state["utc"],Último_error=state.get("error"))])]
    db=OUT/"shadow.sqlite3"
    if db.exists():
        with closing(ro(db)) as c:
            stats=pd.read_sql_query("select decision as decision,state as estado,count(*) as oportunidades from opportunities join paths using(id) group by 1,2",c)
            rows=pd.read_sql_query("select symbol,strategy,signal_ms,decision,json_extract(features,'$.regime') as regime,prediction,outcome from opportunities join paths using(id) order by signal_ms desc limit 12",c)
            matured=c.execute("select prediction,outcome from opportunities join paths using(id) where state='MATURE'").fetchall()
        html+=[table(stats) if len(stats) else '<p>Esperando la primera oportunidad sellada.</p>',table(rows) if len(rows) else '']
        comparison=[]
        for key in ("champion_expected_r","challenger_expected_r"):
            pairs=[(p[key],o["r"]) for p,o in [(json.loads(x),json.loads(y)) for x,y in matured] if key in p]
            comparison.append(dict(Modelo=key,Etiquetas=len(pairs),Aceptadas=sum(v>0 for v,r in pairs),
                Beneficio_descartado_R=sum(max(0,r) for v,r in pairs if v<=0),
                Pérdida_evitada_R=-sum(min(0,r) for v,r in pairs if v<=0),
                R_por_oportunidad=sum(r for v,r in pairs if v>0)/len(pairs) if pairs else None))
        html+=[table(comparison)]
    model=read(ROOT/"specialist_lab/results/models/registry.json");rev=read(ROOT/"specialist_lab/results/models/daily_review.json")
    sh=read(ROOT/"specialist_lab/prospective/observer.json")
    html+=['<h2>IA consultiva y aprendizaje</h2>',table([dict(Referencia=model["champion"],Aspirantes=str(model["challengers"]),Versión=model["candidate"],Maduras_1_3=sh['path_counts'].get('MATURE',0),Última_revisión=rev['status'])]),
        '<p><a href="../../specialist_lab/results/dashboard.html">Predicciones y resultados Champion–Challenger 1.3</a></p>',
        '<p><a href="frequency.csv">Frecuencia por mercado y período</a> · <a href="universe.csv">Contratos MT5</a> · <a href="opportunity_diagnostics.csv">Resultados por contexto y costos</a></p>']
    with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=OUT,delete=False) as f:
        f.write('<!doctype html><html lang="es"><meta charset="utf-8"><meta http-equiv="refresh" content="45"><title>Quantum Evolution 2.3</title><style>body{font:15px system-ui;color:#123341;margin:2rem}td,th{padding:.45rem;border-bottom:1px solid #ccd8dc;max-width:32rem;overflow-wrap:anywhere}table{border-collapse:collapse}h2{margin-top:2rem}</style>'+''.join(html)+'</html>')
    os.replace(f.name,OUT/'dashboard.html')
if __name__=="__main__":render()
