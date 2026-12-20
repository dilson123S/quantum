"""Daily shadow challenger review and prequential monitoring. No automatic promotion."""
from contextlib import closing
from datetime import datetime,UTC
import json,sqlite3
from .models import load,train,prospective
from .data import OUT
from evolution20.rules import OUT as PREV
def review(now):
    destination=OUT/"live_review.json"
    old=json.loads(destination.read_text()) if destination.exists() else {}
    day=datetime.fromtimestamp(now/1000,UTC).date().isoformat()
    reg=json.loads((OUT/"registry.json").read_text())
    rows=prospective(now);ids=set(rows.get("id",[]));trained=set(load(reg["challenger"]).get("latest_hypothetical_ids",[]))
    status="waiting_60_mature_30_new"
    if len(ids)>=60 and len(ids-trained)>=30 and old.get("training_day")!=day:
        train();reg=json.loads((OUT/"registry.json").read_text());status="new_shadow_candidate";old['training_day']=day
    scores={}
    with closing(sqlite3.connect((PREV/"shadow.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        for prediction,seal,entry,end,outcome in db.execute("select prediction,sealed_ms,entry_ms,exit_ms,outcome from opportunities join paths using(id) where state='MATURE' and exit_ms<?",(now,)):
            if not seal<entry<=end:continue
            p=json.loads(prediction).get('selector21',{});o=json.loads(outcome)
            if not p.get("version") or "return_boost" not in p or "champion_r" not in p:continue
            s=scores.setdefault(p['version'],dict(n=0,accepted=0,accepted_r=0.,avoided=0.,forgone=0.,paired_delta_r=0.,accepted_last=[]));s['n']+=1
            accepted=p['action'] in ('PRIORITIZE','ACCEPT','REDUCE_RISK');r=o['r']
            if accepted:s['accepted']+=1;s['accepted_r']+=r;s['accepted_last'].append((end,r))
            else:s['avoided']+=max(0,-r);s['forgone']+=max(0,r)
            s['paired_delta_r']+=r*(int(p['return_boost']>0)-int(p['champion_r']>0))
    for s in scores.values():
        recent=[r for _,r in sorted(s.pop('accepted_last'))[-30:]]
        s["deterioration"]="insufficient_data" if len(recent)<30 else "review" if sum(recent)<0 else "monitor"
    old.update(utc=datetime.now(UTC).isoformat(),eligible=len(ids),new_since_fit=len(ids-trained),status=status,scores=scores)
    tmp=destination.with_suffix('.tmp');tmp.write_text(json.dumps(old,indent=2));tmp.replace(destination)
def rollback(version):
    import hashlib
    path=OUT/'registry.json';reg=json.loads(path.read_text())
    if version not in reg['versions'] or hashlib.sha256((OUT/(version+'.joblib')).read_bytes()).hexdigest()!=version:raise ValueError('unverified version')
    reg['challenger']=version;tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(reg,indent=2));tmp.replace(path)
