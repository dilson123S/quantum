"""Offline checks against archived 1.1 truth and the deployed 1.2 shadow artifact."""
import json
import sqlite3
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from .models12 import ARCHIVE,OUT,context_series,load,predict,review,vector


def main():
    meta=json.loads((OUT/"registry.json").read_text())
    model=load(meta["historical_seed"],OUT)
    with sqlite3.connect((ARCHIVE/"strategy_memory.sqlite3").resolve().as_uri()+"?mode=ro",uri=True) as c:
        native=pd.read_sql_query("""SELECT symbol,strategy,minutes,regime,signal_ms,exit_ms,r,
              expected_r,advice FROM shadow_experiences WHERE strategy='momentum' AND minutes=15
              ORDER BY signal_ms,symbol""",c)
    results=context_series(native,native)
    assert np.allclose([x["expected_net_r"] for x in results],native.expected_r,atol=1e-12)
    assert [x["recommendation"] for x in results]==native.advice.tolist()
    r=dict(symbol="US SP 500",strategy="momentum",minutes=15,regime="up/high/normal",
           signal_ms=model["last_exit"]+100,side=1,quality=.5,h1_direction=1,h4_direction=1,regime_transition=False)
    f=predict(r,r["signal_ms"])
    assert f==predict(dict(r,net=1e12,r=-4,mfe_r=999,exit_price=1e9),r["signal_ms"])
    try:
        predict(r,r["signal_ms"]-1)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted future observation")
    signal=r["signal_ms"]
    closure=dict(r=.5,net=.5,gross=.6,risk=1,mfe_r=.7)
    def sample(origin,when):
        return ("fixture",origin,r["symbol"],r["strategy"],15,signal,signal,json.dumps(r),
                signal+1,when,json.dumps(closure),json.dumps(f))
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)
        (out/"registry.json").write_text(json.dumps(meta))
        (out/(meta["historical_seed"]+".joblib")).write_bytes((OUT/(meta["historical_seed"]+".joblib")).read_bytes())
        reviewed=review([sample("demo",signal+5),sample("historical",signal+5),
                         sample("hypothetical",signal+10),sample("hypothetical",signal+6)],signal+10,out=out)
        assert reviewed["mature_hypothetical"]==1 and len(reviewed["prospective_by_version"])==1
        samples=[]
        for i in range(60):
            t=signal+1000*i
            feats=dict(r,signal_ms=t)
            outcome=dict(closure,r=.5 if i%2 else -.4,net=.5 if i%2 else -.4)
            samples.append((str(i),"hypothetical",r["symbol"],r["strategy"],15,t,t,json.dumps(feats),
                            t+1,t+500,json.dumps(outcome),None))
        stop=t+501
        assert review(samples[:59],stop,out=out)["status"]=="awaiting_60_mature_and_30_new"
        refreshed=review(samples,stop,out=out)
        assert refreshed["status"]=="new_shadow_challenger"
        updated=json.loads((out/"registry.json").read_text())
        assert updated["champion"]=="contextual_v11" and updated["authority"]=="shadow_only"
        assert updated["version_history"][-1]["training_origins"]["hypothetical"]==60
        assert review(samples,stop,out=out)["new_since_fit"]==0
    print(json.dumps(dict(checks=["outcome-field invariance","future bar veto","origin separation","strict maturity",
                               "1.1 timestamp-by-timestamp parity","59/60 update boundary","retained champion","review idempotence"],matched_v11=len(native))))


if __name__=="__main__":
    main()
