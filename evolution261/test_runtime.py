from contextlib import closing
from types import SimpleNamespace
import shutil
import sqlite3
import pytest
from . import shadow as s
from .data import frame
from evolution26.router import events

def test_pipeline(tmp_path,monkeypatch):
    original=s.OUT
    monkeypatch.setattr(s,"OUT",tmp_path)
    monkeypatch.setattr(s,"OLD",tmp_path)
    shutil.copy2(original/"live_models.json",tmp_path)
    sym="SOLUSD"
    raw=frame(sym).iloc[:2600];btc=frame("BTCUSD").reindex(raw.index)
    ev=events(raw,sym,btc)
    hit=ev[(ev.arm=="SOLUSD/pullback/M15") & ((ev.ms%86400000)<17*3600000)].iloc[-1]
    ms=int(hit.ms);clock=[ms+2000]
    monkeypatch.setattr(s,"now",lambda:clock[0])
    monkeypatch.setattr(s,"PAIR",(sym,))
    monkeypatch.setattr(s,"bars",lambda name,tf,lo,hi:(raw if name==sym else btc).loc[lo:hi])
    q=SimpleNamespace(time_msc=ms+1000,bid=100.,ask=100.01)
    monkeypatch.setattr(s.parent,"tick",lambda sym:q)
    spec=s.SPEC[sym]
    def tape(sym,lo,hi,flag):
        times=s.np.array([ms+3000,ms+4000,ms+60000,ms+3604000])
        return s.np.array([(t,100.,100.01) for t in times if lo.timestamp()*1000<=t<=hi.timestamp()*1000],dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    mock=SimpleNamespace(TIMEFRAME_M5=5,COPY_TICKS_ALL=0,ORDER_TYPE_BUY=0,ORDER_TYPE_SELL=1,symbol_info_tick=lambda name:q,symbol_info=lambda name:SimpleNamespace(_asdict=lambda:spec),copy_ticks_range=tape,order_calc_margin=lambda *a:1.,order_calc_profit=lambda side,symbol,lot,entry,stop:-abs(entry-stop)*lot*spec["trade_contract_size"])
    monkeypatch.setattr(s,"mt",mock)
    with closing(s.parent.dbopen(tmp_path/"shadow.sqlite3")) as producer,closing(s.db()) as c:
        with c:
            for book in s.BOOKS:c.execute("insert into account values(?,?,?,?,?,?,?)",(book,8000,8000,ms//86400000,8000,0,0))
            s.evaluate_closed(c)
        assert c.execute("select technical from evaluations").fetchone()[0]==1
        features=c.execute("select features from source").fetchone()[0]
        with producer:producer.execute("insert into signals(id,arm,features) values(?,?,?)",("external",hit.arm,features))
        with pytest.raises(RuntimeError),c:
            s.register(c);raise RuntimeError("interruption")
        with c:s.register(c);s.register(c)
        assert c.execute("select count(*) from source").fetchone()[0]==1
        clock[0]=ms+7000
        with c:s.advance(c)
        assert c.execute("select count(*) from signals where state='OPEN' and entry_ms>seal").fetchone()[0]>0
    with closing(s.db()) as c:
        clock[0]=ms+67*60000
        with c:s.register(c);s.advance(c);s.advance(c);s.evaluate_closed(c)
        assert c.execute("select count(*) from source where complete=1").fetchone()[0]==1
        assert c.execute("select count(*) from diagnostics where eligible=1").fetchone()[0]>0
        assert c.execute("select count(*) from evaluations where technical=0 and state='CLOSED_M15'").fetchone()[0]>0
        row=c.execute("select * from source where complete=1").fetchone()
        for n in range(1,90):
            shift=n*86400000
            c.execute("insert into source values(?,?,?,?,?,?,?,?)",(str(n),sym,ms+shift,row["seal"]+shift,features,row["x"],1,row["paths"]))
            s.review(c)
        assert [r[0] for r in c.execute("select n from reviews order by n")]==[60,90]
def test_late_and_out_of_order(tmp_path,monkeypatch):
    monkeypatch.setattr(s,"OUT",tmp_path);monkeypatch.setattr(s,"OLD",tmp_path)
    monkeypatch.setattr(s,"now",lambda:10_000_000)
    with closing(s.db()) as c,closing(s.parent.dbopen(tmp_path/"shadow.sqlite3")) as producer:
        for seq,ms in ((1,900000),(2,1)):
            f=dict(symbol="SOLUSD",arm="SOLUSD/pullback/M15",ms=ms,vol=1,side=1,eff=.5,z=.2,weekend=True,spread_points=1,dist=1)
            with producer:producer.execute("insert into signals(id,seal,arm,features) values(?,?,?,?)",(str(seq),ms,f["arm"],s.serial(f)))
            with c:s.register(c)
        assert c.execute("select count(*) from source where complete=-1").fetchone()[0]==2
        assert c.execute("select count(*) from signals").fetchone()[0]==0
        assert c.execute("select last_seal from event_cursor").fetchone()[0]==2
from types import SimpleNamespace
from . import pilot_preview as pilot

def test_disabled_sol_preview(monkeypatch):
    contract=s.SPEC["SOLUSD"].copy()
    contract.update(trade_mode=4,name="SOLUSD")
    info=SimpleNamespace(**contract,_asdict=lambda:contract)
    terminal=SimpleNamespace(account_info=lambda:SimpleNamespace(server="Deriv-Demo",trade_mode=0),ACCOUNT_TRADE_MODE_DEMO=0,SYMBOL_TRADE_MODE_FULL=4,ORDER_TYPE_BUY=0,ORDER_TYPE_SELL=1,symbol_info=lambda symbol:info,symbol_info_tick=lambda symbol:SimpleNamespace(bid=56,ask=56.1,time_msc=1000),order_calc_profit=lambda side,symbol,v,p,stop:(stop-p)*v,order_calc_margin=lambda *args:1.)
    monkeypatch.setattr(pilot,"mt",terminal);monkeypatch.setattr(pilot,"now",lambda:1200)
    f=dict(arm="SOLUSD/pullback/M15",symbol="SOLUSD",ms=1000,side=1,dist=1.)
    preview=pilot.preview(f,7980.61,7980.61,7980.61,0,0,0,False,7980.61)
    assert not preview["enabled"] and 0<preview["risk"]<=7980.61*.0005
    assert preview["stop"]<preview["target"]
