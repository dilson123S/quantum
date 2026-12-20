"""Command Center projection of the isolated research and prospective journals."""
from datetime import datetime,UTC
import csv,json
from contextlib import closing
from evolution22.status import readonly
from evolution26.feed import OUT,ROOT,CRYPTOS,SYNTH,TRAD
from .analytics import result

VIEWS={"multimarket","crypto26","synthetic26","weekend26"}
def load(name,default):
    path=OUT/name
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else default
def evidence():
    hb=load("heartbeat.json",{})
    with closing(readonly(OUT/"shadow.sqlite3")) as c:
        # Query journal directly, including after observer restart.
        rows=[dict(r) for r in c.execute("""select symbol,arm,market,ms,seal,state,reason,features,vote,label from signals
               order by seal desc limit 150""")]
        for r in rows:
            f=json.loads(r.pop("features"));v=json.loads(r.pop("vote"));o=json.loads(r.pop("label") or "{}")
            r.update(weekend=f.get("weekend"),side=f.get("side"),volatility=f.get("vol"),prediction=v.get("expected_r"),
                model=v.get("version"),net_r=o.get("r"),origin="demo MT5 de referencia" if r["market"]=="traditional" else "hipotético")
        models=[dict(r) for r in c.execute("select arm,n,version,trained_ms from models order by trained_ms desc limit 50")]
        holdings=[dict(r) for r in c.execute("select book,market,symbol,state,reason,lot,risk,margin,net,mark from holdings order by rowid desc limit 100")]
        totals=[dict(r) for r in c.execute("select market,state,count(*) as n from signals group by market,state")]
    return hb,rows,models,holdings,totals
def sections(view):
    hb,rows,models,holdings,totals=evidence();live=load("market.json",{});stats=load("decision.json",{})
    stamp=hb.get("utc")
    age=(datetime.now(UTC)-datetime.fromisoformat(stamp)).total_seconds() if stamp else None
    alerts=[dict(origen="observador",error=hb.get("error") or "heartbeat vencido") ] if hb.get("error") or age is None or age>120 else []
    alerts.extend(dict(origen=n,error=v["estado"],age_ms=v["age_ms"]) for n,v in live.items() if v["market"]!="traditional" and v["estado"]!="cotización fresca")
    books=hb.get("books",[])
    historical=stats.get("advisers",[])
    if view in ("research","multimarket"):
        research=stats.get("books",[])
    else:research=[]
    if view=="risk":return {"Capital Intelligence · libros simulados 2.6":books,"Asignación hipotética por instrumento":holdings}
    if view=="radar":return {"Señales naturales Crypto y Synthetic · sombra":rows[:40]}
    if view=="brain":return {"Modelos prospectivos · consultivos":models,"Calibraciones históricas por especialista":historical,"Aportación de la IA en simulación":stats.get("brain_economics",[]),"Experiencias por mercado y estado":totals,
        "Estado del aprendizaje especializado":[dict(regla="60 etiquetas por especialista, luego 30 nuevas",
            modelos=len(models),champion="técnico congelado",autoridad="sombra")]}
    if view=="research":return {"2.6 · evaluación histórica final · 7.980,61 USD":research,"Exploración sin selección y estrés de costos":stats.get("raw",[])}
    if view=="weekend26":
        return {"Últimas señales selladas · fin de semana UTC":[r for r in rows if r["weekend"]],
            "Resultados históricos de fin de semana · muestra final":stats.get("weekend",[]),
            "Aprendizaje prospectivo":models,"Libros virtuales":books}
    if view in ("crypto26","synthetic26"):
        market="crypto" if view=="crypto26" else "synthetic"
        return {"Mercado y contratos":[v for v in live.values() if v["market"]==market],
            "Señales y resultados hipotéticos":[r for r in rows if r["market"]==market],
            "Modelos del mercado":[r for r in historical+models if r["arm"].split("/")[0] in (CRYPTOS if market=="crypto" else SYNTH)],
            "Investigación · controles y selección":[r for r in stats.get("specialists",[]) if r["market"]==market]}
    w=json.loads((ROOT/"evolution/results/observer.json").read_text(encoding="utf8"))
    return {"Ejecución tradicional · Deriv-Demo":[dict(version="2.5-B",pid=w["pid"],heartbeat=w["at_utc"],connection=w.get("connection"),
            positions=w.get("evolution_positions"),pending=w.get("unresolved_intents"))],
        "Supervisión de observadores 2.6":[dict(pid=hb.get("pid"),heartbeat=hb.get("utc"),authority=hb.get("authority"),error=hb.get("error"))],
        "Alertas · alimentación o proceso":alerts,"Mercados e instrumentos":list(live.values()),"Carteras hipotéticas":books,"Experiencias · prospectivas":totals,
        "Histórico reservado · carteras":research}
def page(view,params):
    return result(dict(multimarket="Multi-Market Overview",crypto26="Crypto Center",synthetic26="Synthetic Center",weekend26="Weekend Intelligence")[view],
        "Quantum Evolution 2.6",[],params,sections(view),load("heartbeat.json",{}).get("utc"))


