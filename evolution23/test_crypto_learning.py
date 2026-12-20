import json
import sqlite3
from .experience import initialize
from .crypto_learning import classify, review, HOUR

def test_target_and_gap():
    db=sqlite3.connect(":memory:")
    initialize(db)
    row=dict(strategy="arm",symbol="ETHUSD",decision_ms=30)
    f=dict(arm="arm",ms=10)
    ticket=dict(signal_ms=10,source_seal=20)
    b=dict(state="CLOSED",entry_deals=[1],exit_deals=[2],entry_time_ms=40,exit_time_ms=50,
           candidate="arm",symbol="ETHUSD",packet=dict(risk=2),diagnostics=dict(realized_net=-2))
    def classify_one():
        return classify(db,row,f,dict(version="original",expected_r=-.2),ticket,b,2*HOUR)
    assert classify_one()[0] and classify_one()[2]["observed_net_r"]==-1
    b.update(exit_reasons=[0],sampled_mfe_usd=3.,sampled_mae_usd=1.)
    b["packet"].update(side="SELL",requested_price=100.)
    b["diagnostics"]["executed_price"]=99.5
    allowed,reason,label=classify_one()
    assert not allowed and reason=="manual_intervention"
    assert "forecast_error_r" not in label and label["entry_slippage_adverse_price"]==.5
    assert label["trajectory_ticket"]==1 and label["sampled_mfe_usd"]==3.
    b["exit_reasons"]=[3]
    b["exit_time_ms"]=HOUR+200
    assert classify_one()[1]=="after_management_horizon"
    db.execute("insert into crypto_host_gaps values(100,?, 'eventlog')",(2*HOUR,))
    assert classify_one()[1]=="host_offline_at_horizon"
    db.execute("update crypto_host_gaps set start_ms=?",(HOUR+60,))
    assert classify_one()[1]=="late_close_with_host_gap"
    row["decision_ms"]=41
    assert classify_one()[1]=="unverified_crypto_provenance"
    b["exit_deals"]=[]
    assert not classify_one()[0]

def test_temporal_review_threshold_and_replay():
    db=sqlite3.connect(":memory:")
    initialize(db)
    for n in range(90):
        db.execute("""insert into experiences(source,id,origin,strategy,state,eligible,reason,sealed_ms,end_ms,prediction,outcome)
         values('evolution',?,'mt5_demo_fill','arm','CLOSED',1,'eligible_crypto_demo_calibration',?,?,?,?)""",
         (str(n),10*n+1,10*n+2,json.dumps(dict(expected_r=.2)),json.dumps(dict(net=1,risk=2))))
        review(db,10000)
        assert db.execute("select count(*) from crypto_demo_reviews").fetchone()[0]==(int(n>=59)+int(n>=89))
    review(db,10000)
    x=json.loads(db.execute("select payload from crypto_demo_reviews where n=60").fetchone()[0])
    assert x["holdout"]==15 and x["authority"]=="consultative" and x["challenger_mae_r"]<1e-10

def test_polled_exit_is_independent_of_profit_and_requires_evidence():
    db=sqlite3.connect(":memory:")
    initialize(db)
    row=dict(strategy="arm",symbol="SOLUSD",decision_ms=30)
    ticket=dict(signal_ms=10,source_seal=20)
    horizon=40+HOUR
    timing=dict(basis="time_limit",worker_ms=35,request_ms=horizon+2652)
    broker=dict(state="CLOSED",entry_deals=[1],exit_deals=[2],entry_time_ms=40,
                candidate="arm",symbol="SOLUSD",packet=dict(risk=2),close_state="ACKNOWLEDGED",exit_reasons=[3])
    def eligible():
        return classify(db,row,dict(arm="arm",ms=10),dict(version="frozen",expected_r=.1),
                        ticket,broker,2*HOUR,timing)[0]
    for net in (-2,0,2):
        broker["diagnostics"]=dict(realized_net=net)
        for delay in (2652,4999,5000,5001):
            broker["exit_time_ms"]=horizon+delay
            assert eligible()==(delay<=5000)
    broker["exit_time_ms"]=horizon+3000
    for key,value in (("basis","emergency"),("worker_ms",horizon+1),("request_ms",horizon-1)):
        previous=timing[key]
        timing[key]=value
        assert not eligible()
        timing[key]=previous
    db.execute("insert into crypto_host_gaps values(?,?,?)",(horizon-100,horizon+100,"outage"))
    assert not eligible()

def test_closed_session_requires_matching_symbol_time_and_quote_failure():
    from datetime import datetime
    from evolution.market_status import quote_diagnostic,stale_status
    def ms(date):return int(datetime.fromisoformat(date+"+00:00").timestamp()*1000)
    friday=ms("2026-12-04T21:55")
    sunday=ms("2026-12-06T22:10")
    assert stale_status("EURUSD",friday-1)=="stale_quote_session_unverified"
    assert stale_status("EURUSD",friday)=="market_closed_weekend"
    assert stale_status("USDJPY",sunday-1)=="market_closed_weekend"
    assert stale_status("USDJPY",sunday)=="stale_quote_session_unverified"
    assert stale_status("XAUUSD",sunday)=="market_closed_weekend"
    assert stale_status("SOLUSD",sunday)=="stale_quote"
    assert quote_diagnostic("EURUSD","EURUSD/future_quote/market_ms=1",friday) is None
    fixture={"symbols":{"EURUSD":{"confirmed_dated_intervals":[dict(start_ms=10,end_ms=20,status="closed",source="fixture")]}}}
    assert stale_status("EURUSD",15,fixture)=="market_closed_holiday"
    assert stale_status("EURUSD",20,fixture)=="stale_quote"
