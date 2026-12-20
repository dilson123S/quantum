"""Read-only projection of the dedicated forward journal and frozen historical results."""
import json
from contextlib import closing
from datetime import datetime,UTC
from evolution22.status import readonly
from evolution261.data import OUT,PAIR
from .analytics import result
def load(name,default):
    p=OUT/name
    return json.loads(p.read_text(encoding="utf8")) if p.is_file() else default
def load_market_feed():
    from evolution26.feed import OUT as market
    try:
        snap=json.loads((market/"market.json").read_text(encoding="utf8"))
        # The age in the snapshot is relative to its publication time.
        published=(market/"market.json").stat().st_mtime
        result={}
        for symbol in PAIR:
            value=snap.get(symbol,{})
            if value.get("age_ms") is None:continue
            at=datetime.fromtimestamp(published-value["age_ms"]/1000,UTC)
            result[symbol]=dict(utc=at.isoformat(),spread=value.get("spread"),stale=value["age_ms"]<0 or (datetime.now(UTC)-at).total_seconds()>180)
        return result
    except (OSError,ValueError):return {}
def demo_sections():
    from evolution.demo_live import LIVE_DB, CRYPTO, pilot_enabled
    from evolution23.experience import DB as experience_db
    summary=[]; trades=[]
    with closing(readonly(LIVE_DB)) as ledger, closing(readonly(experience_db)) as exp:
        auth=ledger.execute("select * from authority where id=1").fetchone()
        for arm,symbol in CRYPTO.items():
            reports=[]
            for row in ledger.execute("select state,report,attempted_ms from intents where candidate=? order by attempted_ms desc",(arm,)):
                report=json.loads(row["report"] or "{}")
                if not report.get("entry_deals"):continue
                d=report["diagnostics"]
                reports.append(report)
                trades.append(dict(symbol=symbol,estrategia=arm,estado=report["state"],entrada_ms=report["entry_time_ms"],
                    volumen=report["volume"],neto=d["realized_net"],comision_y_tasas=d["commission"],swap=d["swap"],
                    spread_indicativo=d["spread_cost_usd"],deslizamiento_entrada_estimado=d["slippage_cost_usd"]))
            values=[r["diagnostics"]["realized_net"] for r in reports if r["state"]=="CLOSED"]
            count=exp.execute("select count(*) from experiences where origin='mt5_demo_fill' and strategy=? and end_ms is not null",(arm,)).fetchone()[0]
            summary.append(dict(symbol=symbol,estrategia=arm,habilitada=bool(auth and pilot_enabled(ledger,auth,arm)),
                pendiente_validar_lote=bool(auth and not pilot_enabled(ledger,auth,arm) and ledger.execute('select 1 from controls where key=? and value=?',('crypto_conditional_'+symbol,auth['login'])).fetchone()),confirmadas=len(reports),ganadoras=sum(v>0 for v in values),perdedoras=sum(v<0 for v in values),
                neto_realizado=sum(values),experiencias_demo_cerradas=count))
    from evolution22.status import ROOT
    with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as memory:
        decisions=[dict(r) for r in memory.execute("""select symbol,strategy,decision_ms,decision,reason,
            prediction as recomendacion_ia from opportunities where id like 'demo:crypto:%' order by decision_ms desc limit 60""")]
    return {"Especialistas retirados de Deriv-Demo":summary,"Operaciones cripto confirmadas por MT5":trades,
            "Decisiones técnicas demo y recomendación consultiva":decisions}

def page(params):
    h=load("heartbeat.json",{});historical=load("dashboard.json",{})
    with closing(readonly(OUT/"alpha.sqlite3")) as c:
        accounts=[dict(r) for r in c.execute("""select a.book,a.initial+coalesce(sum(case when h.state='CLOSED' then h.net when h.state='OPEN' then h.mark else 0 end),0) equity,
            sum(case when h.state='CLOSED' then 1 else 0 end) closed,sum(case when h.state='OPEN' then 1 else 0 end) open,
            sum(case when h.state='CLOSED' then h.net else 0 end) realized from account a left join holdings h on a.book=h.book group by a.book""")]
        latest=[dict(r) for r in c.execute("select symbol,arm,id,ms,seal,state,reason,vote,features,entry_ms,exit_ms,label from signals where market='crypto' order by seal desc limit 80")]
        for r in latest:
            v=json.loads(r.pop("vote"));f=json.loads(r.pop("features"));lab=json.loads(r.pop("label") or "{}")
            r.update(v,weekend=f["weekend"],vol=f["vol"],eff=f["eff"],net_r=lab.get("r"),origin="hipotética")
        progress=[]
        for sym in PAIR:
            n=c.execute("select count(*) from source where symbol=? and complete=1",(sym,)).fetchone()[0]
            last=c.execute("select max(n) from reviews where symbol=?",(sym,)).fetchone()[0]
            progress.append(dict(symbol=sym,maduras=n,siguiente=last+30 if last else 60,ultima_revision=last))
        monitor=[]
        bound=int(datetime.now(UTC).timestamp())//900*900000
        for sym in PAIR:
            bars=c.execute("select count(*),sum(technical=0),sum(technical=1) from evaluations where symbol=? and state='CLOSED_M15'",(sym,)).fetchone()
            last=c.execute("select * from evaluations where symbol=? and state='CLOSED_M15' order by bar_ms desc limit 1",(sym,)).fetchone()
            states=c.execute("select count(*),sum(state='OPEN'),sum(state='MATURE') from signals where symbol=? and id in (select id||'|AI' from source where complete>=0)",(sym,)).fetchone()
            ind=json.loads(last["indicators"]) if last else {}
            monitor.append(dict(symbol=sym,velas=bars[0],sin_señal=bars[1] or 0,señales=bars[2] or 0,cierre_utc=datetime.fromtimestamp(last["bar_ms"]/1000,UTC).isoformat() if last else None,
                motivo=last["reason"] if last else None,tick_ms=ind.get("quote_ms"),bid=ind.get("bid"),ask=ind.get("ask"),predicciones=states[0],abiertas_IA=states[1] or 0,maduras_IA=states[2] or 0,
                alerta=h.get("error") or ("evaluacion_retrasada" if not last or last["bar_ms"]<bound and datetime.now(UTC).timestamp()-bound/1000>180 else None)))
        latest_feed=load_market_feed()
        for item in monitor:
            quote=latest_feed.get(item["symbol"],{})
            item["tick_estimado_desde_snapshot_utc"]=quote.get("utc")
            item["spread"]=quote.get("spread")
            if quote.get("stale"):item["alerta"]="tick vencido o futuro"
            if not h.get("utc") or (datetime.now(UTC)-datetime.fromisoformat(h["utc"])).total_seconds()>90:item["alerta"]="observador sin actualización"
        open_risk=[dict(r) for r in c.execute("""select book,count(*) posiciones,sum(risk) riesgo_usd,sum(margin) margen_usd from holdings where state='OPEN' group by book""")]
        cursors=[dict(r) for r in c.execute("select * from event_cursor")]
        errors=[dict(r) for r in c.execute("select * from errors order by at desc limit 5")]
        frequency=max(1/86400,(datetime.now(UTC).timestamp()-h.get("start_ms",0)/1000)/86400)
        for r in accounts:r["cierres_por_dia"]=r["closed"]/frequency
        comparisons=[]
        for symbol in PAIR:
            g=c.execute("""select a.id,a.net orig,coalesce(b.net,0) smart,b.state from holdings a
                left join holdings b on b.book=? and b.id=replace(a.id,'|original','|AI')
                where a.book=? and a.state='CLOSED' and not exists(select 1 from signals q where q.id=replace(a.id,'|original','|AI') and q.state in ('PENDING','OPEN'))""",(symbol+" AI",symbol+" original")).fetchall()
            by_book={r["book"]:r for r in accounts}
            comparisons.append(dict(symbol=symbol,parejas_cerradas=len(g),perdidas_evitadas=sum(r["orig"]<0<=r["smart"] for r in g),ganadoras_sacrificadas=sum(r["orig"]>0>=r["smart"] for r in g),incremento_realizado=by_book[symbol+" AI"]["realized"]-by_book[symbol+" original"]["realized"]))
        wk=[dict(r) for r in c.execute("""select h.book,count(*) cierres,sum(h.net) neto from holdings h join signals s using(id)
            where h.state='CLOSED' and json_extract(s.features,'$.weekend')=1 group by h.book""")]
    sections={"Evaluación directa M15":monitor,"Exposición simultánea virtual":open_risk,"Cursores persistentes":cursors,"Últimos errores":errors,"Observación en sombra":[h],"Aprendizaje prospectivo":progress,"Carteras virtuales · acumulado":accounts,"Prospectivo · diferencias realizadas":comparisons,
        "Predicciones selladas y trayectorias hipotéticas":latest,"Prospectivo · fines de semana":wk,
        "Simulación histórica · netos y frecuencia":historical.get("summary",[]),"Histórico · pérdidas y ganancias comparadas":historical.get("paired",[]),
        "Histórico · comportamiento semanal":historical.get("weekend",[])}
    from . import lifecycle,crypto_market
    sections={**crypto_market.sections(),**lifecycle.sections(),**demo_sections(),**sections}
    return result("Crypto Alpha Intelligence","Evolution 2.6.1",[],params,sections,h.get("utc"))
