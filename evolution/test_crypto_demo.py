import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
import pytest
from evolution import crypto_demo as cd, demo_live
from evolution.memory import connect
from evolution26.observer import dbopen

def test_new_natural_only_and_idempotent(tmp_path,monkeypatch):
    arm="ETHUSD/pullback/M15";bound=900000;source=tmp_path/"source.db"
    monkeypatch.setattr(cd,"now_ms",lambda:bound+500)
    monkeypatch.setattr(cd,"authority",lambda *a:dict(login="test",candidate="evolution-b1-ne-v1"))
    calls=[]
    def fake(**kw):
        calls.append(kw)
        return dict(state="ACKNOWLEDGED")
    monkeypatch.setattr(cd,"submit_demo",lambda *a,**kw:fake(**kw))
    with closing(dbopen(source)) as src,closing(demo_live.open_live(tmp_path/"live.db")) as live,closing(connect(tmp_path/"mem.db")) as mem:
        with src:
            src.execute("insert into signals(id,market,symbol,arm,ms,seal,features,vote,reason) values(?,?,?,?,?,?,?,?,?)",
                ("opp","crypto","ETHUSD",arm,bound,bound+10,json.dumps(dict(side=1,arm=arm,ms=bound,dist=2)),json.dumps(dict(action="WAIT")),"natural"))
        with live:
            live.executemany("insert into controls values(?,?)",[("crypto_since_ETHUSD",str(bound+1)),("crypto_demo_ETHUSD","test")])
        assert cd.poll(mem,live,None,None,source)["ETHUSD"]=="waiting"
        with live:live.execute("update controls set value=? where key='crypto_since_ETHUSD'",(str(bound-1),))
        assert cd.poll(mem,live,None,None,source)["ETHUSD"]=="ACKNOWLEDGED"
        assert cd.poll(mem,live,None,None,source)["ETHUSD"]=="processed"
        assert len(calls)==1 and calls[0]["candidate"]==arm
        assert json.loads(mem.execute("select prediction from opportunities").fetchone()[0])["action"]=="WAIT"

def test_minimum_never_forced():
    snap=dict(contract=dict(trade_contract_size=1,volume_min=500,volume_step=100,volume_max=10000),quote=dict(ask=.8,bid=.799))
    with pytest.raises(ValueError,match="minimum_lot_exceeds_budget"):
        cd.size_crypto(None,snap,"BUY",.78,.84,.001,4)

@pytest.mark.parametrize("with_pullback,expected",[(True,"pullback/M15"),(False,"expansion/M5")])
def test_expansion_scope_and_priority(tmp_path,monkeypatch,with_pullback,expected):
    bound=900000
    symbol="ETHUSD"
    source=tmp_path/"events.db"
    calls=[]
    monkeypatch.setattr(cd,"now_ms",lambda:bound+100)
    monkeypatch.setattr(cd,"authority",lambda *a:dict(candidate="evolution-b1-ne-v1",login="test"))
    def submit(*args,**kwargs):
        calls.append(kwargs["candidate"])
        return {"state":"ACKNOWLEDGED"}
    monkeypatch.setattr(cd,"submit_demo",submit)
    with closing(dbopen(source)) as src,closing(demo_live.open_live(tmp_path/"live.db")) as ledger,closing(connect(tmp_path/"mem.db")) as memory:
        for name in (["expansion/M5","pullback/M15"] if with_pullback else ["expansion/M5"]):
            arm=symbol+"/"+name
            with src:
                src.execute("insert into signals(id,market,symbol,arm,ms,seal,features,vote,reason) values(?,?,?,?,?,?,?,?,?)",
                    (arm,"crypto",symbol,arm,bound,bound+1,json.dumps(dict(side=1,arm=arm,ms=bound,dist=1)),"{}","natural"))
        with ledger:
            ledger.executemany("insert into controls values(?,?)",[("crypto_demo_ETHUSD","test"),("crypto_since_ETHUSD","1"),("crypto_catalog_since",str(bound+1))])
        assert cd.poll(memory,ledger,None,None,source)[symbol]=="waiting"
        with ledger:ledger.execute("update controls set value=? where key='crypto_catalog_since'",(str(bound-1),))
        assert cd.poll(memory,ledger,None,None,source)[symbol]=="ACKNOWLEDGED"
        assert cd.poll(memory,ledger,None,None,source)[symbol]=="processed"
        assert calls==[symbol+"/"+expected]
