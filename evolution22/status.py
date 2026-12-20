"""Read-only diagnostics for the separate demo and hypothetical learning ledgers."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from evolution21.data import CORE

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evolution22/results"


def readonly(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def inspect():
    stages = Counter()
    quality = defaultdict(lambda: dict(scored=0, mature=0, accepted=0, accepted_r=0.,
                                        avoided_loss_r=0., forgone_gain_r=0.))
    origins = {}
    recent = []
    observed = 0
    with closing(readonly(ROOT / "evolution20/results/shadow.sqlite3")) as db:
        for row in db.execute("select * from opportunities join paths using(id) order by sealed_ms"):
            f, p = json.loads(row["features"]), json.loads(row["prediction"])
            decision = p.get("adaptive22")
            o = json.loads(row["outcome"] or "{}")
            timing = row["state"] == "MATURE" and row["signal_ms"] <= row["sealed_ms"] < row["entry_ms"] <= row["exit_ms"]
            if row["state"] != "MATURE":
                stages[row["state"]] += 1
            elif not timing:
                stages["invalid_timing"] += 1
            elif f.get("arm") in CORE:
                stages["core_only"] += 1
            elif not f.get("accepted",True):
                stages["technical_rejection"] += 1
            elif not f.get("stop_distance") or o.get("risk",0)<=0:
                stages["unpriced"] += 1
            else:
                stages["eligible_training"] += 1
            if not decision:
                continue
            observed += 1
            recent.append(dict(id=row["id"], decision_utc=datetime.fromtimestamp(row["sealed_ms"]/1000,timezone.utc).isoformat(),
                               action=decision["action"],reason=decision["reason"],state=row["state"],
                               return_boost=decision.get("return_boost"),entry=decision.get("entry"),
                               context=decision.get("context"),exit=decision.get("exit"),version=decision.get("version")))
            if decision.get("scope")!="additional" or not f.get("accepted",True):
                continue
            for name,action in (("decision",decision["action"]),("return_boost",decision.get("boost_action")),
                                ("entry",(decision.get("entry") or {}).get("action")),("ridge",decision.get("ridge_action"))):
                if not action:continue
                score=quality[name]
                score["scored"]+=1
                if not timing:continue
                r=o["r"]
                score["mature"]+=1
                if action in ("ACCEPT","REDUCE_RISK","PRIORITIZE"):
                    score["accepted"]+=1
                    score["accepted_r"]+=r
                else:
                    score["avoided_loss_r"]+=max(0,-r)
                    score["forgone_gain_r"]+=max(0,r)
        first=db.execute("select min(sealed_ms) from opportunities where json_extract(prediction,'$.adaptive22') is not null").fetchone()[0]
    for label, path in (("observador_1_3","specialist_lab/prospective/memory.sqlite3"),("observador_2","evolution20/results/shadow.sqlite3")):
        with closing(readonly(ROOT/path)) as db:
            origins[label]=dict(db.execute("select state,count(*) from paths group by state"))
    with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as db:
        states=dict(db.execute("select state,count(*) from intents group by state"))
        confirmed=db.execute("select count(*) from intents where state='CLOSED' and report is not null").fetchone()[0]
        cutoff=datetime.now(timezone.utc).timestamp()*1000-86400000
        fills_day=db.execute("select count(*) from intents where json_extract(report,'$.entry_time_ms')>=?",(cutoff,)).fetchone()[0]
    return dict(asof=datetime.now(timezone.utc).isoformat(), hypothetical_by_source=origins,eligibility=dict(stages),
                sealed22=observed,first_seal_ms=first,quality=dict(quality),recent=recent[-10:][::-1],demo_states=states,
                confirmed_demo_closes=confirmed,confirmed_demo_entries_24h=fills_day)
