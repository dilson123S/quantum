"""Regression checks for the ticket-bound demo pilot, using isolated ledgers."""
import json
import sqlite3
from types import SimpleNamespace as NS

import numpy as np
import pytest
from evolution import bracket_pilot as pilot, demo_live as live
from evolution import demo_test
from evolution23 import crypto_learning as learn, lifecycle as life
from evolution23.experience import initialize


class Contract:
    SYMBOL_SWAP_MODE_DISABLED=0
    SYMBOL_SWAP_MODE_INTEREST_CURRENT=5

    def symbol_info(self,symbol):
        return NS(currency_profit="USD",currency_margin="USD",swap_mode=5,swap_long=-16.2,
                  swap_short=-16.2,trade_contract_size=1)


def test_epoch_policy_financing_and_legacy():
    mt=Contract()
    db=sqlite3.connect(":memory:")
    db.execute("create table controls(key primary key,value)")
    db.execute("insert into controls values(?,100)",(pilot.FLAG,))
    assert not pilot.terms(db,mt,pilot.ARM,99,"BUY",55,60)
    assert not pilot.terms(db,mt,"SOLUSD/pullback/M30",100,"BUY",55,60)
    p=pilot.terms(db,mt,pilot.ARM,100,"BUY",55,60)
    assert p["carry_reserve_unit"]==pytest.approx(.243)
    row=dict(candidate=pilot.ARM,state="OPEN",symbol="SOLUSD",remaining_volume=2,open_swap=0,
             packet=dict(p,side="BUY",stop_loss=55,take_profit=60),entry_time_ms=100)
    assert pilot.close_basis(row,4000000,False,mt) is None
    assert pilot.close_basis(row,4000000,True,mt)=="emergency"
    assert pilot.close_basis(dict(row,state="PROTECTION_MISMATCH"),4000000,False,mt)=="protection_mismatch"
    assert pilot.close_basis(dict(row,open_swap=-.4),4000000,False,mt)=="funding_budget"
    assert pilot.close_basis(dict(row,packet={}),4000000,False,mt)=="time_limit"
    spec=mt.symbol_info("SOLUSD");spec.currency_profit="EUR"
    with pytest.raises(ValueError):pilot.funding_unit(mt,spec,"BUY",60)


def test_restart_and_external_manual_close(monkeypatch):
    fixture=demo_test.SafetyTests();fixture.setUp()
    try:
        fixture.arm_fixture()
        db,mt=fixture.db,fixture.mt
        live.submit_demo(db,mt,**fixture.kw)
        p=json.loads(db.execute("select packet from intents").fetchone()[0])
        p.update(exit_policy=pilot.POLICY,carry_reserve_unit=5,symbol="SOLUSD")
        with db:db.execute("update intents set candidate=?,symbol='SOLUSD',packet=?",(pilot.ARM,json.dumps(p)))
        for item in mt.positions+mt.orders+mt.deals:item.symbol="SOLUSD"
        mt.deals[0].time_msc-=3700000
        spec=mt.symbol_info("SOLUSD")
        spec.__dict__.update(Contract().symbol_info("SOLUSD").__dict__)
        monkeypatch.setattr(mt,"symbol_info",lambda s:spec)
        mt.SYMBOL_SWAP_MODE_DISABLED=0;mt.SYMBOL_SWAP_MODE_INTEREST_CURRENT=5
        db.close();fixture.db=db=live.open_live(fixture.path)
        assert live.service_demo(db,mt)[0]["state"]=="OPEN" and len(mt.sent)==1
        deal=vars(mt.deals[0]).copy()
        deal.update(entry=1,reason=1,magic=0,ticket=9876,order=676,profit=3,commission=-.1,
                    time_msc=mt.tick.time_msc,comment="mobile")
        mt.positions.clear();mt.deals.append(NS(**deal))
        for _ in range(2):
            r=live.service_demo(db,mt)[0]
            assert r["state"]=="CLOSED" and r["exit_deals"]==[9876] and r["close_basis"]=="manual"
            assert r["remaining_volume"]==0 and r["diagnostics"]["realized_net"]==pytest.approx(2.7)
        assert len(mt.sent)==1 and db.execute("select count(*) from intents").fetchone()[0]==1
    finally:fixture.doCleanups()


def test_bracket_label_manual_and_distinct_training_cohorts():
    db=sqlite3.connect(":memory:");initialize(db)
    row=dict(strategy=pilot.ARM,symbol="SOLUSD",decision_ms=30)
    b=dict(state="CLOSED",entry_deals=[1],exit_deals=[2],entry_time_ms=40,exit_time_ms=learn.HOUR+5000,
           candidate=pilot.ARM,symbol="SOLUSD",packet=dict(risk=2,exit_policy=pilot.POLICY),diagnostics=dict(realized_net=2))
    for reason in [0,1,2,3,4,5]:
        b["exit_reasons"]=[reason]
        ok,tag,label=learn.classify(db,row,dict(arm=pilot.ARM,ms=10),dict(version="v1",expected_r=.1),
                          dict(signal_ms=10,source_seal=20),b,2*learn.HOUR)
        assert ok==(reason in (4,5))
        if reason<=2:assert tag=="manual_intervention"
    for k in range(120):
        tag="eligible_crypto_bracket_calibration" if k%2 else "eligible_crypto_demo_calibration"
        db.execute("""insert into experiences(source,id,origin,strategy,state,eligible,reason,sealed_ms,end_ms,prediction,outcome)
            values('evolution',?,'mt5_demo_fill',?,'CLOSED',1,?,?,?,?,'{"net":1,"risk":1}')""",
            (str(k),pilot.ARM,tag,k*3+1,k*3+2,'{"expected_r":0.2}'))
        learn.review(db,1000)
        if k<118:assert not db.execute("select 1 from crypto_demo_reviews").fetchone()
    assert db.execute("select count(distinct arm) from crypto_demo_reviews").fetchone()==(2,)


def test_manual_follow_through_uses_independent_tick_path(monkeypatch):
    db=sqlite3.connect(":memory:");mt=Contract();mt.COPY_TICKS_ALL=0
    e=43200000
    ticks=np.array([(e+1000,9.9,10.),(e+4000,11.,11.1)],dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    mt.copy_ticks_range=lambda *args:ticks
    monkeypatch.setattr(life,"mt",mt)
    r=dict(state="CLOSED",entry_time_ms=e,entry_deals=[22],exit_reasons=[1],volume=1,symbol="SOLUSD",
           diagnostics=dict(realized_net=.3,executed_price=10),packet=dict(side="BUY",stop_loss=9,take_profit=11))
    for at in (e+3500,e+7000,e+12000):life.extended_path(db,r,at)
    state,payload=db.execute("select state,payload from bracket_paths").fetchone()
    result=json.loads(payload)
    assert state=="TP" and result["manual"] and result["demo_net"]==.3
    assert result["modeled_net"]>.3 and result["exit_ms"]==e+4000

def test_confirmations_use_only_closed_bars_and_never_send():
    import pandas as pd
    from evolution26.confirmations import evaluate
    index=pd.date_range("2026-12-01",periods=70,freq="5min",tz="UTC")
    px=100+np.sin(np.arange(70)/3)+np.arange(70)*.1
    raw=pd.DataFrame(dict(open=px,close=px,high=px+.2,low=px-.2,spread=1,tick_volume=10),index=index)
    at=index[60]
    f=dict(ms=int(at.timestamp()*1000),minutes=5,side=1,context=1,symbol="SOLUSD",
           strategy="pullback",dist=2.,atr=1.,spread_points=1.,vol=1)
    before=evaluate(f,raw,raw,None,.01)
    raw.loc[at:,"close"]=5000
    after=evaluate(f,raw,raw,None,.01)
    assert before==after and before["authority"]=="shadow_only"
    assert before["measurements"]["order_book_depth"] is None
    assert before["confirmations"]["relative_alignment"] is None
