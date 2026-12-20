"""Guard against label leakage, impossible orders and silent probability/ledger drift."""
import json
import numpy as np
import pandas as pd
import pytest
from .models import OUT, can_half, encode, load_model, predict_entry, predict_exit
from .trajectories import IDS


def test_inputs_have_no_outcomes():
    f = dict(arm="B1-NE/60",symbol="USDJPY",regime="range",quality=.4,session="Tokyo",side=1)
    contaminated = dict(f,net=12000.,future_price=52.,mfe_r=8.,exit_ms=1,exit_reason="TP",hold=4.,
                         entry_action="ACCEPT",baseline_result="win",progress_r=.5)
    assert encode(f,"entry")==encode(contaminated,"entry")
    assert encode(contaminated,"exit")==encode(dict(contaminated,net=-987.,future_price=-5.,exit_reason="SL"),"exit")


def test_partial_lot_geometry():
    assert can_half(.2,.1,.1)
    assert not can_half(.1,.1,.1)
    assert not can_half(.3,.1,.1)
    assert not can_half(None,.1,.1)


@pytest.fixture(scope="module")
def evidence():
    return (pd.read_csv(OUT/"entry_walk.csv"),pd.read_pickle(OUT/"exit_walk.pkl"),
            json.loads((OUT/"training_status.json").read_text(encoding="utf8")))


def test_groups_and_temporal_purge(evidence):
    e,x,status = evidence
    assert not e.duplicated(IDS+["cost"]).any()
    assert not x.duplicated(IDS+["cost","decision_ms"]).any()
    assert (e[e.eligible].training_cutoff_ms < e[e.eligible].signal_ms).all()
    assert (x[x.eligible].training_cutoff_ms < x[x.eligible].decision_ms).all()
    assert all(f["latest_entry_label"]<f["test_start_ms"] and f["latest_exit_label"]<f["test_start_ms"]
               for f in status["folds"][1:])
    assert len(e[e.cost==1])==status["entry_n"]==744
    assert e.query("fold==0").action.eq("IMMEDIATE").all()
    assert x.query("fold==0").action.eq("HOLD").all()
    assert all((v<=1+1e-10).all() for v in [
        (e.stop_probability+e.target_probability).dropna(),
        (x.continuation_probability+x.retracement_probability).dropna()])


def test_live_rejects_training_period_or_future_data():
    m = load_model()
    cutoff = m["entry"]["cutoff"]
    f = dict(signal_ms=cutoff, arm="B1-NE/60",symbol="USDJPY",quality=.5,
             session="Tokyo",regime="rango",side=1)
    assert not predict_entry(f,m)["eligible"]
    f["signal_ms"] += 10000
    assert predict_entry(f,m)["eligible"]
    assert not predict_entry(dict(f,bar_close_ms=f["signal_ms"]+1),m)["eligible"]
    assert not predict_exit(f,m)["eligible"]


def test_path_economics_and_terminal_precedence(evidence):
    _,x,_=evidence
    for s in x.itertuples():
        hold=s.paths["HOLD"]
        assert s.decision_ms < hold["exit_ms"]
        assert s.paths["CLOSE"]["exit_ms"]==s.decision_ms
        for k,p in s.paths.items():
            assert p["net"] == pytest.approx(p["gross"]-p["spread"]-p["slip"]-p["fee"]+p["swap"],abs=1.e-6)
            assert s.decision_ms<=p["exit_ms"]<=hold["exit_ms"]
        assert s.paths["CLOSE_PARTIAL"]["net"]==pytest.approx((hold["net"]+s.paths["CLOSE"]["net"])/2)
        assert s.action in s.paths and s.action_no_partial in s.paths
        assert s.action_no_partial != "CLOSE_PARTIAL"


def test_reports_keep_same_opportunity_and_future_partition(evidence):
    e,x,_=evidence
    cases=[json.loads(v) for v in (OUT/"diagnoses.jsonl").read_text(encoding="utf8").splitlines()]
    reports=[json.loads(v) for v in (OUT/"historical_forecasts.jsonl").read_text(encoding="utf8").splitlines()]
    key=lambda d:tuple(d[k] for k in IDS)
    assert {key(c) for c in cases}=={key(r) for r in reports}==set(e[IDS].itertuples(index=False,name=None))
    assert sum(len(r["exit"]) for r in reports)==len(x[x.cost==1])
    for case in cases:
        assert case["bar_close_ms"]<=case["signal_ms"]<=case["facts"]["fill_ms"]
        curve=case["trajectory"]
        assert curve[0]["ms"]==case["facts"]["fill_ms"] and curve[-1]["ms"]==case["facts"]["exit_ms"]
        assert np.all(np.diff([p["ms"] for p in curve])>0)
        assert all(p["remaining_price_risk_r"]>=0 for p in curve)
