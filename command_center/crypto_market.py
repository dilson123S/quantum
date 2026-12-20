from contextlib import closing
import json
from evolution22.status import ROOT,readonly

def sections():
    with closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as db:
        if not db.execute("select 1 from sqlite_master where name='market_frames'").fetchone():return {}
        row=db.execute("select * from market_frames order by bound desc limit 1").fetchone()
        if not row:return {"Crypto Market Intelligence":[dict(estado="Esperando cierre M5 completo")]}
        f=json.loads(row["data"])
        summary=[dict(instrumento=s,bar_ms=row["bound"],sello_ms=row["seal"],direccion_mercado=f["breadth"],
                      regimen=v["regime"],transicion=v.get("regime_changed"),volatilidad_pct=v["vol_pct"],cambio_volatilidad=v["vol_ratio"],
                      contradiccion=v["contradiction"],divergencia=v["diverges"],exposicion_neta_usd=f["exposure"][s],
                      **{"momentum_"+k+"m_pct":x for k,x in v["momentum"].items()},
                      **{"relativo_BTC_"+k+"m_pct":x for k,x in v["relative_btc"].items()}) for s,v in f["instruments"].items()]
        with closing(readonly(ROOT/"evolution23/results/lifecycle.sqlite3")) as life:
            tickets={r[0]:r[1] for r in life.execute("select source_id,ticket from ticket_context")}
        signals=[]
        for r in db.execute("""select v.*,s.entry_ms,s.exit_ms,s.label from context_votes v join signals s using(id)
                               order by bound desc,id limit 80"""):
            votes=json.loads(r['votes'])
            signals.append(dict(id=r['id'],ticket_demo=tickets.get(r["id"]),sello=r["seal"],predicciones_r={k:v["r"] for k,v in votes.items()},
                candidatos_familia={k:v["family_candidate"] for k,v in votes.items() if v.get("family_candidate")},
                candidatos_demo_por_objetivo={k:v["demo_candidates"] for k,v in votes.items() if v.get("demo_candidates")},
                modelos={k:v["version"] for k,v in votes.items()},spread_sobre_stop=json.loads(r["inputs"])["D"][-1],
                resultado_virtual_r=json.loads(r["label"])["r"] if r["label"] and r["seal"]<r["entry_ms"] else None))
        views=[dict(ambito=r["scope"],modelo=r["model"],grupos=r["n"],**{k:v for k,v in json.loads(r["fit"]).items() if k!="beta"})
               for r in db.execute("select * from context_reviews order by seal desc limit 100")]
        from evolution26.market_intelligence import context_progress,demo_context_samples,labelled,now,clock_status,clock_detail,multi_progress,multi_objective_scores
        at=now()
        progress=context_progress(db,labelled(db,at),"prospective_shadow",at)
        market_learning=clock_status(db,0,at)
        learning_rows,multi,multi_a30=clock_detail(db,0,at,additional_baseline=True)
        tracking=multi_progress(db,0,at)
        objective_scores=multi_objective_scores(db,0,at)
        with closing(readonly(ROOT/"evolution23/results/lifecycle.sqlite3")) as life,closing(readonly(ROOT/"evolution23/results/experience.sqlite3")) as mem:
            progress+=context_progress(db,demo_context_samples(db,life,mem,at),"mt5_demo",at)
        realized=[]
        for r in db.execute("select * from opportunity_groups where outcome is not null and outcome!='[]' order by bound desc limit 30"):
            realized.extend(dict(bar_ms=r["bound"],**g) for g in json.loads(r["outcome"]))
        econ={}
        for r in db.execute("""select v.votes,h.net from context_votes v join signals s using(id) join holdings h using(id)
            where s.market='crypto' and v.seal<s.entry_ms and h.book='Crypto' and h.state='CLOSED'"""):
            votes=json.loads(r["votes"])
            if votes["A"]["r"] is None:continue
            for k,v in votes.items():
                a=econ.setdefault(k,dict(n=0,trained=0,net_shadow_usd=0.,delta_vs_A_usd=0.))
                a["n"]+=1;a["trained"]+=int(v["trained"]);accept=v["r"]>0
                a["net_shadow_usd"]+=r["net"]*accept
                a["delta_vs_A_usd"]+=r["net"]*(int(accept)-int(votes["A"]["r"]>0))
    return {"Aprendizaje prospectivo del mercado sin señal":market_learning,"Pronósticos por instrumento y horizonte":learning_rows,
            "Seguimiento multitemporal M30":tracking,"Objetivos predictivos M30 frente al mercado":objective_scores,
            "Comparación multitemporal virtual M30":[dict(politica=k,**v) for k,v in multi.items()],
            "Políticas frente a la entrada individual M30":[dict(politica=k,**v) for k,v in multi_a30.items()],
            "Crypto Market Intelligence":summary,"Correlaciones M5 (48 retornos)":[dict(instrumento=s,**v) for s,v in f["correlations"].items()],
            "Predicciones de contexto por señal y ticket":signals,"Aporte económico en cartera virtual":[dict(modelo=k,regla_virtual="aceptar si expectativa > 0 R",**v) for k,v in econ.items()],
            "Grupos simultáneos · alternativas virtuales":realized,"Validación cronológica del contexto":views,"Progreso por especialista contextual":progress}
