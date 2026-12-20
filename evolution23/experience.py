"""Common provenance index. Source journals retain ownership of all observations."""
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import math
import sqlite3
from pathlib import Path
from evolution22.status import ROOT,readonly
from evolution.fundamentals import SOURCES
from . import crypto_learning
from .authority import setup

OUT=Path(__file__).resolve().parent/"results"
DB=OUT/"experience.sqlite3"

def unpack(value):
    return json.loads(value) if value else {}


def dump(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def diagnose(f,cost,out,stamp,reason,broker,pred=None):
    facts=[]; hypotheses=[];confirmed=[]
    net=out.get("net")
    if net is not None:
        facts.append("ganancia" if net>0 else "pérdida" if net<0 else "neutro")
    valid=f.get("accepted",f.get("gate"))
    if valid is True and cost.get("allow_cost") is True and out.get("risk",0)>0 and net is not None:
        facts.append("reglas_técnicas_y_costo_cumplidas")

    if valid is False and broker and net:
        facts.append("incumplimiento_de_regla_documentado")
    if f.get("failed_break") or (out.get("mfe_r",0) is not None and (out.get("mfe_r") or 0)>=.25 and (net or 0)<0 and any(k in str(f.get("strategy")) for k in ("breakout","expansion","momentum"))):
        hypotheses.append("posible_falsa_ruptura")
    if f.get("regime_transition") or (out.get("exit_regime") and f.get("regime") and out["exit_regime"]!=f["regime"]):
        facts.append("cambio_de_régimen_observado")
    if f.get("exhaustion_proxy") or f.get("exhaustion_candidate"):hypotheses.append("agotamiento")
    if (out.get("mfe_r") or 0)>=1 and net is not None and net<=0:hypotheses.append("gestión_ineficiente")
    if cost.get("allow_cost") is False:facts.append("costos_superiores_al_presupuesto")
    if net is not None and (out.get("gross") or 0)>0>=net:confirmed.append("costos_convirtieron_ganancia_bruta_en_resultado_no_positivo")
    if broker and broker.get("entry_time_ms") and stamp and broker["entry_time_ms"]-stamp>=180000:facts.append("entrada_tardía")
    if reason in ("PROTECTION_MISMATCH","UNKNOWN","INVALID_GEOMETRY","UNPRICED"):facts.append("problema_de_ejecución_o_valoración")
    for event in f.get("events") or []:
        if isinstance(event,dict) and event.get("source") in SOURCES.values() and 0<(event.get("at") or 0)<=stamp and abs((event.get("event_ms") or 0)-stamp)<=3600000:
            facts.append("evento_macroeconómico_verificable");break
    observed={}
    taxonomy={}
    if broker and broker.get("entry_deals"):
        reasons=set(broker.get("exit_reasons",[]))
        if reasons=={4}:facts.append("stop_loss_confirmado_MT5")
        if reasons=={5}:facts.append("take_profit_confirmado_MT5")
        if pred and stamp and stamp < (broker.get("entry_time_ms") or 0):
            observed["sello_ms"]=stamp
            checks=(pred.get("shadow_confirmations") or {}).get("confirmations",{})
            observed["confirmaciones_ausentes"]=[k for k,v in checks.items() if v is False]
            if observed["confirmaciones_ausentes"]:
                facts.append("faltaron_confirmaciones_previas: "+", ".join(observed["confirmaciones_ausentes"]))
            if (pred.get("adaptive") or {}).get("conflict") is True:
                facts.append("conflicto_contextual_sellado")
            if pred.get("expected_r") is not None and pred["expected_r"]<0:
                facts.append("expectativa_previa_negativa")
        taxonomy={k:"evidencia_insuficiente" for k in ("dirección","timing","precio","stop","objetivo","contexto","spread","régimen","gestión","ejecución")}
        if reasons & {0,1,2}:
            facts.append("intervención_manual_MT5")
            taxonomy["gestión"]="intervención_manual"
        elif (out.get("crypto_calibration") or {}).get("host_gap"):
            taxonomy["gestión"]="potencialmente_afectada_por_interrupción_documentada"
        packet=broker.get("packet",{})
        distance=abs(packet["requested_price"]-packet["stop_loss"]) if "requested_price" in packet and "stop_loss" in packet else 0
        if distance and packet.get("spread") is not None:
            taxonomy["spread"]={"proporción_preorden":packet["spread"]/distance,"impacto_causal":"indeterminado"}
        slip=(broker.get("diagnostics") or {}).get("adverse_slippage_price")
        if slip is not None and slip>0:taxonomy["ejecución"]="deslizamiento_adverso_medido"
        taxonomy["decisión_razonable_con_resultado_adverso"]="compatible_sin_probar" if net is not None and net<0 else "no_aplica"
    return dict(hechos=facts,hipótesis=hypotheses,causas_comprobadas=confirmed,taxonomía=taxonomy,
                evidencia_previa=observed,estado_causal="demostrado" if confirmed else "sin_atribución_demostrada")


def initialize(db):
    db.execute("pragma journal_mode=WAL")
    db.execute("""create table if not exists experiences(source text,id text,origin text,symbol text,
        strategy text,signal_ms integer,sealed_ms integer,entry_ms integer,end_ms integer,state text,
        accepted integer,eligible integer,reason text,version text,decision text,features text,
        prediction text,cost text,outcome text,diagnosis text,seal_hash text,primary key(source,id))""")
    db.execute("create table if not exists exit_advice(id text,bar_ms integer,sealed_ms integer,quote_ms integer,advice text,primary key(id,bar_ms))")
    crypto_learning.setup(db)
    setup(db)
    db.commit()


def record(db,*,source,key,origin,symbol,strategy,signal,seal,entry,end,state,accepted,eligible,reason,
           version,decision,features,pred,cost,out,broker=None):
    frozen=[source,key,signal,seal,features,pred,cost]
    digest=hashlib.sha256(dump(frozen).encode()).hexdigest()
    values=(source,key,origin,symbol,strategy,signal,seal,entry,end,state,accepted,eligible,reason,
            version,decision,dump(features),dump(pred),dump(cost),dump(out),
              dump(diagnose(features,cost,out,seal,state,broker,pred)),digest)
    row=db.execute("select seal_hash,features,prediction,cost from experiences where source=? and id=?",(source,key)).fetchone()
    if row and row[0]!=digest:
        # The demo reconciler enriches its ticket with confirmed deals after the seal.
        compatible=source=="evolution" and origin in ("demo_decision","mt5_demo_fill") and row[1]==dump(features) and row[2]==dump(pred)
        if not compatible:raise ValueError(f"source seal changed: {source} {key}")
        digest=row[0]
        values=values[:-1]+(digest,)
    db.execute("""insert into experiences values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        on conflict(source,id) do update set origin=excluded.origin,entry_ms=excluded.entry_ms,end_ms=excluded.end_ms,
        state=excluded.state,eligible=excluded.eligible,reason=excluded.reason,accepted=excluded.accepted,
        decision=excluded.decision,outcome=excluded.outcome,diagnosis=excluded.diagnosis
        where experiences.outcome!=excluded.outcome or experiences.state!=excluded.state or
        experiences.eligible!=excluded.eligible or experiences.reason!=excluded.reason or experiences.decision!=excluded.decision
        or experiences.diagnosis!=excluded.diagnosis""",values)


def rejection_memory(db,src,now):
    """Use the earliest registered signal of the episode, even when its label is missing."""
    if not src.execute("select 1 from sqlite_master where name='rejection_links'").fetchone():return
    rows=src.execute("""with canonical as (
        select l.*,row_number() over(partition by episode order by l.rowid) as ordinal
        from rejection_links l join signals s on s.id=l.signal_id
        where l.episode is not null and l.seal<=? and s.seal<=l.seal)
        select c.episode,c.reason,c.seal,s.id,s.symbol,s.arm,s.ms,s.seal,s.features,s.vote,
               p.policy,p.state,p.entry_ms,p.end_ms,p.net_unit,p.risk_unit,p.mfe,p.mae
        from canonical c join signals s on s.id=c.signal_id join smart_paths p on p.id=s.id
        where ordinal=1 and p.policy in ('TIME60','ORIGINAL','REJECTED_TIME60','REJECTED_BRACKET')
        and s.seal<p.entry_ms and p.entry_ms<=?""",(now,now))
    for episode,why,rejected,sid,symbol,arm,bound,seal,raw,vote,policy,state,entry,end,net,risk,mfe,mae in rows:
        if end is not None and end>now:continue
        target="TIME60" if policy.endswith("TIME60") else "SLTP"
        key=episode+"/"+target
        f=unpack(raw);p=unpack(vote)
        f.update(reference_id=sid,reference_policy=policy,rejected_ms=rejected,rejection=why)
        eligible=bool(end and rejected<end<=now and state in ("SL","TP","TIME60") and
                      net is not None and risk and risk>0 and p.get("expected_r") is not None and p.get("version"))
        record(db,source="rejection_reference",key=key,origin="prospective_hypothetical",symbol=symbol,
            strategy=arm,signal=bound,seal=seal,entry=entry,end=end,state="MATURE" if eligible else state,
            accepted=False,eligible=eligible,reason="priced_rejection_reference" if eligible else "pending_or_unpriced",
            version=p.get("version"),decision="virtual_reference",features=f,pred=p,cost=dict(basis="modeled_USD_per_lot"),
            out=dict(net=net,risk=risk,mfe=mfe if end else None,mae=mae if end else None,target=target,exit_reason=state))


def index_strategic(db,src,now):
    if src.execute("select 1 from sqlite_master where name='strategic_entry_blocks'").fetchone():
        cursor=db.execute("""select coalesce(min(case when state='PENDING' then signal_ms end),max(signal_ms),0)
            from experiences where source='strategic_entry'""").fetchone()[0]
        for b,seal,raw,available,result in src.execute("""select bound,seal,plan,available,result from strategic_entry_blocks
                where seal<=? and bound>=? order by bound""",(now,cursor)):
            p=json.loads(raw);out=json.loads(result) if result and available<=now else {}
            complete=bool(out) and all(out.get(k) is not None for k in "ABCDE")
            eligible=bool(b%7200000==0 and complete and p.get("review_inputs") and p["picks"]["A"] and any(out[k]["filled"] for k in "ABCDE"))
            record(db,source="strategic_entry",key=str(b),origin="prospective_virtual",symbol="CRYPTO",strategy="seleccion_compartida",
                signal=b,seal=seal,entry=None,end=available if out else None,state="MATURE" if complete else "INCOMPLETE" if out else "PENDING",
                accepted=False,eligible=eligible,reason="ancla_2h" if b%7200000==0 else "observacion_solapable",version=p["protocol"],decision="consultative",
                features=dict(inputs=p.get("review_inputs")),pred=dict(picks=p["picks"],challenger=p.get("review_prediction")),
                cost=dict(budget_usd=10),out=out)

def sync_strategic():
    with closing(sqlite3.connect(DB,timeout=10)) as db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src,db:
        index_strategic(db,src,int(datetime.now(timezone.utc).timestamp()*1000))

def index_entry_trials(db,src,now):
    if src.execute("select 1 from sqlite_master where name='joint_targets'").fetchone():
        db.execute("""create table if not exists joint_target_memory(id text primary key,arm text,bound integer,seal integer,
            plan text,state text,fill_ms integer,completed integer,outcome text,demo_entry_deal integer)""")
        db.executemany("""insert into joint_target_memory(id,arm,bound,seal,plan,state,fill_ms,completed,outcome)
            values(?,?,?,?,?,?,?,?,?) on conflict(id) do update set state=excluded.state,fill_ms=excluded.fill_ms,
            completed=excluded.completed,outcome=excluded.outcome where joint_target_memory.state!=excluded.state""",
            src.execute("select id,arm,bound,seal,plan,state,fill_ms,completed,outcome from joint_targets where seal<=?",(now,)))
        db.execute("""update joint_target_memory as j set demo_entry_deal=json_extract(e.outcome,'$.broker_report.entry_deals[0]')
            from experiences e where j.demo_entry_deal is null and e.id=json_extract(j.plan,'$.demo_key')
            and e.strategy=j.arm and e.origin='mt5_demo_fill' and e.entry_ms>j.seal""")
    if src.execute("select 1 from sqlite_master where name='entry_trials'").fetchone():
        db.execute("create table if not exists entry_precision_memory(id text primary key,symbol text,bound integer,seal integer,plan text,body text,state text)")
        db.executemany("""insert into entry_precision_memory values(?,?,?,?,?,?,?) on conflict(id)
            do update set body=excluded.body,state=excluded.state where entry_precision_memory.state='active'
            and (entry_precision_memory.body!=excluded.body or entry_precision_memory.state!=excluded.state)""",
            src.execute("select * from entry_trials where seal<?",(now,)))

def sync(db,now):
    from evolution22.intelligence import collect
    shadow=ROOT/"evolution20/results/shadow.sqlite3"
    labels,_,_=collect(now,shadow)
    with db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
        rejection_memory(db,src,now)
        if src.execute("select 1 from sqlite_master where name='adaptive_choices'").fetchone():
            db.execute("create table if not exists adaptive_memory(symbol text,bound integer,seal integer,plan text,outcome text,primary key(symbol,bound))")
            db.executemany("""insert into adaptive_memory values(?,?,?,?,?) on conflict(symbol,bound)
                do update set outcome=excluded.outcome where adaptive_memory.outcome is null and excluded.outcome is not null""",
                src.execute("select * from adaptive_choices where seal<?",(now,)))
            if src.execute("select 1 from sqlite_master where name='adaptive_paths'").fetchone():
                db.execute("create table if not exists adaptive_hypotheses(symbol text,bound integer,side integer,seal integer,setup text,fill text,result text,primary key(symbol,bound,side))")
                db.executemany("""insert into adaptive_hypotheses values(?,?,?,?,?,?,?) on conflict(symbol,bound,side)
                    do update set fill=excluded.fill,result=excluded.result where adaptive_hypotheses.result is null""",
                    src.execute("select * from adaptive_paths where seal<?",(now,)))
        index_entry_trials(db,src,now)
        index_impulses(db,src,now)
    eligible={r["id"] for r in labels}
    with db:
        for source,path in (("specialists13",ROOT/"specialist_lab/prospective/memory.sqlite3"),("evolution20",shadow)):
            with closing(readonly(path)) as c:
                for r in c.execute("select * from opportunities join paths using(id)"):
                    f,p,cost,out=map(unpack,[r["features"],r["prediction"],r["cost"],r["outcome"]])
                    accepted=r["decision"] in ("SIMULATE","ACCEPT")
                    train=source=="evolution20" and r["id"] in eligible
                    reason=("eligible" if train else "other_source_scope" if source!="evolution20" else
                            r["state"] if r["state"]!="MATURE" else "ineligible_for_additional_selector")
                    record(db,source=source,key=r["id"],origin="prospective_hypothetical",symbol=r["symbol"],
                        strategy=f.get("arm",r["strategy"]),signal=r["signal_ms"],seal=r["sealed_ms"],entry=r["entry_ms"],
                        end=r["exit_ms"],state=r["state"],accepted=accepted,eligible=train,reason=reason,
                        version=p.get("version") or p.get("model_version"),decision=r["decision"],features=f,pred=p,cost=cost,out=out)
                if source=="evolution20" and c.execute("select 1 from sqlite_master where name='advice_exits22'").fetchone():
                    db.executemany("insert or ignore into exit_advice values(?,?,?,?,?)",c.execute("select * from advice_exits22"))
        with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as live,closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem:
            intents={r["signal"]:r for r in live.execute("select * from intents")}
            for r in mem.execute("""select o.*,z.exit_ms,z.details,z.diagnostic from opportunities o
                  left join outcomes z using(id)"""):
                f,p,ticket,out=map(unpack,[r["features"],r["prediction"],r["ticket"],r["details"]])
                i=intents.pop(r["id"],None) if r["origin"]=="demo" else None
                broker=unpack(i["report"]) if i else {}
                filled=bool(broker.get("entry_deals"))
                origin={"demo":"mt5_demo_fill" if filled else "demo_decision","historical":"historical_replay",
                        "hypothetical":"prospective_hypothetical"}[r["origin"]]
                state=i["state"] if i else "MATURE" if out else r["decision"]
                if i:
                    diag=broker.get("diagnostics") or {}
                    out=dict(out,broker_report=broker,net=diag.get("realized_net"),risk=unpack(i["packet"]).get("risk"),
                             mfe_usd=broker.get("sampled_mfe_usd"),mae_usd=broker.get("sampled_mae_usd"))
                train,reason=False,"separate_source_and_target"
                if origin=="mt5_demo_fill" and r["id"].startswith("demo:crypto:"):
                    audit=live.execute("select value from controls where key=?",("close_audit:"+r["id"],)).fetchone()
                    train,reason,label=crypto_learning.classify(db,r,f,p,ticket,broker,now,unpack(audit[0]) if audit else None)
                    if label:out["crypto_calibration"]=label
                    if ticket.get("source_id"):
                        out["counterfactual_reference"]=dict(source_id=ticket["source_id"],
                            entry_deals=broker.get("entry_deals"),source_table="signals",target_table="smart_paths",
                            comparison_origin="prospective_hypothetical")

                record(db,source="evolution",key=r["id"],origin=origin,symbol=r["symbol"],strategy=r["strategy"],
                    signal=ticket.get("signal_ms") or f.get("time"),seal=r["decision_ms"],
                    entry=broker.get("entry_time_ms") if i else ticket.get("fill_ms") if origin!="demo_decision" else None,
                    end=broker.get("exit_time_ms") or r["exit_ms"],state=state,accepted=filled or r["decision"]=="accepted",
                    eligible=train,reason=reason,version=r["version"],decision=r["decision"],
                    features=f,pred=p,cost={"ticket":ticket},out=out,broker=broker)
            if intents:raise RuntimeError("unmatched MT5 intents: "+str(len(intents)))
        crypto_learning.review(db,now)
    return len(eligible)


def profit_memory(source,path=DB):
    """Index one management episode per real entry. Policy valuations stay virtual."""
    with closing(sqlite3.connect(path,timeout=10)) as dest,dest:
        dest.execute("create table if not exists profit_experiences(ticket integer primary key, start integer, state text, eligible integer, actual_usd real, hypothetical text, source text)")
        for t,start,state,raw in source.execute("select ticket,start,state,body from profit_tracks"):
            tr=json.loads(raw)
            dest.execute("insert or replace into profit_experiences values(?,?,?,?,?,?,?)",
                (t,start,state,int(state=="MATURE" and tr["eligible"] and not tr.get("awaiting_broker")),tr.get("actual_net"),raw,"lifecycle.profit_votes"))


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(DB,timeout=10)) as db:
        initialize(db)
        return sync(db,int(datetime.now(timezone.utc).timestamp()*1000))

def index_impulses(db,src,at):
    """One virtual memory per decision menu or birth, irrespective of arm count."""
    if not src.execute("select 1 from sqlite_master where name='early_episodes'").fetchone():return
    # Earlier seals used A/F/G alone. Preserve one record per original menu.
    for ver,b,stamp,body,fills in src.execute("""select version,bound,seal,decision,fills from momentum_menus m
        where seal<=? and json_type(decision,'$.choices.A')='text' and not exists
        (select 1 from momentum_menus r where r.bound=m.bound and json_type(r.decision,'$.versions')='object')
        order by bound""",(at,)):
        p=json.loads(body);out={};states=[]
        for symbol in set(p['choices'].values()):
            result=src.execute('select state,details from momentum_results where version=? and bound=? and symbol=?',(ver,b,symbol)).fetchone()
            if result:states.append(result[0]);out[symbol]=json.loads(result[1])
            elif fills is not None and json.loads(fills).get(symbol,{}).get('status')!='virtual':states.append('unfilled')
            else:states.append('pending')
        pending='pending' in states
        state='PENDING' if pending else 'MATURE' if all(v=='sampled_direct' for v in states) else 'INCOMPLETE'
        record(db,source='impulse_legacy',key=f'{ver}:{b}',origin='prospective_virtual',symbol='CRYPTO',
               strategy='continuation_menu',signal=b,seal=stamp,entry=None,end=None if pending else b+2010000,
               state=state,accepted=False,eligible=False,reason='original_comparator',version=ver,decision='consultative',
               features={'menu':p['menu']},pred={'choices':p['choices'],'ev':p['ev'],'rank':p['rank']},
               cost={'fee_rate_assumed':.00015},out={'fills':json.loads(fills or '{}'),'outcomes':out})
    for source in ('impulse_menu','impulse_birth'):
        lower=db.execute("""select coalesce(min(case when state='PENDING' then signal_ms end),
            max(signal_ms),0) from experiences where source=?""",(source,)).fetchone()[0]
        if source=='impulse_menu':
            rows=src.execute("""select bound,seal,decision,fills,version from momentum_menus
             where bound>=? and seal<=? and json_type(decision,'$.versions')='object' order by bound""",(lower,at))
            for b,stamp,body,fills,version in rows:
                picks=json.loads(body);out={};missing=False;pending=False
                for symbol in set(picks['choices'].values()):
                    row=src.execute('select state,details from momentum_results where version=? and bound=? and symbol=?',(version,b,symbol)).fetchone()
                    if row:out[symbol]=dict(state=row[0],**json.loads(row[1]));missing|=row[0]!='sampled_direct'
                    elif fills is not None and json.loads(fills).get(symbol,{}).get('status')!='virtual':missing=True
                    else:pending=True
                state='PENDING' if pending else 'INCOMPLETE' if missing else 'MATURE'
                record(db,source=source,key=f'{version}:{b}',origin='prospective_virtual',symbol='CRYPTO',strategy='early_selection',
                    signal=b,seal=stamp,entry=None,end=None if pending else b+2010000,state=state,accepted=False,
                    eligible=state=='MATURE' and b%7200000==0,reason='ancla_2h' if b%7200000==0 else 'observacion_solapable',
                    version=version,decision='consultative',features={'menu':picks['menu'],'context':picks.get('context',{})},
                    pred=picks['references'],cost={'fee_rate_assumed':.00015},out=dict(outcomes=out,fills=json.loads(fills or '{}')))
        else:
            for sym,b,stamp,body,arms,end in src.execute('select * from early_episodes where bound>=? and seal<=? order by bound,symbol',(lower,at)):
                plan=json.loads(body);alternatives=json.loads(arms)
                state='PENDING' if end is None else 'INCOMPLETE' if any(x.get('state')=='gap' for x in alternatives.values()) else 'MATURE'
                record(db,source=source,key=f'{sym}:{b}',origin='prospective_virtual',symbol=sym,strategy='early_birth',
                    signal=b,seal=stamp,entry=alternatives.get('early',{}).get('fill',{}).get('broker'),end=end,state=state,
                    accepted=False,eligible=b%7200000==0 and state=='MATURE',reason='ancla_2h' if b%7200000==0 else 'observacion_solapable',
                    version=plan['version'],decision='consultative',features=dict(previous=plan['prior'],phase=plan['phase'],**plan['context']),
                    pred=(dict(plan['reference']['pred'],phase_transition=plan['reference']['phase_transition']) if plan['reference'].get('phase_transition') else plan['reference']['pred']),cost={'geometry':plan['reference']['geometry']},out=dict(arms=alternatives))

def impulse_review(db,at):
    from evolution26.market_intelligence import clock_fit,clock_predict
    from evolution26.alpha_discovery import SPEC
    import numpy as np
    db.execute("""create table if not exists impulse_reviews(source text,version text,n integer,stamp integer,
        model text,primary key(source,version,n))""")
    for source,version in db.execute("select distinct source,version from experiences where source in ('impulse_menu','impulse_birth') and eligible=1"):
        by_time={}
        for symbol,b,fr,pr,ou in db.execute("""select symbol,signal_ms,features,prediction,outcome from experiences where
             source=? and version=? and eligible=1 and end_ms<=? order by signal_ms,symbol""",(source,version,at)):
            f,p,o=map(json.loads,(fr,pr,ou))
            if source=='impulse_birth':
                x=list(f[k] for k in ('acceleration','velocity','efficiency','pressure_change','prior_compression'))
                y=[o['arms'][k].get('net_r',0.) for k in ('early','original','structure','better')]
            else:
                ctx=list(f['context'].values())
                if not ctx:continue
                x=[len(ctx),np.mean([r['stage']==2 for r in ctx]),min(r['spread_r'] for r in ctx),max(r['spread_r'] for r in ctx)]
                y=[]
                for k in ('C','B','D','E','G_adapt'):
                    sym=p[k]
                    if sym is None:y.append(0.);continue
                    q=o['fills'][sym];sp=SPEC[sym]
                    unit=(abs(q['entry']-q['sl'])+2*sp['point']+q['entry']*.00015)*sp['trade_contract_size']
                    y.append(o['outcomes'][sym]['net']/unit)
            by_time.setdefault(b,[]).append((x,np.asarray(y)-y[0]))
        n=len(by_time);last=db.execute('select max(n) from impulse_reviews where source=? and version=?',(source,version)).fetchone()[0]
        if n<60 or last and n-last<30:continue
        x,y=zip(*[(np.mean([v[0] for v in group],axis=0),np.mean([v[1] for v in group],axis=0)) for group in by_time.values()])
        x,y=np.asarray(x),np.asarray(y);cut=n*3//4
        mod=clock_fit(x[:cut],y[:cut]);pred=clock_predict(mod,x[cut:],binary=())
        mod.update(train=cut,holdout=n-cut,holdout_delta_r=float(y[cut:][np.arange(n-cut),pred.argmax(axis=1)].sum()),authority='consultative')
        db.execute('insert or ignore into impulse_reviews values(?,?,?,?,?)',(source,version,n,at,dump(mod)))

def sync_impulses(at):
    from .scenario_memory import sync as sync_scenarios
    import time
    # Acquire the destination write reservation before reading its cursor.
    # A retry starts a fresh transaction and refreshes the source snapshot.
    for attempt in range(3):
        try:
            with closing(sqlite3.connect(DB,timeout=.35)) as db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src,db:
                db.execute("begin immediate")
                src.execute("begin")
                index_impulses(db,src,at)
                impulse_review(db,at)
                sync_scenarios(db,src,at)
            return
        except sqlite3.OperationalError as exc:
            if getattr(exc,"sqlite_errorcode",0)&255 not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED) or attempt==2:
                raise
            time.sleep(.10*(attempt+1))

if __name__=="__main__": print(run())

