"""Candidate-only chronological review of mature paired prospective observations."""
import hashlib
import json
import math
from collections import defaultdict

import numpy as np

from evolution24.memory import obj


def review(db, now):
    db.execute("""create table if not exists economic_fits(kind text,arm text,n integer,trained_ms integer,
        version text,artifact text,primary key(kind,arm,n))""")
    groups=defaultdict(list)
    for r in db.execute("""select o.strategy,o.signal_ms,o.sealed_ms,o.features,o.prediction,
              p.entry_ms,p.exit_ms,p.outcome,l.review_ms,l.result from opportunities o join paths p using(id)
              join alternative_labels l using(id) where o.signal_ms<=o.sealed_ms and o.sealed_ms<p.entry_ms
              and p.entry_ms<p.exit_ms and p.exit_ms<=l.review_ms and l.review_ms<? order by o.signal_ms""",(now,)):
        f=obj(r["features"]);lab=obj(r["result"]);base=lab["reference_net_r"]
        if not math.isfinite(base):continue
        # A rejected signal is eligible when its hypothetical geometry and both quotes matured.
        def add(kind,bucket,actions):
            values={k:v-base for k,v in actions.items() if isinstance(v,(float,int)) and math.isfinite(v)}
            if values:groups[kind,r["strategy"]].append((r["signal_ms"],r["review_ms"],str(bucket),values))
        choices={k:(v.get("net_r") if isinstance(v,dict) else v) for k,v in lab["entry"].items()}
        choices["REDUCE_RISK"]=.5*base
        add("Entry AI",f.get("quality",0) and float(f["quality"])>=.7,choices)
        add("Context AI",(f.get("regime"),f.get("session")),{"KEEP":base,"REDUCE_RISK":.5*base})
        add("Capital Intelligence",f.get("session"),{"KEEP":base,"HALF":.5*base})
        add("Profit Intelligence",f.get("regime"),choices)
        checkpoints=[v for v in lab.get("profit25",[]) if "HOLD" in v["values"]]
        if checkpoints:add("Exit AI",f.get("session"),checkpoints[0]["values"])
    progress=[]
    for (kind,arm),rows in groups.items():
        old=db.execute("select n,version,trained_ms from economic_fits where kind=? and arm=? order by n desc limit 1",(kind,arm)).fetchone()
        n=len(rows);last=old["n"] if old else 0
        if n>=60 and n-last>=30:
            boundary=rows[int(n*.75)][0]
            train=[r for r in rows if r[1]<boundary];test=[r for r in rows if r[0]>=boundary]
            if len(train)>=25 and len(test)>=10:
                cells=defaultdict(list)
                for _,_,bucket,actions in train:
                    for action,delta in actions.items():cells[bucket,action].append(delta)
                policy={}
                for (bucket,action),deltas in cells.items():
                    if len(deltas)<10:continue
                    lower=float(np.mean(deltas)-1.64*np.std(deltas,ddof=1)/math.sqrt(len(deltas)))
                    if lower>policy.get(bucket,(None,0))[1]:policy[bucket]=(action,lower)
                gains=[actions.get(policy.get(bucket,(None,0))[0],0.) for _,_,bucket,actions in test]
                artifact=dict(policy=policy,cut_ms=boundary,training=len(train),test=len(test),
                    holdout_mean_increment_r=float(np.mean(gains)),authority="candidate_only",
                    information="sealed prospective hypothetical per original risk unit")
                payload=json.dumps(artifact,sort_keys=True)
                version=hashlib.sha256((kind+arm+str(n)+payload).encode()).hexdigest()[:20]
                db.execute("insert or ignore into economic_fits values(?,?,?,?,?,?)",(kind,arm,n,now,version,payload))
                old=dict(n=n,version=version,trained_ms=now)
        progress.append(dict(component=kind,arm=arm,mature=n,remaining=max(0,60-n,30-(n-(old["n"] if old else 0))),
            candidate=old["version"] if old else None,last_fit_ms=old["trained_ms"] if old else None))
    return progress
