import json
import numpy as np
import pandas as pd
from .data import OUT,PAIR
from .specialists import trigger
from .shadow import includes
def test_wait_executes_only_after_trigger():
    t=np.array([1,2,2,3,4]);mid=np.array([100,100.2,100.21,100.22,100.23])
    assert trigger(t,mid-.01,mid+.01,dict(side=1,dist=1),"CONFIRM")==3
    assert trigger(t[:3],mid[:3]-.01,mid[:3]+.01,dict(side=1,dist=1),"CONFIRM") is None
def test_portfolio_membership():
    assert includes("B+Ambos","USDJPY","traditional")
    assert includes("B+SOLUSD","SOLUSD","original")
    assert not includes("B+SOLUSD","XRPUSD","original")
    assert not includes("B+SOLUSD","SOLUSD","AI")
    assert not includes("SOLUSD original","SOLUSD","AI")
def test_frozen_individual_ledger():
    d=pd.read_csv(OUT/"casebook.csv")
    assert d.groupby("symbol").net.apply(lambda s:int((s<0).sum())).to_dict()=={"SOLUSD":28,"XRPUSD":21}
    assert (d["ms"]<d["fill"]).all() and (d["fill"]<d["end"]).all()
    assert not d.duplicated(["symbol","ms"]).any()
def test_models_precede_deployment():
    m=json.loads((OUT/"live_models.json").read_text())
    h=json.loads((OUT/"heartbeat.json").read_text())
    assert all(m[s]["cut"]<h["start_ms"] for s in PAIR)
def test_zero_quotas_and_capital_identity():
    t=pd.read_csv(OUT/"portfolios.csv")
    assert len(t)==4*4*2*3*2*6
    assert (t.trades>=t.wins+t.losses).all()
    assert np.allclose(t.return_pct,t.net/t.capital*100)
    assert (t.max_exposure_pct<=.750001).all()
