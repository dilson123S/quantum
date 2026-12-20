"""Daily mature-demo review, candidate governance and rollback. Never connects to a broker."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3

import numpy as np

from .models import FEATURES, OUT, digest, load_model, predict, vector
from .models_train import fit, metrics, record_version, sha, write

FROZEN = "B1-NE"


def demo_rows(connection, asof_ms):
    sql = """SELECT o.id,o.decision_ms,o.features,o.ticket,o.prediction,
                    x.exit_ms,x.details FROM opportunities o JOIN outcomes x ON o.id=x.id
             WHERE o.origin='demo' AND o.strategy='B1-NE' AND o.decision='accepted'
             AND x.exit_ms<? ORDER BY o.decision_ms,o.id"""
    for key, at, features, ticket, prediction, exit_ms, details in connection.execute(sql,(asof_ms,)):
        ticket, details = json.loads(ticket), json.loads(details)
        yield dict(id=key, decision_ms=at, features=json.loads(features), exit_ms=exit_ms,
                   prediction=json.loads(prediction) if prediction else None, risk=ticket.get("risk"),
                   net=details.get("net"), exit_regime=details.get("exit_regime"), spread_cost=details.get("spread"), slip_cost=details.get("slip"),
                   commission=details.get("fee"), swap=details.get("swap"), source="demo")


def review(rows, asof_ms, out=OUT):
    """Idempotent; never trains on historical or hypothetical outcomes mixed with demo."""
    model = load_model(out/"challenger.json")
    mature, seen, invalid = [], set(), 0
    for r in rows:
        if r.get("source") != "demo" or r.get("exit_ms") is None or r["exit_ms"] >= asof_ms:
            continue
        if r["id"] in seen:
            raise ValueError("Duplicate demo opportunity")
        seen.add(r["id"])
        try:
            vector(r["features"], r["decision_ms"])
            if r["exit_ms"] < r["decision_ms"] or r["risk"] <= 0:
                raise ValueError
            amounts=[r.get(k) for k in ("spread_cost","slip_cost","commission","swap")]
            cost=None
            if all(isinstance(x,(float,int)) and math.isfinite(x) for x in amounts):
                cost=(sum(amounts[:3])-amounts[3])/r["risk"]
            outcome = r["net"]/r["risk"]
            if not math.isfinite(outcome):
                raise ValueError
            mature.append(dict(r,r=outcome,cost_r=cost))
        except (ValueError, KeyError, TypeError, ZeroDivisionError):
            invalid += 1
    mature.sort(key=lambda r:(r["decision_ms"], r["id"]))
    paired = {}
    for r in mature:
        snapshot = r.get("prediction") or {}
        for p in snapshot.get("forecasts",[snapshot]):
            if not (p.get("model_hash") and 0 < p.get("recorded_ms",0) <= r["decision_ms"] < r["exit_ms"]):
                continue
            key = p["model_hash"]
            if len(key)!=64 or any(ch not in "0123456789abcdef" for ch in key):
                continue
            try:
                artifact = load_model(out/"versions"/(key+".json"))
                expected = predict(r["features"],r["decision_ms"],artifact)
                if not all(math.isclose(expected[k],p[k],abs_tol=1e-12) for k in
                           ("probability_favorable","expected_net_r")):
                    continue
            except (FileNotFoundError, KeyError, ValueError, TypeError):
                continue
            history = paired.setdefault(key,[])
            if history and history[-1]["id"] == r["id"]:
                continue
            history.append(dict(r,p=expected["probability_favorable"],expected_r=expected["expected_net_r"],
                                prior=artifact["training_prior"]))
    ids = {r["id"] for r in mature}
    statefile = out/"candidate_progress.json"
    state = json.loads(statefile.read_text(encoding="utf8")) if statefile.exists() else {"ids":[]}
    new = len(ids-set(state["ids"]))
    stats = dict(asof_ms=asof_ms, mature_demo=len(mature), invalid_data=invalid, complete_cost_breakdowns=sum(r["cost_r"] is not None for r in mature),
                 new_since_last_fit=new, status="awaiting_60_mature_or_30_new",
                 model_hash=state.get("candidate"), paired={h:metrics(x) for h,x in paired.items()})
    stats["missing_cost_components"]={k:sum(r.get(k) is None for r in mature)
                                      for k in ("spread_cost","slip_cost","commission","swap")}
    for key, summary in stats["paired"].items():
        if summary["incremental_net_usd"] <= 0 or summary["brier"] > summary["prior_brier"]:
            summary["deterioration_warning"] = True
        else:
            summary["deterioration_warning"] = False
    if mature:
        x = np.asarray([vector(r["features"],r["decision_ms"]) for r in mature[-30:]])
        shift = (x.mean(axis=0)-np.array(model["mean"]))/np.array(model["scale"])
        stats["last_30_mean_shift_in_training_sd"] = dict(zip(FEATURES,shift.tolist()))
    if len(mature) >= 60 and new >= 30:
        try:
            candidate = fit(mature,asof_ms,"mature prospective demo B1-NE",fallback_cost_r=model["cost_r"])
        except ValueError as exc:
            stats["status"] = str(exc)
        else:
            trained_at=datetime.now(timezone.utc).isoformat()
            record_version(candidate,trained_at,out=out,evaluation={"status":"awaiting prospective paired outcomes"})
            write(statefile,dict(candidate=candidate["hash"],ids=sorted(ids),trained_at_ms=asof_ms))
            stats.update(status="new_shadow_candidate",model_hash=candidate["hash"])
    write(out/"daily_review.json",stats)
    return stats


def registry(out):
    c = sqlite3.connect(out/"governance.sqlite3",timeout=15)
    c.execute("""CREATE TABLE IF NOT EXISTS history
        (seq INTEGER PRIMARY KEY, stamp TEXT, action TEXT, previous TEXT, current TEXT,
         operator TEXT, evidence TEXT)""")
    return c


def selected(c):
    row=c.execute("SELECT current FROM history ORDER BY seq DESC LIMIT 1").fetchone()
    return row[0] if row else FROZEN


def forecast_versions(features, decision_ms, *, out=OUT):
    """Score registered advisory and shadow versions before sealing a decision in the journal."""
    started=int(datetime.now(timezone.utc).timestamp()*1000)
    if not int(features["time"]) <= decision_ms <= started <= int(features["time"])+60000:
        raise ValueError("Prospective score requires a current closed bar and causal start")
    primary=load_model(out/"challenger.json")
    models={primary["hash"]:primary}
    with closing(registry(out)) as c:
        advisory=selected(c)
    statefile=out/"candidate_progress.json"
    latest=json.loads(statefile.read_text(encoding="utf8"))["candidate"] if statefile.exists() else None
    for key in (advisory,latest):
        if key and key!=FROZEN and key not in models:
            models[key]=load_model(out/"versions"/(key+".json"))
    forecasts=[predict(features,decision_ms,model) for model in models.values()]
    stamp=int(datetime.now(timezone.utc).timestamp()*1000)
    if not started <= stamp <= int(features["time"])+60000:
        raise ValueError("Prospective forecast requires a current closed bar")
    for f in forecasts:
        f["recorded_ms"]=stamp
    return dict(advisory_version=advisory,forecasts=forecasts,recorded_ms=stamp,decision_ms=stamp)


def governance(action, operator, *, evidence=None, out=OUT):
    """Persist the reviewed advisory version. Explicit operator identity authorizes this command only."""
    if not operator.strip() or action not in {"promote","rollback"}:
        raise ValueError("Explicit operator and valid action required")
    with closing(registry(out)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        previous = selected(c)
        if action == "rollback":
            if previous == FROZEN:
                raise ValueError("Frozen B1-NE already selected")
            target = FROZEN
        else:
            if not evidence:
                raise ValueError("Missing independent review evidence")
            target = evidence.get("model_hash","")
            if len(target) != 64 or any(k not in "0123456789abcdef" for k in target):
                raise ValueError("Invalid model hash")
            candidate=load_model(out/"versions"/(target+".json"))
            gates=("no_leakage","independent_time_comparison","costs_included","risk_acceptable","technical_tests_passed")
            if candidate["hash"] != target or any(evidence.get(k) is not True for k in gates):
                raise ValueError("Review gates failed")
            for k in ("test_report","risk_report","provenance_report"):
                ref=evidence.get(k)
                if not isinstance(ref,dict) or not ref.get("path"):
                    raise ValueError("Missing review evidence: "+k)
                path=Path(ref["path"])
                if not path.is_file() or sha(path)!=ref.get("sha256"):
                    raise ValueError("Review evidence hash mismatch: "+k)
            daily=json.loads((out/"daily_review.json").read_text(encoding="utf8"))
            pair=daily["paired"].get(target,{})
            if pair.get("n",0)<30 or pair.get("incremental_net_usd",0)<=0 or pair.get("incremental_r_per_opportunity",0)<=0:
                raise ValueError("Insufficient prospective paired economic evidence")
            if target == previous:
                raise ValueError("Version already selected")
        c.execute("INSERT INTO history(stamp,action,previous,current,operator,evidence) VALUES(?,?,?,?,?,?)",
                  (datetime.now(timezone.utc).isoformat(),action,previous,target,operator,json.dumps(evidence)))
        return target


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=["daily","status","promote","rollback"])
    parser.add_argument("--operator")
    parser.add_argument("--evidence",type=Path)
    parser.add_argument("--memory",type=Path,default=OUT.parent/"memory.sqlite3")
    args=parser.parse_args()
    if args.action=="daily":
        now=int(datetime.now(timezone.utc).timestamp()*1000)
        with closing(sqlite3.connect(args.memory.resolve().as_uri()+"?mode=ro",uri=True)) as c:
            result=review(demo_rows(c,now),now)
    elif args.action=="status":
        with closing(registry(OUT)) as c:
            result=dict(selected_advisory_version=selected(c),history=c.execute("SELECT * FROM history ORDER BY seq").fetchall())
    else:
        evidence=json.loads(args.evidence.read_text(encoding="utf8")) if args.evidence else None
        result=governance(args.action,args.operator or "",evidence=evidence)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
