"""Prospective prequential monitoring; rankings never grant execution permissions."""
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
from evolution22.status import readonly,ROOT
from .experience import OUT, DB
from .crypto_learning import progress

SIZE={"ACCEPT":1.,"REDUCE_RISK":.5,"REJECT":0.,"WAIT":0.}


def paired(db):
    samples=defaultdict(list)
    for r in db.execute("""select prediction,outcome,end_ms,signal_ms from experiences where
        source='evolution20' and eligible=1 order by end_ms,id"""):
        pred,out=map(json.loads,r[:2])
        result=out["r"]
        for name in ("entry","context"):
            champion=(pred.get("adaptive22") or {}).get(name) or {}
            challenger=champion.get("challenger") or {}
            if not all(m.get("version") and m.get("action") in SIZE and m.get("training_cutoff_ms",r[3])<r[3] for m in (champion,challenger)):continue
            if champion["version"]==challenger["version"]:continue
            weight=SIZE[challenger["action"]]-SIZE[champion["action"]]
            p=challenger.get("false_break_probability")
            brier=None if p is None else (p-float(result<0 and out["mfe_r"]>=.25))**2
            price=out.get("risk")
            friction=None if not price else (out["gross"]-out["net"])/price
            samples[(name,champion["version"],challenger["version"])].append(
                (r[2],weight*result,SIZE[challenger["action"]]*result,max(0,-result)*(-min(weight,0)),
                 max(0,result)*(-min(weight,0)),brier,friction))
    records=[]
    for (name,champ,chall),rows in samples.items():
        delta=np.array([r[1] for r in rows])
        net=np.array([r[2] for r in rows]);curve=np.r_[0,net.cumsum()]
        weeks=defaultdict(float)
        for r in rows:weeks[int(r[0])//604800000]+=r[1]
        brier=[r[5] for r in rows if r[5] is not None]
        costs=[r[6] for r in rows if r[6] is not None]
        records.append(dict(model=name,champion=champ,challenger=chall,n=len(rows),incremental_r=float(delta.sum()),
            expected_r=float(net.mean()),drawdown_r=float((np.maximum.accumulate(curve)-curve).max()),
            avoided_r=sum(r[3] for r in rows),forgone_r=sum(r[4] for r in rows),
            brier=float(np.mean(brier)) if brier else None,mean_cost_r=float(np.mean(costs)) if costs else None,
            weekly_delta_r=dict(weeks),deterioration="insufficient_data" if len(delta)<30 else
            "review" if delta[-30:].sum()<0 else "monitor",authority="advisory",
            unit="per-opportunity R; prospective incremental USD requires shared allocation"))
    return records


def snapshot():
    with closing(readonly(DB)) as db:
        counts=[dict(r) for r in db.execute("select origin,state,count(*) as n from experiences group by origin,state")]
        grants=[dict(r) for r in db.execute("select ai,level,model,until_ms from permissions order by ai")]
        exclusions=dict(db.execute("select reason,count(*) from experiences where source='evolution20' group by reason"))
        row=db.execute("""select id,symbol,strategy,sealed_ms,prediction from experiences where
              json_type(prediction,'$.adaptive22')='object' order by sealed_ms desc limit 1""").fetchone()
        latest=dict(row) if row else None
        if latest:
            p=json.loads(latest.pop("prediction"));choice=p["adaptive22"]
            latest.update(action=choice["action"],reason=choice["reason"],version=choice.get("version"))
        recent=db.execute("""select source,id,origin,end_ms from experiences where end_ms is not null
                 and origin in ('prospective_hypothetical','mt5_demo_fill') order by end_ms desc limit 1""").fetchone()
        errors=[dict(r) for r in db.execute("""select source,id,sealed_ms from experiences where
              json_type(prediction,'$.error')='text' or json_type(prediction,'$.reference_models.reason')='text'
              and json_extract(prediction,'$.reference_models.reason') like '%NoneType%' or
              json_type(prediction,'$.adaptive22.error')='text' order by sealed_ms desc limit 10""")]
        result=dict(utc=datetime.now(timezone.utc).isoformat(),origins=counts,permissions=grants,
            exclusions=exclusions,latest_prediction=latest,latest_mature=dict(recent) if recent else None,
            crypto_demo=progress(db),paired=paired(db),errors=errors,eligible=exclusions.get("eligible",0))
    registry=json.loads((ROOT/"evolution22/results/intelligence_registry.json").read_text())
    review=json.loads((ROOT/"evolution22/results/intelligence_live_review.json").read_text())
    new=review["new_since_fit"]
    result.update(last_fit=registry.get("training_day") or "ajuste histórico inicial",
                  next_labels=max(0,60-review["eligible"],30-new),review=review["status"],version=registry["challenger"])
    return result
