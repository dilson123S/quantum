import json
import sqlite3
from types import SimpleNamespace

from evolution24.live import initialize as memory
from .forward import limits,initialize,demo
from .candidates import review


def test_independent_books_and_restart(tmp_path):
    path=tmp_path/"sim.sqlite3"
    c=memory(path)
    initialize(c)
    with c:
        c.execute("insert into forward_orders(book,id,symbol,state,net,exit_ms) values('A','s','EURUSD','CLOSED',-10,3)")
        c.execute("insert into forward_marks values('A',1,120,110)")
    c.close()
    c=memory(path)
    assert limits(c,"A",100,4)[2:]==(90,90,120,100)
    assert limits(c,"D",100,4)[2:]==(100,100,100,100)
    assert review(c,4)==[]
    c.close()


def test_confirmed_deal_required_and_diagnosis_is_joined():
    db=sqlite3.connect(":memory:")
    db.row_factory=sqlite3.Row
    db.executescript("create table intents(attempted_ms int,report text);create table opportunities(id,origin,decision,decision_ms,ticket,features);create table outcomes(id,diagnostic);")
    meta=dict(initial=100,activated_ms=5)
    signal="demo:test:1"
    db.execute("insert into intents values(6,'{}')")
    assert demo(db,db,meta,None)[0]["admitted"]==0
    packet=dict(volume=.01,stop_loss=90.,take_profit=115.,risk=1.,margin=2.,requested_price=100.,side="BUY")
    report=dict(signal=signal,symbol="XAUUSD",entry_deals=[25],exit_deals=[26],entry_time_ms=7,
        volume=.01,state="CLOSED",attributed_net=-1.5,packet=packet,diagnostics=dict(realized_net=-1.5,executed_price=100.1))
    db.execute("insert into intents values(7,?)",(json.dumps(report),))
    db.execute("insert into opportunities values(?, 'demo','accepted',7,'{}','{}')",(signal,))
    db.execute("insert into outcomes values(?,'{}')",(signal,))
    mt=SimpleNamespace(ORDER_TYPE_BUY=0,ORDER_TYPE_SELL=1,order_calc_margin=lambda *args:2.,
        symbol_info=lambda symbol:SimpleNamespace(volume_min=.01,volume_max=10.,volume_step=.01),order_calc_profit=lambda *args:-.9)
    summary,keys=demo(db,db,meta,mt)
    assert keys=={signal} and summary["balance"]==98.5
    assert summary["first_fill"]["contract_valid"] and summary["first_fill"]["diagnosis"]=={}
