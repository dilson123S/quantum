"""Local read models. Only private chart samples are written by the web process."""
from contextlib import closing
from datetime import datetime,timezone
import json,sqlite3,time
from pathlib import Path
from .access import ROOT,STORE

LIVE="evolution/runtime/demo-live.sqlite3"
MEM="evolution23/results/experience.sqlite3"
def read(name):
    return json.loads((ROOT/name).read_text(encoding="utf-8-sig"))
def query(path,sql,args=()):
    with closing(sqlite3.connect((ROOT/path).resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as c:
        c.row_factory=sqlite3.Row
        return [dict(r) for r in c.execute(sql,args)]
def iso():return datetime.now(timezone.utc).isoformat()
def dated(ms):return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat() if ms else None

def incident_history():
    events=query("evolution23/results/operations.sqlite3","select at_ms,key,state,detail from events order by at_ms,rowid")
    started={};history=[]
    for e in events:
        key=e["key"]
        if e["state"].upper() in ("OPEN","ABIERTA","ABIERTO"):
            started[key]=e
        elif e["state"].upper() in ("RESOLVED","CLOSED","RESUELTA","RESUELTO"):
            first=started.pop(key,{})
            at=first.get("at_ms")
            history.append(dict(módulo=key,apertura=dated(at),resolución=dated(e["at_ms"]),
                duración_s=(e["at_ms"]-at)/1000 if at else None,detalle=first.get("detail") or e["detail"]))
    return ([dict(módulo=k,apertura=dated(e["at_ms"]),resolución=None,detalle=e["detail"]) for k,e in started.items()]
            +list(reversed(history))[:100])

def upcoming_sessions():
    from datetime import timedelta,time as wall_time
    from zoneinfo import ZoneInfo
    now=datetime.now(timezone.utc);rows=[]
    for city,zone,hour in (("Tokio","Asia/Tokyo",9),("Londres","Europe/London",8),("Nueva York","America/New_York",9)):
        local=now.astimezone(ZoneInfo(zone))
        start=datetime.combine(local.date(),wall_time(hour),local.tzinfo)
        while start<=local or start.weekday()>=5:start+=timedelta(days=1)
        rows.append({"sesión":city,"inicio_habitual_utc":start.astimezone(timezone.utc).isoformat(),"cobertura":"Horario de análisis; festivos del broker sin verificar"})
    return sorted(rows,key=lambda r:r["inicio_habitual_utc"])

def chart(h):
    a=h.get("account") or {}
    STORE.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(STORE.parent/"chart.sqlite3",timeout=3)) as c,c:
        c.execute("create table if not exists chart(t integer primary key,time text,balance real,equity real)")
        if h.get("connection")=="Deriv-Demo" and a.get("balance") is not None and a.get("equity") is not None:
            minute=int(datetime.fromisoformat(h["at_utc"]).timestamp()//60)
            c.execute("insert into chart values(?,?,?,?) on conflict(t) do update set time=excluded.time,balance=excluded.balance,equity=excluded.equity where excluded.time>chart.time",(minute,h["at_utc"],a["balance"],a["equity"]))
        c.row_factory=sqlite3.Row
        return [dict(r) for r in c.execute("select time,balance,equity from (select * from chart order by t desc limit 1440) order by t")]

def positions():
    out=[]
    for r in query(LIVE,"select signal,symbol,candidate,state,packet,report from intents order by attempted_ms desc"):
        p=json.loads(r.pop("packet") or "{}");b=json.loads(r.pop("report") or "{}");d=b.get("diagnostics") or {}
        net=d.get("realized_net");commission=d.get("commission");swap=d.get("swap");risk=p.get("risk")
        entry_ms=b.get("entry_time_ms");exit_ms=b.get("exit_time_ms")
        elapsed_to=exit_ms if exit_ms is not None else time.time()*1000 if r["state"]=="OPEN" else None
        out.append(dict(**r,side=p.get("side"),volume=b.get("volume"),requested_price=p.get("requested_price"),
            fill_price=d.get("executed_price"),entry_time=dated(b.get("entry_time_ms")),exit_time=dated(b.get("exit_time_ms")),
            stop_loss=p.get("stop_loss"),take_profit=p.get("take_profit"),risk=p.get("risk"),float_usd=b.get("unrealized_net"),
            lote_calculado=p.get("volume"),lote_mínimo=p.get("contract",{}).get("volume_min"),
            objetivo_neto_estimado=p.get("target_net_usd"),presupuesto_usd=p.get("allocation",{}).get("allocated_usd"),
            riesgo_estimado_al_fill=d.get("risk_at_fill_estimate_usd"),tasa_sugerida=p.get("allocation",{}).get("consultative_rate"),
            pérdida_realizada_usd=max(0,-net) if net is not None else None,
            net_usd=d.get("realized_net"),mfe=b.get("sampled_mfe_usd"),mae=b.get("sampled_mae_usd"),
            swap=d.get("swap"),commission=d.get("commission"),slippage=d.get("slippage_cost_usd"),spread=d.get("spread_cost_usd"),
            exit_price=b.get("exit_price"),gross_usd=net-commission-swap if None not in (net,commission,swap) else None,
            net_r=net/risk if risk and net is not None else None,quoted_spread_price=d.get("spread"),
            duration_s=(elapsed_to-entry_ms)/1000 if entry_ms and elapsed_to is not None else None,
            pending=len(b.get("pending_order_tickets") or []),tickets=b.get("positions") or [],source="evolution",id=r["signal"]))
    return out

def capital_sections(h):
    profile=h.get("capital_profile")
    if not profile:return {}
    path="evolution/runtime/capital-books.sqlite3"
    sections={}
    if (ROOT/path).is_file():
        checkpoint=query(path,"select * from checkpoint where id=1")
        if checkpoint:
            cursor=checkpoint[0]["cursor"]
            books,_=json.loads(checkpoint[0]["data"])
            days=max(0,cursor-profile["since_ms"])/86400000
            sections["Carteras prospectivas hipotéticas"]= [
                dict(cartera=k,equity=b["equity"],neto_realizado=b["balance"]-b["initial"],
                     rentabilidad_pct=100*(b["equity"]/b["initial"]-1),abiertas=len(b["open"]),cierres=b["closed"],
                     expectativa_r=b["net_r"]/b["closed"] if b["closed"] else None,
                     cierres_por_día=b["closed"]/days if days else None,riesgo_abierto=b["used"],
                     drawdown_realizado_usd=b["realized_dd"],drawdown_equity_usd=b["drawdown"],corte_utc=dated(cursor))
                for k,b in books.items()]
            sections["Admisión virtual por motivo"]=query(path,"select book cartera,state estado,reason motivo,count(*) cantidad from trades group by book,state,reason")
            sections["Oportunidades recuperadas frente a A"]=query(path,"""select b.book cartera,count(*) recuperadas from trades b
                join trades a using(signal) where a.book='A' and a.reason='minimum_lot_exceeds_budget' and b.state in ('OPEN','CLOSED') group by b.book""")
            sections["Objetivos virtuales después de costos"]=query(path,"select arm estrategia,target objetivo_r,count(*) resultados,sum(reason='TP') alcanzados,avg(net_r) media_r from profit_targets group by arm,target")
            sections["Salidas alternativas virtuales"]=query(path,"select arm estrategia,policy política,count(*) resultados,avg(net_r) media_r from profit_exits group by arm,policy")
    history="evolution25/results/capital_recovery_16.json"
    if (ROOT/history).is_file():
        sections["Simulación aislada de los 16 rechazos"]=[dict(cartera=k,**v) for k,v in read(history)["books"].items()]
    return sections

def dispatch(name,params):
    if name in {"market","strategies","activity","performance","radar"}:
        from .analytics import dispatch as analytics
        return analytics(name,params)
    h=read("evolution/results/observer.json")
    stamp=h["at_utc"]
    age=time.time()-datetime.fromisoformat(stamp).timestamp()
    online=h.get("connection")=="Deriv-Demo" and 0<=age<=90
    if name in ("overview","terminal","risk"):
        ledger=positions();active=[r for r in ledger if r["state"] not in ("CLOSED","REJECTED")]
        # Same reservation as the integrated coordinator, including positive open P&L.
        for r in active:
            r["reserved_usd"]=(r["risk"] or 0)+max(0,r.get("float_usd") or 0)
        risk=sum(r["reserved_usd"] for r in active)
        caps=h.get("risk_limits") or {};a=h.get("account") or {};eq=a.get("equity")
        quotes=[dict(symbol=s,regime=v,**(h.get("preflight_symbols",{}).get(s) or {})) for s,v in h.get("regimes",{}).items()]
        gains=[r["net_usd"] for r in ledger if r["state"]=="CLOSED" and r["net_usd"] is not None]
        base=dict(source="Heartbeat del ejecutor y diario conciliado MT5",asof=stamp,online=online,
                  positions=h.get("evolution_positions"),exposure=risk,realized=sum(gains) if gains else None,
                  quotes=quotes,account=a,server=h.get("connection"),pid=h.get("pid"),pending_orders=sum(r["pending"] for r in active))
        from .broker import snapshot
        broker=snapshot() if online else {}
        base.update(management_only=h.get("management_only"),entries_enabled=h.get("entries_enabled"),
                    active_strategies=h.get("active_strategies"))
        base["heartbeat_reciente"]=online
        base["online"]=online and broker.get("account")=="Demo autorizada"
        base["account"]={**a,**{k:v for k,v in broker.items() if not k.startswith("owned_") and k!="direct_quotes"}}
        if name=="overview":
            learning=read("evolution23/results/learning.json")
            labs=read("evolution23/results/operations.json")
            day=datetime.now(timezone.utc).date().isoformat()
            eqrows=query(LIVE,"select opening,(select max(peak) from equity) peak from equity where day=?",(day,))
            opening=eqrows[0]["opening"] if eqrows else None;peak=eqrows[0]["peak"] if eqrows else None
            caps_usd=eq*caps["aggregate"] if eq is not None and "aggregate" in caps else None
            curve=chart(h)
            from .analytics import account_series
            from datetime import timedelta
            now=datetime.now(timezone.utc)
            today=now.replace(hour=0,minute=0,second=0,microsecond=0)
            periods=[]
            samples=account_series({"from":min(today.replace(day=1),today-timedelta(days=today.weekday())).isoformat()})
            for period,start in (("día",today),("semana",today-timedelta(days=today.weekday())),("mes",today.replace(day=1))):
                obs=[r for r in samples if datetime.fromisoformat(r["time"])>=start]
                first,last=(obs[0],obs[-1]) if obs else ({},{})
                periods.append(dict(período=period,desde=first.get("time"),hasta=last.get("time"),muestras=len(obs),
                    variación_equity_observada_pct=100*(last["equity"]/first["equity"]-1) if len(obs)>1 and first["equity"] else None))
            return dict(**base,title="Centro de comando",version="2.3",equity_curve=curve,rows=quotes,
                sections={"Núcleo demo":[dict(modo="Solo gestión",estrategias_activas=0,entradas="Bloqueadas")]
                          if online and h.get("management_only") else [dict(modo="Pendiente de verificar")],
                "Variación de equity entre muestras observadas":periods,
                "Permisos de las IA":[dict(estado="Retiradas del sistema activo")],
                "Supervisión al último ciclo":[{"componente":k,"edad_al_corte_s":v.get("age_s"),"corte":dated(labs.get("end_ms"))}
                    for k,v in labs.get("status",{}).get("salud",{}).get("details",{}).items() if k.endswith(".heartbeat")],
                "Riesgo y capital":[dict(drawdown_cuenta_pct=100*(1-eq/peak) if peak and eq is not None else None,
                    variación_equity_día_utc_pct=100*(eq/opening-1) if opening and eq is not None else None,
                    holgura_agregada_usd=caps_usd-risk if caps_usd is not None else None)],
                "Memoria histórica":[{"elegibles":learning.get("eligible"),"faltan":learning.get("next_labels"),"revisión":learning.get("review")}],
                "Próximas sesiones habituales":upcoming_sessions(),
                "Alertas activas":[{"incidente":k,"detalle":v} for k,v in {**labs.get("incidents",{}),**labs.get("status",{}).get("salud",{}).get("incidents",{})}.items()]})
        if name=="terminal":
            for r in active:
                px=next((broker["owned_positions"][t] for t in r["tickets"] if t in broker.get("owned_positions",{})),None)
                if px:
                    r.update(current=px["current"],distance_sl=abs(px["current"]-px["sl"]) if px["sl"] else None,
                             distance_tp=abs(px["current"]-px["tp"]) if px["tp"] else None)
            return dict(**base,title="Terminal en vivo",rows=active,sections={"Órdenes pendientes MT5":broker.get("owned_orders",[]),"Cierres demo":[r for r in ledger if r["state"]=="CLOSED"]})
        controls=query(LIVE,"select key from controls where key in ('stop','flatten','drawdown') or key like 'loss:%'")
        eq_rows=query(LIVE,"select opening,(select max(peak) from equity) peak from equity where day=?",(datetime.now(timezone.utc).date().isoformat(),))
        daily,dd=None,None
        if eq_rows and eq is not None:
            daily=max(0,eq_rows[0]["opening"]-eq);dd=max(0,eq_rows[0]["peak"]-eq)
        streak=0
        for r in sorted((x for x in ledger if x["state"]=="CLOSED"),key=lambda x:x["exit_time"] or "",reverse=True):
            if r["net_usd"] is None or r["net_usd"]>=0:break
            streak+=1
        from evolution import capital
        from strategy_lab.portfolio import GROUPS
        families={}
        for r in active:
            fam=capital.family(r["symbol"]) if h.get("capital_profile") else GROUPS.get(r["symbol"],"Sin clasificar")
            families[fam]=families.get(fam,0)+r["reserved_usd"]
        return dict(**base,title="Risk Guardian",rows=[dict(límite=k,porcentaje=v*100,usd=eq*v if eq else None) for k,v in caps.items()],
                    sections={**capital_sections(h),"Riesgo reservado":active,"Bloqueos registrados":controls,
                    "Estado de la cuenta":[dict(pérdida_desde_apertura_utc_usd=daily,drawdown_desde_pico_usd=dd,
                        pérdidas_consecutivas=streak,multiplicador_por_racha=capital.reduction(streak) if h.get("capital_profile") else .75 if streak>=2 else 1)],
                    "Reserva por familia correlacionada":[dict(familia=k,usd=v) for k,v in families.items()],
                    "Presupuesto agregado":[dict(reservado_usd=risk,holgura_antes_de_otros_límites_usd=eq*caps["aggregate"]-risk if eq and "aggregate" in caps else None)]})
    if name=="health":
        o=read("evolution23/results/operations.json");s=o["status"]["salud"];end=o["end_ms"]
        import psutil
        from . import runtime_metrics
        return dict(title="Infraestructura",source="Supervisor autónomo de Windows",asof=dated(end),
            online=online and 0<=time.time()-end/1000<180,
            rows=[dict(componente=k,**(v if isinstance(v,dict) else {"valor":v})) for k,v in s["details"].items()],
            sections={"Sistema":[dict(ram_usada_pct=psutil.virtual_memory().percent,**runtime_metrics.current())],
            "Incidencias":[dict(evento=k,detalle=v) for k,v in {**o["incidents"],**s.get("incidents",{})}.items()],
            "Comprobaciones sin cobertura":[dict(componente=k,detalle=v) for k,v in s.get("unknown",{}).items()],
            "Duración de incidentes":incident_history(),
            "Historial de incidentes":query("evolution23/results/operations.sqlite3","select * from events order by at_ms desc limit 100")})
    if name=="experience":
        rows=query(MEM,"select * from experiences where source=? and id=?",(params.get("source"),params.get("id")))
        if not rows:raise KeyError("experience")
        r=rows[0];sections={}
        for k in ("features","prediction","cost","outcome","diagnosis"):
            sections[k]=[json.loads(r.pop(k) or "{}")]
        r["criterio_de_elegibilidad"]=r.pop("reason")
        r["motivo_de_decisión"]=(sections["cost"][0].get("ticket") or {}).get("reason") or sections["features"][0].get("reason") or sections["cost"][0].get("error")
        if r["source"]=="evolution20":
            advice=query(MEM,"select bar_ms,sealed_ms,quote_ms,advice from exit_advice where id=? order by sealed_ms",(r["id"],))
            for item in advice:item["advice"]=json.loads(item["advice"])
            sections["Políticas de salida selladas · consultivas"]=advice
        if r["origin"]=="mt5_demo_fill":
            import hashlib
            path=ROOT/"evolution23/results/fill_audits"/("close_"+hashlib.sha256(r["id"].encode()).hexdigest()+".json")
            if path.exists():
                audit=read(path)
                if audit.get("signal")==r["id"]:sections["Auditoría de cierre MT5"]=[audit]
        return dict(title="Expediente de decisión",source=r["source"],asof=dated(r["end_ms"] or r["sealed_ms"]),rows=[r],sections=sections)
    if name=="experiences":
        terms=[];args=[]
        for k in ("origin","symbol","strategy","state"):
            if params.get(k):terms.append(k+"=?");args.append(params[k])
        decision_reason="coalesce(json_extract(cost,'$.ticket.reason'),json_extract(features,'$.reason'),json_extract(cost,'$.error'))"
        if params.get("q"):
            terms.append(f"(id like ? or symbol like ? or {decision_reason} like ? or strategy like ?)");args+=["%"+params["q"]+"%"]*4
        from .analytics import date_range
        lo,hi=date_range(params)
        if lo is not None:terms.append("sealed_ms>=?");args.append(lo)
        if hi is not None:terms.append("sealed_ms<?");args.append(hi)
        where=" where "+" and ".join(terms) if terms else ""
        page=max(1,min(100000,int(params.get("page",1))));limit=min(100,max(1,int(params.get("limit",25))))
        total=query(MEM,"select count(*) n from experiences"+where,args)[0]["n"]
        rows=query(MEM,f"select source,id,origin,symbol,strategy,state,decision,{decision_reason} as reason,reason as criterio_de_elegibilidad,eligible,sealed_ms,end_ms from experiences"+where+" order by sealed_ms desc,id limit ? offset ?",[*args,limit,(page-1)*limit])
        return dict(title="Explorador de decisiones",source="Experience Engine",asof=dated(int((ROOT/MEM).stat().st_mtime*1000)),total=total,page=page,limit=limit,rows=rows)
    raise KeyError(name)
