"""Versioned challenger trained only on 2.4's sealed and subsequently matured paths."""
import hashlib
import json
import math

import numpy as np

from .memory import obj


def vector(features):
    side=features.get("side")
    quality=features.get("quality")
    if side not in (-1,1) or quality is None or not math.isfinite(float(quality)):
        return None
    def direction(k):
        return side*(features.get(k) or 0)
    return [1.,float(quality),direction("h1_direction"),direction("h4_direction"),
            float(features.get("spread_stop") or 0)]


def advise(db,arm,features):
    v=vector(features)
    if v is None:
        return None
    for row in db.execute("SELECT version,artifact FROM fits ORDER BY trained_ms DESC LIMIT 10"):
        a=obj(row["artifact"])
        if a["arm"]==arm and a["last_label_ms"]<features["signal_ms"]:
            return dict(version=row["version"],expected_net_r=float(np.array(v)@a["coefficients"]),
                        authority="consultative",training_cutoff_ms=a["last_label_ms"])
    return None


def review(db,now,*,include_technical=False):
    arms={}
    for r in db.execute("""SELECT * FROM opportunities JOIN paths USING(id) WHERE state='MATURE'
                    AND signal_ms<=sealed_ms AND sealed_ms<entry_ms AND entry_ms<exit_ms AND exit_ms<?
                    ORDER BY exit_ms,id""",(now,)):
        f=obj(r["features"]); o=obj(r["outcome"]); pred=obj(r["prediction"])
        v=vector(f)
        eligible = pred.get("eligible") or (include_technical and
            (r["technical"] == "eligible" or r["decision"] in ("technical_pass","accepted")))
        if v is None or not eligible or not math.isfinite(float(o["r"])):
            continue
        arms.setdefault(r["strategy"],[]).append((r["id"],v,o["r"],r["signal_ms"],r["exit_ms"]))
    summary={}
    for arm,rows in arms.items():
        old=[obj(r[0]) for r in db.execute("SELECT artifact FROM fits ORDER BY trained_ms DESC")]
        previous=next((r for r in old if r["arm"]==arm),None)
        n=len(rows);last=previous["n"] if previous else 0
        summary[arm]=dict(eligible=n,last_fit=last,needed=max(0,60-n,30-(n-last)))
        if n<60 or n-last<30:
            continue
        cut=sorted(x[3] for x in rows)[int(.75*n)]
        train=[x for x in rows if x[4]<cut];test=[x for x in rows if x[3]>=cut]
        if len(train)<25 or len(test)<10:
            continue
        x=np.asarray([v[1] for v in train]);y=np.asarray([v[2] for v in train])
        coef=np.linalg.solve(x.T@x+np.diag([1.,12.,12.,12.,12.]),x.T@y)
        forecast=np.asarray([r[1] for r in test])@coef
        realized=np.asarray([r[2] for r in test])
        delta=np.where(forecast<=0,-realized,0.)
        artifact=dict(arm=arm,n=n,train=len(train),test=len(test),last_label_ms=max(r[4] for r in rows),
                      coefficients=coef.tolist(),rmse_r=float(np.sqrt(np.mean((forecast-realized)**2))),
                      holdout_delta_per_signal_r=float(delta.mean()),seed=24,authority="consultative",
                      target="hypothetical_unit_net_r",cutoff_ms=cut)
        keys=json.dumps([r[0] for r in rows]).encode()
        version="feedback24-"+hashlib.sha256(keys+json.dumps(artifact,sort_keys=True).encode()).hexdigest()[:18]
        with db:
            db.execute("INSERT OR IGNORE INTO fits VALUES(?,?,?,?)",(version,now,n,json.dumps(artifact)))
        summary[arm]["new_version"]=version
    count=sum(v["eligible"] for v in summary.values())
    exit_status=review_exit(db,now)
    return dict(eligible=count,by_arm=summary,exit=exit_status,trained=db.execute("SELECT COUNT(*) FROM fits").fetchone()[0],
                first_fit=60,refit_increment=30,champion="Evolution 2.3",
                status="esperando etiquetas maduras" if count<60 else "revisión cronológica por estrategia")


def exit_vector(context):
    keys=("progress_r","trough_r","elapsed_minutes","spread_stop")
    nums=[context.get(k) for k in keys]
    if any(v is None or not math.isfinite(float(v)) for v in nums):
        return None
    return [1.,float(nums[0]),float(nums[1]),float(nums[2])/60,float(nums[3])]


def review_exit(db,now):
    rows=[]
    for r in db.execute("""SELECT e.*,p.exit_ms,p.outcome FROM exit_predictions e JOIN paths p USING(id)
                         WHERE p.state='MATURE' AND e.quote_ms<=e.sealed_ms AND e.sealed_ms<p.exit_ms
                         AND p.exit_ms<? ORDER BY p.exit_ms,e.sealed_ms""",(now,)):
        ctx=obj(r["context"]); v=exit_vector(ctx)
        if v is None or not obj(r["prediction"]).get("eligible"):
            continue
        rows.append((r["id"],r["sealed_ms"],r["exit_ms"],v,obj(r["outcome"])["r"]-ctx["available_net_r"]))
    previous=db.execute("SELECT n FROM fits WHERE version LIKE 'exitfeedback24-%' ORDER BY trained_ms DESC LIMIT 1").fetchone()
    n=len({r[0] for r in rows}); last=previous[0] if previous else 0
    result=dict(mature_signals=n,checkpoints=len(rows),last_fit=last,needed=max(0,60-n,30-(n-last)))
    if result["needed"]:return result
    first={}
    for key,seal,*_ in rows:first[key]=min(first.get(key,seal),seal)
    cut=sorted(first.values())[int(.75*n)]
    train=[r for r in rows if r[2]<cut];test=[r for r in rows if first[r[0]]>=cut]
    if len({r[0] for r in train})<25 or len({r[0] for r in test})<10:return result
    from collections import Counter
    weights=Counter(r[0] for r in train)
    x=np.asarray([r[3] for r in train]);y=np.asarray([r[4] for r in train])
    w=np.asarray([1/weights[r[0]] for r in train])
    coef=np.linalg.solve(x.T@(x*w[:,None])+np.diag([1.,12.,12.,12.,12.]),x.T@(w*y))
    residual=np.array([r[4] for r in test])-np.array([r[3] for r in test])@coef
    a=dict(arm="exit:Nasdaq",coefficients=coef.tolist(),n=n,last_label_ms=max(r[2] for r in rows),
           cutoff_ms=cut,holdout_rmse_r=float(np.sqrt(np.mean(residual**2))),authority="consultative",
           target="hold_minus_immediate_net_r",training_unit="equal_weight_per_signal")
    version="exitfeedback24-"+hashlib.sha256(json.dumps(a,sort_keys=True).encode()).hexdigest()[:16]
    with db:db.execute("INSERT OR IGNORE INTO fits VALUES(?,?,?,?)",(version,now,n,json.dumps(a)))
    return dict(result,new_version=version)


def exit_advice(db,context):
    row=db.execute("SELECT version,artifact FROM fits WHERE version LIKE 'exitfeedback24-%' ORDER BY trained_ms DESC LIMIT 1").fetchone()
    v=exit_vector(context)
    if not row or v is None:return None
    a=obj(row["artifact"])
    if a["last_label_ms"]>=context["decision_ms"]:return None
    return dict(version=row["version"],hold_minus_immediate_net_r=float(np.array(v)@a["coefficients"]),
                authority="consultative")
