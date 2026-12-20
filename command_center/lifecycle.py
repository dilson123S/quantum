"""Command Center read model for actual deals and separate hypothetical policies."""
import json
from contextlib import closing
from evolution22.status import ROOT,readonly

def demo_performance(ledger):
    from evolution23.periodic import ledger as read_closes,BOGOTA
    from datetime import datetime
    from collections import defaultdict
    at=datetime.now(BOGOTA);today=int(at.replace(hour=0,minute=0,second=0,microsecond=0).timestamp()*1000)
    _,rows=read_closes(ledger,0,int(at.timestamp()*1000)+1)
    groups=defaultdict(list);groups["Acumulado"]=rows;groups["Hoy Bogotá"]=[r for r in rows if r["end"]>=today]
    for r in rows:
        groups[r["symbol"]].append(r);groups[r["strategy"]].append(r)
    result=[]
    for scope,group in groups.items():
        gains=sum(max(0,r["net"]) for r in group);loss=-sum(min(0,r["net"]) for r in group)
        equity=peak=dd=0.;rs=[]
        for r in group:
            equity+=r["net"];peak=max(peak,equity);dd=max(dd,peak-equity)
            if r["r"] is not None:rs.append(r["r"])
        result.append(dict(ámbito=scope,cierres=len(group),ganadoras=sum(r["net"]>0 for r in group),
            perdedoras=sum(r["net"]<0 for r in group),neto_usd=round(equity,2),profit_factor=gains/loss if loss else None,
            expectativa_r=sum(rs)/len(rs) if rs else None,dd_realizado_usd=round(dd,2)))
    controls=dict(ledger.execute("select key,cast(value as real) from controls where key in ('tagged_peak','tagged_last','sampled_max_equity_dd')"))
    if "tagged_last" in controls:
        result[0].update(dd_equity_actual_usd=round(controls["tagged_peak"]-controls["tagged_last"],2),
            dd_equity_máximo_desde_instrumentación_usd=controls.get("sampled_max_equity_dd"))
    return result

def path_statistics(src):
    from collections import defaultdict
    by=defaultdict(list)
    for r in src.execute("select * from smart_paths where substr(policy,1,3)!='JT_' order by end_ms,id"):
        by[r["arm"],r["policy"]].append(r)
    out=[]
    for (arm,name),rows in by.items():
        closed=[r for r in rows if r["state"] in ("TP","SL","TIME60")]
        hits=[r for r in closed if r["state"]=="TP"];equity=peak=dd=0.;returns=[]
        for r in closed:
            if r["net_unit"] is None or not r["risk_unit"]:continue
            net=r["net_unit"]/r["risk_unit"];returns.append(net);equity+=net;peak=max(peak,equity);dd=max(dd,peak-equity)
        def avg(values):
            a=[v for v in values if v is not None]
            return sum(a)/len(a) if a else None
        priced=[r["net_unit"] for r in closed if r["net_unit"] is not None]
        out.append(dict(especialista=arm,política=name,candidatos=len(rows),resueltos=len(closed),
            objetivos=len(hits),frecuencia_tp_resueltos=len(hits)/len(closed) if closed else None,
            minutos_hasta_tp=avg((r["end_ms"]-r["entry_ms"])/60000 for r in hits),
            valorados=len(priced),neto_usd_por_lote=sum(priced) if priced else None,
            mfe_medio_usd_lote=avg(r["mfe"] for r in closed),mae_medio_usd_lote=avg(r["mae"] for r in closed),
            retroceso_medio_hasta_tp_usd_lote=avg(r["retracement"] for r in hits),
            financiación_modelada_usd_lote=avg(r["carry"] for r in closed),
            reserva_estrés_media_por_lote=avg(r["carry_stress"] for r in closed),
            financiación_desconocida=sum(r["net_unit"] is None for r in closed),expectativa_r=avg(returns),
            base_precios="ticks archivados ajustados al bid/ask directo de entrada; diferencial posterior estimado",
            dd_cierres_igual_riesgo_r=dd if returns else None))
    return out

def profit_portfolio(episodes):
    """Shared demo admissions, marked at observed checkpoints, one ticket per entry."""
    from collections import defaultdict
    events=defaultdict(list);out=[]
    for ticket,tr in episodes:
        if tr.get("awaiting_broker") or not tr.get("eligible") or not all("end" in p for p in tr["policies"].values()):continue
        for k,p in tr["policies"].items():
            u=tr["terms"]
            events[k].append((u["entry_ms"],ticket,0.,u["risk"]))
            for sample in tr.get("checkpoints",[]):
                if sample["at"]<p["end"]:
                    obs=sample["values"][k];events[k].append((sample["at"],ticket,obs["net"],u["risk"]*obs["qty"]/u["volume"]))
            events[k].append((p["end"],ticket,p["net"],0.))
    for k in "ABCDE":
        positions={};peak=dd=exposure=0.
        for _,ticket,net,risk in sorted(events[k]):
            positions[ticket]=(net,risk);value=sum(v[0] for v in positions.values())
            peak=max(peak,value);dd=max(dd,peak-value);exposure=max(exposure,sum(v[1] for v in positions.values()))
        out.append(dict(policy=k,tickets=len(positions),net_usd=sum(v[0] for v in positions.values()),
            sampled_drawdown_usd=dd,peak_allocated_risk_usd=exposure,admissions="same_confirmed_entries"))
    return out

def reaction_sections(src,life,stamp):
    from collections import defaultdict
    import numpy as np
    if not src.execute("select 1 from sqlite_master where name='reaction_events'").fetchone():return {}
    metrics=defaultdict(list)
    def duration(name,end,begin=0):
        if end is not None and begin is not None and end>=begin:metrics[name].append(end-begin)
    recent=[];pending=0
    for ticket,seal,raw,post in src.execute("select ticket,seal,body,first_quote from reaction_events order by rowid desc limit 1500"):
        x=json.loads(raw)
        if not x.get("initial"):
            duration("Antiguedad del tick recibido",x["received"],x["quote_ms"])
            if x["type"]=="closed_bar":
                duration("Cierre a vela disponible observada",x["available"],x["bar"])
                duration("Cierre a deteccion",x["detected"],x["bar"])
                duration("Cierre a sello prioritario",seal,x["bar"])
            else:duration("Tick a deteccion intravela",x["detected"],x["event"])
            duration("Deteccion a inicio de analisis",x["analysis"],x["detected"])
            duration("Analisis a sello",seal,x["analysis"])
            duration("Sello a siguiente tick directo observado",post,seal)
            duration("Sello a primer tick archivado",x.get("next_archive_ms"),seal)
            duration("Sello a recepcion del siguiente tick",x.get("post_received"),seal)
            for k,v in x["timing"].items():duration(k,v)
        if post is None and stamp-seal<=60000:pending+=1
        if len(recent)<35:
            recent.append(dict(posicion=ticket,instrumento=x["symbol"],tipo=x["type"],eventos=x["flags"],
                evento_ms=x["event"],tick_ms=x["quote_ms"],recepcion_ms=x["received"],vela_disponible_ms=x["available"],
                deteccion_ms=x["detected"],inicio_ms=x["analysis"],fin_ms=x["finish"],sello_ms=seal,
                siguiente_tick_observado_ms=post,primer_tick_archivado_ms=x.get("next_archive_ms"),
                recepcion_posterior_ms=x.get("post_received"),tesis=x["thesis"]["state"],consultivo=x["decisions"],inicio_observacion=x["initial"]))
    live=[]
    for ticket,raw in src.execute("select ticket,body from reaction_state order by rowid desc limit 50"):
        v=json.loads(raw)
        live.append(dict(posicion=ticket,instrumento=v["symbol"],edad_tick_ms=stamp-v["quote_ms"],tesis=v["status"],
            ultimo_sello=v["seal"],recepcion=v["received"],seguimiento="reciente" if stamp-v["received"]<30000 else "sin muestra reciente"))
    audit=ROOT/"evolution23/results/fill_audit.json"
    transport=json.loads(audit.read_text(encoding="utf8")).get("transport",[]) if audit.exists() else []
    for item in transport:
        duration("MT5 order_send ida y vuelta",item["roundtrip_ms"])
        duration("Intencion a preenvio",item["guard_ms"],item["intent_ms"])
        for order in item["orders"]:
            duration("Recepcion a confirmacion servidor",order.get("done_ms"),order.get("received_ms"))
    speeds=[]
    for bar,first in life.execute("""select v.bar,min(v.seal) from profit_votes v join profit_tracks t using(ticket)
            where v.bar>t.start group by v.ticket,v.bar order by v.bar desc limit 1500"""):
        duration("Cierre a sello periodico",first,bar)
    for ticket,state,raw in life.execute("select ticket,state,json_extract(body,'$.reaction') from profit_tracks where json_type(body,'$.reaction')='object' order by start desc limit 100"):
        r=json.loads(raw)
        speeds.append(dict(ticket=ticket,estado=state,comparable=r.get("paired",False),observaciones=r["observations"],
            coste_computacional=r["samples"],resultados=r.get("outcomes"),brecha=r.get("gap",False)))
    percentiles=[]
    for label,values in metrics.items():
        p=np.percentile(values,[50,95,99,100])
        percentiles.append(dict(etapa=label,n=len(values),p50_ms=round(float(p[0]),3),p95_ms=round(float(p[1]),3),
            p99_ms=round(float(p[2]),3),max_ms=round(float(p[3]),3)))
    trials=[dict(id=k,estado=state,**json.loads(body)) for k,state,body in src.execute("select id,state,body from financing_trials order by seal desc limit 80")]
    counts=[dict(mercado=m,instrumento=s,senales=n,velas=b,seguimientos=t) for m,s,n,b,t in src.execute("""
        select s.market,s.symbol,count(*),count(distinct s.ms),count(f.id) from signals s
        left join financing_trials f on f.id=s.id where s.reason='financing_window' group by s.market,s.symbol""")]
    paired=[r["resultados"] for r in speeds if r["comparable"] and r.get("resultados")]
    totals=[]
    for k,label in zip("ABCD",["Periodica","Adaptativa","Prioritaria","Hibrida confirmada"]):
        legs=[r[k] for r in paired]
        totals.append(dict(politica=k,frecuencia=label,pares=len(legs),
            neto_virtual_USD=sum(p["net"] for p in legs) if legs else None,
            incremental_USD=sum(p["vs_periodic"] for p in legs) if legs else None,
            perdidas_reducidas=sum(p["reduced_loss"] for p in legs),falsas_alarmas=sum(p["false_alarm"] for p in legs),
            cierres_prematuros=sum(p["premature"] for p in legs),
            protegido_USD=sum(p["protected"] for p in legs) if legs else None,
            sacrificado_USD=sum(p["sacrificed"] for p in legs) if legs else None))
    return {"Impacto economico de la velocidad":totals,"Latencias de reaccion y transporte":percentiles,"Eventos prioritarios y tesis":recent,
        "Ultimas cotizaciones por posicion":live,"Transporte demo confirmado":transport[-20:],
        "Comparacion de velocidad A-D":speeds or [dict(pares=0,estado="Pendiente de entrada prospectiva")],
        "Decisiones en espera de cotizacion":[dict(pendientes=pending)],
        "Rechazos por financiacion":counts,"Financiacion virtual a lote minimo":trials}

def execution_precision(src):
    from evolution26.entry_precision import WINDOWS
    from collections import defaultdict
    from statistics import median
    coverage=[]
    for r in src.execute("""select l.source,l.reason,count(*),count(distinct l.episode),
            sum(l.episode is null),count(distinct l.market||'/'||l.bound),
            count(distinct case when f.state='mature' or
               (s.state='MATURE' and s.seal<s.entry_ms and s.entry_ms<s.exit_ms and json_type(s.label,'$.cost') in ('real','integer'))
               then l.episode end),
            count(distinct case when f.state in ('open','waiting') or s.state in ('OPEN','PENDING') then l.episode end)
            from rejection_links l left join signals s on s.id=l.signal_id
            left join financing_trials f on f.id=l.signal_id group by l.source,l.reason order by 1,2"""):
        source,why,n,episodes,missing,windows,mature,active=r
        coverage.append(dict(origen=source,motivo=why,registros=n,episodios=episodes,
            repetidos=n-missing-episodes,sin_direccion_o_temporalidad=missing,
            ventanas_de_exposicion=windows,referencias_maduras=mature,en_seguimiento=active))
    totals=src.execute("""select count(*),count(distinct episode),sum(episode is null),
                     count(distinct case when episode is not null then market||'/'||bound end) from rejection_links""").fetchone()
    outcomes=[]
    for source,reason,goal,n,pending,unpriced,won,lost in src.execute("""with canonical as (
        select *,row_number() over(partition by source,reason,episode order by rowid) as ordinal
        from rejection_links where episode is not null), paths as (
        select l.source,l.reason,l.episode,l.signal_id,p.policy,p.state,p.net_unit
        from canonical l join smart_paths p on p.id=l.signal_id
        where ordinal=1 and p.policy in ('ORIGINAL','TIME60','REJECTED_BRACKET','REJECTED_TIME60'))
        select source,reason,policy,count(distinct episode),sum(state='OPEN'),
          sum(state!='OPEN' and net_unit is null),sum(net_unit>0),sum(net_unit<0)
        from paths group by source,reason,policy"""):
        outcomes.append(dict(origen=source,motivo=reason,objetivo=goal,episodios=n,
            trayectorias_abiertas=pending,sin_precio=unpriced,referencias_ganadoras=won,referencias_perdedoras=lost))
    rows=defaultdict(list)
    price_groups=defaultdict(list)
    for state,b in src.execute("select state,body from entry_trials where json_extract(plan,'$.version')>=2 order by bound,id"):
        trial=json.loads(b)
        timing=trial.get("timing") or {}
        priced=trial.get("price_results",{})
        if state=="mature" and "immediate" in priced:
            for name,item in priced.items():
                price_groups[name].append((item,priced["immediate"]))
        for k,leg in timing.get("legs",{}).items():
            rows[k].append((state,leg,trial,timing))
    stats=[]
    for k in WINDOWS:
        data=rows[k]
        paired=[(leg["result"],tr["legs"]["A"]["result"]) for state,leg,tr,exp in data if state=="mature" and leg.get("result")]
        lat=[leg["latency_ms"] for _,leg,_,_ in data if "latency_ms" in leg]
        arrivals=[exp["first_quote_ms"]-exp["observation"]["seal"] for _,_,_,exp in data if exp.get("first_quote_ms")]
        stats.append(dict(ventana=k,observaciones=len(data),pares_maduros=len(paired),
            confirmadas_vencidas=sum(leg.get("confirmed",False) and leg["status"]=="expired" for _,leg,_,_ in data),
            latencia_mediana_al_fill_ms=median(lat) if lat else None,
            latencia_mediana_primer_tick_observado_ms=median(arrivals) if arrivals else None,
            costo_R=sum(x["cost_common_r"] for x,a in paired) if paired else None,
            costo_USD_lote_minimo=sum(x["cost_usd_min"] for x,a in paired) if paired and all(x["cost_usd_min"] is not None for x,a in paired) else None,
            rentables_capturadas=sum(x["common_r"]>0 for x,a in paired),
            rentables_nuevas=sum(x["common_r"]>0>=a["net_r"] for x,a in paired),
            rentables_desaprovechadas=sum(x["common_r"]<=0<a["net_r"] for x,a in paired),
            ganancia_sacrificada_R=sum(max(0,max(0,a["net_r"])-max(0,x["common_r"])) for x,a in paired) if paired else None,
            incremental_vs_inmediata_R=sum(x["common_r"]-a["net_r"] for x,a in paired) if paired else None))
    return {"Ventanas posteriores a confirmación · simulación prospectiva":stats,
        "Precio ejecutable · carteras al mismo horizonte":[dict(politica=k,pares=len(group),
            entradas=sum(x["entered"] for x,a in group),neto_R=sum(x["net_r"] for x,a in group),
            incremental_a_igual_riesgo_R=sum(x["equal_risk_r"]-a["equal_risk_r"] for x,a in group)
                if all("equal_risk_r" in x and "equal_risk_r" in a for x,a in group) else None,
            incremental_R=sum(x["net_r"]-a["net_r"] for x,a in group),
            costos_R=sum(x["cost_r"] for x,a in group),
            costos_USD_lote_minimo=sum(x["cost_usd_min"] for x,a in group) if all(x["cost_usd_min"] is not None for x,a in group) else None,
            rentables_capturadas=sum(x["net_r"]>0 for x,a in group),
            rentables_desaprovechadas=sum(x["net_r"]<=0<a["net_r"] for x,a in group))
            for k,group in sorted(price_groups.items())],
        "Referencias hipotéticas de rechazos por objetivo":outcomes,
        "Cobertura prospectiva de rechazos":coverage,
        "Cobertura única entre fuentes":[dict(registros=totals[0],episodios=totals[1],sin_clave=totals[2] or 0,
            registros_adicionales_mismo_episodio=totals[0]-totals[1]-(totals[2] or 0),ventanas_compartidas=totals[3])],
        "Trazabilidad reciente de precio y confirmación":[dict(id=i,ms=t,etapa=k,tick=q,condiciones=json.loads(raw))
            for i,t,k,q,raw in src.execute("select * from entry_checks order by at desc limit 25")]}


def sections():
    path=ROOT/"evolution23/results/lifecycle.sqlite3"
    if not path.exists():return {}
    result=[];decisions=[];alts=[];progress=[]
    from evolution.bracket_pilot import ARM,FLAG,POLICY,PREFIX,EXPANDED
    from evolution.demo_live import LIVE_DB
    with closing(readonly(LIVE_DB)) as ledger:
        performance=demo_performance(ledger)
        actual={r[0]:json.loads(r[1] or "{}").get("diagnostics",{}).get("realized_net") for r in ledger.execute("select signal,report from intents where signal like 'demo:crypto:%'")}
        flag=ledger.execute("select value from controls where key=?",(FLAG,)).fetchone()
        enabled=[dict(especialista=k[len(PREFIX):],politica=EXPANDED,activo=False,desde_ms=int(v)) for k,v in ledger.execute("select key,value from controls where key glob ? order by key",(PREFIX+"*",))]
    extra={"Rendimiento de operaciones demo":performance,"Políticas históricas de salida en Deriv-Demo":[dict(especialista=ARM,politica=POLICY,activo=False,desde_ms=int(flag[0]) if flag else None),*enabled]}
    with closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
        import time
        with closing(readonly(path)) as life:
            extra.update(reaction_sections(src,life,time.time_ns()//1000000))
        sealed=[]
        for arm,at,reason,raw in src.execute("""select arm,seal,reason,vote from signals
                where market='crypto' order by rowid desc limit 100"""):
            th=json.loads(raw).get("entry_thesis")
            if th:
                sealed.append(dict(especialista=arm,sello_ms=at,origen="observador",motivo=reason,
                    direccion=th["side"],fase=th.get("phase"),nivel=th["level"],ancla=th["anchor"],
                    razon_tecnica=th["reason"],continuacion=th["continuation"],expectativa_R=th.get("expected_net_r")))
        extra["Tesis selladas antes de la entrada"]=sealed
        if src.execute("select 1 from sqlite_master where name='entry_trials'").fetchone():
            if src.execute("select 1 from sqlite_master where name='rejection_links'").fetchone():
                extra.update(execution_precision(src))
            from evolution26.entry_precision import summary,capture_summary,capture_progress,financing_progress,now
            from evolution23.periodic import capture_reference
            extra["Referencia del 6 de diciembre · demo y reconstrucciones TIME60"]=capture_reference()
            cohort=[json.loads(b) for b, in src.execute("""select body from entry_trials where state='mature'
                and json_extract(plan,'$.capture') is not null order by bound,id""")]
            extra["Captura de beneficios A–F · pares prospectivos en R"]=capture_summary(cohort)
            extra["Aprendizaje A–F · bloques, versiones y autorización"]=capture_progress(src,now())
            extra["Financiación · políticas virtuales prospectivas en USD"]=financing_progress(src,0,now())
            extra["Captura A–F · últimas decisiones consultivas"]=[dict(id=i,estado=st,sello=t,ruta=p["route"],
                conjunta=p["joint"],objetivo_R=p["rr"],horizonte=p["label"],pronostico=p["forecast"],
                diagnostico=b.get("diagnosis"),exclusion=b.get("ineligible"),velas=native) for i,st,t,pr,bo,di in src.execute(
                """select id,state,seal,json_extract(plan,'$.capture'),json_extract(body,'$.capture'),
                json_extract(body,'$.native_diagnostics') from entry_trials where json_extract(plan,'$.capture') is not null
                order by bound desc,id limit 40""") for p,b,native in [(json.loads(pr),json.loads(bo or "{}"),json.loads(di or "{}"))]]
            with closing(readonly(ROOT/"evolution23/results/lifecycle.sqlite3")) as life:
                managed={}
                if life.execute("select 1 from sqlite_master where name='profit_tracks'").fetchone():
                    for ticket,state,body in life.execute("select ticket,state,body from profit_tracks"):
                        tr=json.loads(body); managed[tr["terms"]["signal"]]=dict(ticket=ticket,gestion=state,
                            salida_demo=tr.get("exit_type"),cierre_prematuro_estimado=(tr.get("early_exit_audit") or {}).get("sacrificed"),
                            incremental_gestion_R={k:v["increment"]/tr["terms"]["risk"] for k,v in tr["policies"].items() if "increment" in v})
            extra["Adaptive Entry Precision & Profitability"]=summary([json.loads(b) for b, in src.execute("select body from entry_trials where state='mature' order by bound")])
            extra["Episodios de entrada y resultado demo"]=[dict(id=i,estado=st,sello=seal,neto_demo_USD=actual.get(f"demo:crypto:{sym}:{t}"),gestion_demo=managed.get(f"demo:crypto:{sym}:{t}"),alternativas=json.loads(b)["legs"]) for i,sym,t,seal,b,st in src.execute("select id,symbol,bound,seal,body,state from entry_trials order by bound desc limit 40")]
            extra["Calibracion de entradas"]=[dict(scope=k,n=n,fit=json.loads(v)) for k,n,v in src.execute("select scope,n,fit from entry_reviews order by seal desc limit 40")]
            extra["Vigilancia adaptativa y referencia por minuto"]=[dict(r) for r in src.execute("""select ticket,count(*) as muestras,sum(json_extract(body,'$.baseline')) as referencia,
                max(json_extract(body,'$.net_float')) as pico_adaptativo,max(case when json_extract(body,'$.baseline') then json_extract(body,'$.net_float') end) as pico_referencia from position_sampling group by ticket""")]
        if src.execute("select 1 from sqlite_master where name='adaptive_choices' ").fetchone():
            from evolution26.market_intelligence import scorecard
            choices=[];resolved=[];phases=[]
            for sym,bound,seal,body,out in src.execute("select * from adaptive_choices order by bound desc"):
                plan=json.loads(body);phase_result=json.loads(out or "{}")
                if out:resolved.append(phase_result)
                trial=plan.get("phase_trial")
                if trial and len(phases)<100:
                    phases.append(dict(symbol=sym,bar_ms=bound,seal_ms=seal,phase=trial["phase"]["phase"],
                        A=trial["A"],B=trial["B"],C=trial["C"],D=trial["D"],outcome=phase_result.get("phase"),alternatives=trial["options"]))
                if len(choices)<100:
                    choices.append(dict(symbol=sym,bar_ms=bound,sealed_ms=seal,demo_USD=actual.get(f"demo:crypto:{sym}:{bound}"),
                        original=plan["original"],selected=plan["selection"],why=plan["reason"],context=plan["context"],
                        candidates=plan["candidates"],hypothetical=phase_result,leader=plan["leader"],rotation=plan["rotation"]))
            if src.execute("select 1 from sqlite_master where name='adaptive_reviews'").fetchone():
                extra["Revisiones por especialista y escenario"]=[dict(r) for r in src.execute("select * from adaptive_reviews order by seal desc limit 60")]
            if src.execute("select 1 from sqlite_master where name='phase_reviews'").fetchone():
                from evolution26.market_intelligence import phase_summary
                extra["Market Phase & Opportunity Mastery"]=phase_summary([r["phase"] for r in reversed(resolved) if "phase" in r])
                extra["Fase, estrategia y objetivos en sombra"]=phases
                extra["Evidencia para revision manual"]=[dict(r) for r in src.execute("select * from phase_reviews order by seal desc limit 40")]
                extra["Recorrido M5 por instrumento"]=[dict(symbol=sym,bar_ms=t,**v.get("phase_metrics",{})) for t,d in src.execute("select bound,data from market_frames order by bound desc limit 1") for sym,v in json.loads(d)["instruments"].items()]
            extra["Adaptive Opportunity Intelligence"]=[scorecard(resolved)]
            extra["Decisiones adaptativas y resultado demo"]=choices
            extra["Hipotesis independientes en sombra"]=[dict(r) for r in src.execute("select * from adaptive_paths order by bound desc limit 100")]
            extra["Contexto compartido de mercado"]=[dict(bar_ms=t,leader=f.get("leader"),rotation=f.get("rotation"),breadth=f["breadth"],instruments=f["instruments"]) for t,d in src.execute("select bound,data from market_frames order by bound desc limit 1") for f in [json.loads(d)]]
        if src.execute("select 1 from sqlite_master where name='quote_pairs' ").fetchone():
            extra["Spread directo y archivado"]=[dict(r) for r in src.execute("""select symbol,stage,status,count(*) as pares,
                avg(ask-bid) as spread_directo,avg(archive_ask-archive_bid) as spread_archivo,
                avg(source_ms-archive_ms) as retraso_archivo_ms from quote_pairs group by symbol,stage,status""")]
            extra["Trayectorias y objetivos prospectivos"]=path_statistics(src)
            extra["Selección simultánea en sombra"]=[dict(vela=r[0],candidatos=json.loads(r[1]),resultado=json.loads(r[2]) if r[2] else None)
                for r in src.execute("""select bound,plan,outcome from opportunity_groups
                    where json_type(plan,'$[0][0].precision_rank') is not null and json_array_length(plan,'$[0]')>1
                    order by bound desc limit 30""")]
            groups=extra["Selección simultánea en sombra"]
            from time import time_ns
            with closing(readonly(LIVE_DB)) as ledger:
                for group in groups:
                    cluster=group["candidatos"][0]
                    ranked=[v for v in cluster if v.get("precision_rank") is not None]
                    best=max(ranked,key=lambda v:(v["precision_rank"],v["symbol"]))["id"] if ranked else None
                    seal=src.execute("select seal from opportunity_groups where bound=?",(group["vela"],)).fetchone()[0]
                    paired=[];pending=time_ns()//1000000<=group["vela"]+180000
                    for u in cluster:
                        r=ledger.execute("select report,state from intents where signal=? and candidate=?",
                            (f"demo:crypto:{u['symbol']}:{group['vela']}",u["id"].rsplit("/",1)[0])).fetchone()
                        if not r or r[1]=="REJECTED":continue
                        b=json.loads(r[0] or "{}")
                        if b.get("state")!="CLOSED" or not b.get("exit_deals") or (b.get("entry_time_ms") or 0)<=seal:
                            pending=True;continue
                        paired.append((u["id"]==best,b["diagnostics"]["realized_net"]))
                    if paired and not pending:
                        group["demo_todas_confirmadas_usd"]=sum(v for _,v in paired)
                        group["selección_hipotética_mismos_volúmenes_usd"]=sum(v for take,v in paired if take)
                        group["ahorro_pérdidas_omitidas_usd"]=sum(max(0,-v) for take,v in paired if not take)
                        group["ganancias_sacrificadas_usd"]=sum(max(0,v) for take,v in paired if not take)
            extra["Decisiones de spread en sombra"]=[dict(r) for r in src.execute("""select a.arm,a.policy,a.state,count(*) as pares,
                sum(a.net_unit-b.net_unit) as incremental_usd_lote,
                sum(case when a.state!='TP' and a.state!='SL' then max(0,-b.net_unit) else 0 end) as perdidas_evitadas_por_omision,
                sum(case when a.state!='TP' and a.state!='SL' then max(0,b.net_unit) else 0 end) as ganancias_sacrificadas_por_omision
                from smart_paths a join smart_paths b on a.id=b.id and b.policy='ORIGINAL' where a.policy in ('SKIP_WIDE','WAIT_SPREAD')
                and a.net_unit is not null and b.net_unit is not null group by a.arm,a.policy,a.state""")]
        if src.execute("select 1 from sqlite_master where name='smart_paths'").fetchone():
            extra["Objetivos estructurales en sombra"]=[dict(r) for r in src.execute("select arm,policy,state,count(*) as oportunidades, sum(net_unit is not null) as valoradas from smart_paths where substr(policy,1,3)!='JT_' group by arm,policy,state")]
            if src.execute("select 1 from sqlite_master where name='joint_targets'").fetchone():
                extra["Entrada y objetivo · episodios virtuales"]=[dict(r) for r in src.execute("""
                    select arm as especialista,bound as vela_ms,seal as sello_ms,fill_ms,state as estado,
                           json_extract(plan,'$.e_multiple') as objetivo_e_R,json_extract(plan,'$.uncertainty') as evidencia,
                           json_extract(plan,'$.phase.phase') as fase from joint_targets order by seal desc limit 80""")]
            extra["Beneficio incremental de objetivos por lote virtual"]=[dict(r) for r in src.execute("""
                select a.arm,a.policy,count(*) as pares,
                round(sum(a.net_unit-b.net_unit),5) as diferencial_usd_por_lote
                from smart_paths a join smart_paths b on a.id=b.id and b.policy='ORIGINAL'
                where a.policy!='ORIGINAL' and substr(a.policy,1,3)!='JT_' and a.net_unit is not null and b.net_unit is not null
                group by a.arm,a.policy""")]
    with closing(readonly(ROOT/"evolution23/results/experience.sqlite3")) as mem,closing(readonly(path)) as db:
        if db.execute("select 1 from sqlite_master where name='profit_tracks'").fetchone():
            from evolution23.lifecycle import THESIS_LEGS
            panel=[];autopsies=[];episodes=[];theses=[]
            for t,state,body in db.execute("select ticket,state,body from profit_tracks order by start desc"):
                tr=json.loads(body);last=db.execute("select body from profit_votes where ticket=? order by seal desc limit 1",(t,)).fetchone()
                vote=json.loads(last[0]) if last else {}
                if tr.get("thesis"):
                    theses.append(dict(ticket=t,estado=state,tesis_de_entrada=tr["thesis"],
                        evaluacion=vote.get("thesis"),sello=vote.get("seal"),
                        alternativas_virtuales={label:tr["policies"][key] for label,key in THESIS_LEGS.items() if key in tr["policies"]},
                        cobertura=tr.get("exclusion"),
                        neto_demo=tr.get("actual_net"),elegible=state=="MATURE" and tr.get("eligible") and not tr.get("awaiting_broker")))
                if state=="MATURE":episodes.append((t,tr))
                panel.append(dict(ticket=t,estado=state,estrategia=tr["terms"]["arm"],direccion=tr["terms"]["side"],
                    fase_entrada=tr["terms"]["phase"],fase_actual=vote.get("context",{}).get("phase_metrics",{}).get("phase"),
                    beneficio_estimado=vote.get("mark_net"),maximo=vote.get("peak"),protegido_estimado=vote.get("protected_estimate"),
                    devuelto=vote.get("giveback"),SL=vote.get("sl"),TP=vote.get("tp"),sello=vote.get("seal"),
                    decisiones=vote.get("actions"),recomendacion_estructural=vote.get("structural_actions"),estructura=vote.get("closed"),incertidumbre=vote.get("uncertainty"),
                    microestructura=vote.get("intrabar"),modelo=vote.get("model"),observacion_parcial=tr["partial_history"]))
                autopsies.append(dict(ticket=t,estrategia=tr["terms"]["arm"],estado=state,resultado_demo=tr.get("actual_net"),
                    autopsia=tr.get("early_exit_audit"),tipo_salida=tr.get("exit_type"),diferencia_demo_A=tr.get("actual_minus_A"),politicas_virtuales=tr["policies"]))
            extra["Cartera de gestion con entradas compartidas"]=profit_portfolio(episodes)
            extra["Adaptive Profit Management Intelligence"]=panel[:100]
            extra["Invalidacion de la tesis por estrategia"]=theses[:100] or [dict(estado="Esperando una entrada con tesis prospectiva",
                autoridad="consultiva",primera_revision=60,siguientes=30)]
            paired=[tr for _,tr in episodes if tr.get("thesis") and tr.get("eligible") and not tr.get("awaiting_broker")]
            comparison=[]
            for label,key in THESIS_LEGS.items():
                outcomes=[tr["policies"][key] for tr in paired]
                comparison.append(dict(politica=label,gestion=key,pares_elegibles=len(outcomes),
                    neto_virtual_USD=sum(p["net"] for p in outcomes) if outcomes else None,
                    incremental_vs_A_USD=sum(p["increment"] for p in outcomes) if outcomes else None,
                    perdidas_reducidas=sum(bool(p.get("loss_reduced")) for p in outcomes),
                    perdida_evitada_USD=sum(p.get("loss_saved_usd",0.) for p in outcomes),
                    ganancias_sacrificadas=sum(bool(p.get("gain_sacrificed")) for p in outcomes),
                    ganancia_sacrificada_USD=sum(p.get("gain_forgone_usd",0.) for p in outcomes),
                    recuperaciones=sum(bool(p.get("direction_recovered")) for p in outcomes),
                    TP_posterior=sum(bool(p.get("later_tp")) for p in outcomes)))
            extra["Gestion virtual A-F por tesis de entrada"]=comparison
            extra["Autopsias de gestion y alternativas"]=autopsies
            extra["Microestructura observada en MT5"]=[dict(symbol=r[0],at=r[1],**json.loads(r[2])) for r in db.execute("select * from profit_feed")]
            extra["Calibracion de gestion"]=[dict(elegibles=db.execute("select count(*) from profit_tracks where state='MATURE' and json_extract(body,'$.eligible')=1 and coalesce(json_extract(body,'$.awaiting_broker'),0)=0").fetchone()[0],primera_revision=60,siguientes=30),
                *[dict(scope=r[0],n=r[1],**{"fit":json.loads(r[2])}) for r in db.execute("select scope,n,fit from profit_reviews order by seal desc limit 24")]]

        from evolution23.crypto_learning import progress as learning_progress
        progress=learning_progress(mem)
        shared=[dict(especialista=r[0],muestras=r[1],comparacion=json.loads(r[2])) for r in db.execute("select arm,n,payload from shared_reviews order by n desc")]
        for r in db.execute("select * from cases order by ticket desc limit 25"):
            d=json.loads(r["details"]);p=d["prior_vote"]
            reason=mem.execute("select reason,diagnosis,outcome from experiences where source='evolution' and id=?",(r["signal"],)).fetchone()
            fees={k:round(sum(v[k] for v in d["receipts"]),4) for k in ("commission","fee","swap")}
            result.append(dict(ticket=r["ticket"],especialista=r["arm"],decision=d["original"],antes_r=p.get("expected_r"),
                estado=r["state"],neto_demo=r["actual"],uso=reason[0] if reason else "pendiente",
                calidad="causa indeterminada",spread_entrada_estimado=d["entry_spread_est"],deslizamiento_entrada=d["entry_slip_usd"],**fees))
            if reason:
                from evolution23.mastery import RULES
                from evolution26.feed import now
                b=json.loads(reason[2] or "{}").get("broker_report",{})
                quotes=p.get("execution_quotes",{});packet=b.get("packet",{});diag_fill=b.get("diagnostics",{})
                executed=diag_fill.get("executed_price")
                result[-1].update(detección=quotes.get("detection"),sello=quotes.get("seal"),preenvío=packet.get("send_quote"),
                    solicitado=packet.get("requested_price"),ejecutado=executed,deslizamiento_precio=diag_fill.get("adverse_slippage_price"),
                    distancia_sl_efectiva=abs(executed-d["stop"]) if executed is not None else None,latencia_ms=diag_fill.get("latency_ms"))
                ctx=d["entry_context"];sign=d["technical"]["side"]
                checks={"estructura intacta":ctx.get("intact"),"momentum inmediato favorable":ctx.get("momentum_atr",0)>0,
                    "sin agotamiento observado":not ctx.get("exhaustion"),"alineación con H4":sign*d["technical"]["context"]>0}
                latest=db.execute("select payload from decisions where ticket=? order by bar desc limit 1",(r["ticket"],)).fetchone()
                last=json.loads(latest[0]) if latest else {}
                diag=json.loads(reason[1] or "{}")
                lesson=("Evaluar por separado la intervención manual." if b.get("close_basis")=="manual" else
                    "La interrupción afecta la atribución al vencimiento." if reason[0] in ("host_offline_at_horizon","late_close_with_host_gap") else
                    "Separar el impacto medido del fill y el movimiento posterior." if d["entry_slip_usd"]>0 else
                    "Evidencia individual insuficiente para cambiar la estrategia.")
                result[-1].update(favorables=[k for k,v in checks.items() if v],desfavorables=[k for k,v in checks.items() if v is False],
                    última_hipótesis_registrada=last.get("intact"),última_recomendación=last.get("advice"),lección=lesson)
                result[-1].update(regla=RULES.get(d["technical"].get("strategy"),d["technical"].get("strategy")),
                    política=b.get("packet",{}).get("exit_policy","TIME60"),sl=d["stop"],tp=d["target"],
                    base_stop="extremo de cuatro velas y suelo de 1,25 ATR",base_tp="1,6 distancias de stop",
                    contexto=d["entry_context"],predicción=p,diagnóstico=diag,
                    minutos=((b.get("exit_time_ms") or now())-d["entry_ms"])/60000,
                    flotante=b.get("unrealized_net"),mfe=b.get("sampled_mfe_usd"),mae=b.get("sampled_mae_usd"),
                    cierre_mt5=b.get("exit_reasons"),gestión_cierre=b.get("close_basis"))
        for r in db.execute("select * from alternatives order by ticket desc,policy"):
            m=json.loads(r["details"])
            alts.append(dict(ticket=r["ticket"],politica=r["policy"],origen=m["origin"],neto_hipotetico=r["net"],
                incremental_vs_demo=m["delta_vs_demo"],incremental_vs_60m=m.get("delta_vs_time60"),cobertura=m.get("unpriced_reason","ticks"),neto_con_tarifa_estimada=m.get("net_with_fee_stress",r["net"]),salida=m["reason"]))
        for r in db.execute("""select d.*,a.hold_minus_close_usd,a.assessment,z.delta_usd as until_exit from decisions d join cases c using(ticket)
            left join advice_checks a on a.ticket=d.ticket and a.bar=d.bar
            left join advice_policy_close z on z.ticket=d.ticket and z.bar=d.bar
            where json_extract(c.details,'$.end_ms') is null or d.bar<=json_extract(c.details,'$.end_ms')
            order by d.bar desc,d.ticket limit 48"""):
            v=json.loads(r["payload"]);decisions.append(dict(ticket=r["ticket"],bar_ms=r["bar"],sello_ms=r["sealed"],
                origen=r["origin"],consejo=v["advice"],flotante=v["pnl_usd"],mfe=v["mfe_usd"],mae=v["mae_usd"],
                momentum_atr=v["momentum_atr"],correlacion_btc=v["btc_corr"],expectativa_continuar=v.get("hold_increment_expected_usd"),
                mantener_vs_cerrar_5m=r["hold_minus_close_usd"],consejo_vs_cerrar_hasta_salida=r["until_exit"],
                consejo_vs_cerrar_5m=json.loads(r["assessment"] or "{}").get("action_minus_close_usd"),
                consejo_vs_mantener_5m=json.loads(r["assessment"] or "{}").get("action_minus_hold_usd")))
        if db.execute("select 1 from sqlite_master where name='bracket_paths'").fetchone():
            extra["SL/TP hipotético e intervención manual"]=[dict(ticket=r[0],estado=r[1],brecha_ms=r[2],**json.loads(r[3])) for r in db.execute("select ticket,state,gap,payload from bracket_paths order by ticket desc limit 40")]
            extra["Revisiones desde la hora del piloto"]=[dict(ticket=r[0],vela=r[1],sello=r[2],**json.loads(r[3])) for r in db.execute("select ticket,bar,seal,payload from bracket_reviews order by seal desc limit 40")]
        if db.execute("select 1 from sqlite_master where name='mastery_shadow'").fetchone():
            extra["Confirmaciones prospectivas por señal"]=[dict(id=r[0],especialista=r[1],sello=r[2],resultado_r=r[3],alternativas=json.loads(r[4])) for r in db.execute("select id,arm,seal,result_r,payload from mastery_shadow order by seal desc limit 30")]
    return {**extra,"Adaptive Trade Lifecycle Intelligence":result,"Recomendaciones de salida y evolución":decisions,
            "Resultados contrafactuales por ticket":alts,"Progreso de calibración demo":progress,"Modelos compartidos y especializados":shared}
