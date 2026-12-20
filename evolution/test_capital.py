import json
import sqlite3
import pytest
from types import SimpleNamespace
from evolution import capital,demo_live
from evolution25.capital_books import admit,initial,schema,tick

def test_lazy_expiry_new_reader(tmp_path):
    import sys,subprocess
    path=tmp_path/"reserve.db"
    writer="""from evolution.demo_live import open_live
from pathlib import Path
import sys
db=open_live(Path(sys.argv[1]))
db.execute("insert into plans values('gold-D:1','XAUUSD',50,?)",('{"expires_ms":20,"risk":50}',))
db.commit()
db.close()"""
    reader="""from evolution.capital import held_gold
import sqlite3,sys
db=sqlite3.connect(sys.argv[1])
assert held_gold(db,19)[0]['risk']==50 and not held_gold(db,20)
assert db.execute('select count(*) from plans').fetchone()[0]==1"""
    for code in (writer,reader):
        subprocess.run([sys.executable,"-B","-c",code,str(path)],check=True)


def test_concurrent_reservations_and_orphan():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from threading import Barrier
    from evolution.demo_test import SafetyTests
    f=SafetyTests()
    f.setUp()
    try:
        f.arm_fixture()
        with f.db:
            f.db.execute("insert into controls values(?,?)",(capital.PROFILE,'{"since_ms":1}'))
            f.db.execute("insert into controls values('gold_d_shared_reserve','123')")
        kw={k:v for k,v in f.kw.items() if k in ("side","sl","tp","cost_per_lot","read_clock")}
        bar=f.kw["bar_close_ms"]
        kw["seal_ms"]=bar+100
        f.mt.order_calc_profit=lambda action,symbol,volume,start,end:(end-start)*volume*10
        f.mt.positions=[SimpleNamespace(ticket=789,magic=12345,symbol="EURUSD")]
        for submit in (lambda:demo_live.reserve_gold_plan(f.db,f.mt,bar_close_ms=bar,**kw),
                       lambda:demo_live.submit_demo(f.db,f.mt,**f.kw)):
            with pytest.raises(ValueError,match="ticket=789"):
                submit()
        f.mt.positions=[]
        barrier=Barrier(2)
        def attempt(i):
            with closing(demo_live.open_live(f.path)) as db:
                barrier.wait(timeout=10)
                try:
                    demo_live.reserve_gold_plan(db,f.mt,bar_close_ms=bar+i,**kw)
                    return "held"
                except ValueError as error:
                    return str(error)
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(attempt,[0,1]))==["existing_symbol_plan","held"]
        assert not f.mt.sent
    finally:
        f.doCleanups()


def test_two_symbols_compete_for_last_daily_capacity():
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from datetime import UTC,datetime
    from threading import Barrier
    from evolution.demo_test import SafetyTests
    f=SafetyTests()
    f.setUp()
    try:
        f.arm_fixture()
        with f.db:
            f.db.execute("insert into controls values(?,?)",(capital.PROFILE,'{"since_ms":1}'))
            f.db.execute("insert into controls values('gold_d_shared_reserve','123')")
            # 10,000 - 10,415 * .96 = 1.60. Minimum risk per packet = 1.20.
            f.db.execute("insert into equity values(?,10415,10415)",(datetime.now(UTC).date().isoformat(),))
        f.mt.order_calc_profit=lambda action,symbol,v,start,end:(end-start)*v*5
        barrier=Barrier(2)
        def attempt(symbol):
            with closing(demo_live.open_live(f.path)) as db:
                barrier.wait(timeout=10)
                try:
                    if symbol=="XAUUSD":
                        kw={k:v for k,v in f.kw.items() if k not in ("candidate","signal","symbol")}
                        demo_live.reserve_gold_plan(db,f.mt,**kw,seal_ms=kw["bar_close_ms"]+1)
                    else:
                        receipt=demo_live.submit_demo(db,f.mt,**(f.kw|{"symbol":symbol}))
                        assert receipt["state"]=="ACKNOWLEDGED"
                    return "held"
                except ValueError as exc:
                    return str(exc)
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(attempt,["XAGUSD","XAUUSD"]))
        assert result.count("held")==1 and set(result)<={"held","minimum_lot_exceeds_budget","outstanding_or_conflicting_intent"}, result
        assert sum(f.db.execute("select (select count(*) from intents),(select count(*) from plans)").fetchone())==1
    finally:
        f.doCleanups()

def test_d_market_handoff_and_legacy_transport(monkeypatch):
    from evolution.demo_test import SafetyTests
    from execution.mt5_connector import MT5Connector
    from execution import mt5_connector
    mt5=SimpleNamespace(TRADE_ACTION_DEAL=1,TRADE_ACTION_PENDING=5,TRADE_ACTION_SLTP=6)
    monkeypatch.setattr(mt5_connector,"mt5",mt5)
    f=SafetyTests()
    f.setUp()
    try:
        f.arm_fixture()
        bar=1797015600000
        monkeypatch.setattr(demo_live.time,"time_ns",lambda:(bar+1000)*1000000)
        mt=f.mt
        mt.TIMEFRAME_H1=1
        mt.copy_rates_from_pos=lambda *args:[{"time":bar//1000-3600}]
        setup=SimpleNamespace(signal=SimpleNamespace(symbol="XAUUSD",timeframe="H1",
            direction=SimpleNamespace(value="SELL"),signal_id="natural"),volume=.12,is_pending=False)
        with f.db:
            f.db.execute("insert into controls values('gold_d_shared_reserve','123')")
        for _ in range(2):
            demo_live.queue_gold_market(mt,setup,102,95,f.path)
        calls=[]
        monkeypatch.setattr(demo_live,"reserve_gold_plan",lambda db,mt,**kw:calls.append(kw))
        with sqlite3.connect(":memory:") as memory:
            memory.executescript("""create table opportunities(id,origin,symbol,ticket);
                create table outcomes(id,details);
                insert into opportunities values(1,'historical','XAUUSD','{"volume":1}');
                insert into outcomes values(1,'{"fee":7,"slip":-1,"swap":-1}');""")
            demo_live.poll_gold_reservations(f.db,memory,mt,None)
        assert len(calls)==1 and calls[0]["cost_per_lot"]==9 and calls[0]["max_volume"]==.12
        assert calls[0]["bar_close_ms"]==bar and calls[0]["seal_ms"]==bar+1000
        connector=object.__new__(MT5Connector)
        connector.mock_mode=False
        for action in (mt5.TRADE_ACTION_DEAL,mt5.TRADE_ACTION_PENDING):
            request=dict(action=action,magic=capital.GOLD_MAGIC,symbol="XAUUSD")
            assert connector.send_order(request).retcode==10013
            assert connector.execute_with_retry(request).retcode==10013
            assert not connector._unreserved_gold_entry(dict(request,position=999))
        assert not mt.sent
    finally:
        f.doCleanups()


def test_gold_reservation_and_broker_lifecycle():
    from evolution.demo_test import SafetyTests
    from evolution import demo
    from datetime import UTC, datetime
    f=SafetyTests()
    f.setUp()
    try:
        f.arm_fixture()
        db,mt=f.db,f.mt
        kw={k:v for k,v in f.kw.items() if k in ("bar_close_ms","side","sl","tp","cost_per_lot","read_clock")}
        kw["seal_ms"]=kw["bar_close_ms"]+1
        with pytest.raises(ValueError,match="not_enabled"):
            demo_live.reserve_gold_plan(db,mt,**kw)
        with db:
            db.execute("insert into controls values(?,?)",(capital.PROFILE,'{"since_ms":1}'))
            db.execute("insert into controls values('gold_d_shared_reserve','123')")
        p=demo_live.reserve_gold_plan(db,mt,**kw)
        assert 0<p["risk"]<=50 and not mt.sent
        with pytest.raises(ValueError,match="duplicate_signal"):
            demo_live.reserve_gold_plan(db,mt,**kw)
        assert not capital.held_gold(db,p["expires_ms"])
        day=datetime.now(UTC).date().isoformat()
        def allocation(reports):
            held=capital.held_gold(db,mt.tick.time_msc)
            return capital.risk_limit(db,mt,"XAGUSD",reports,10000,day,(10000,10000,10000),held=held)[1]
        a=allocation([])
        assert a["aggregate_before"]==a["family_before"]==p["risk"] and a["margin_held"]==p["margin"]
        order=SimpleNamespace(ticket=15,magic=capital.GOLD_MAGIC,symbol="XAUUSD",comment=p["token"],
            type=0,time_setup_msc=p["reserved_ms"]+1,volume_initial=p["volume"],sl=p["stop_loss"],tp=p["take_profit"])
        mt.orders_get=lambda: (order,)
        pending=demo_live.reconcile_demo(db,mt)
        assert pending[0]["state"]=="ACKNOWLEDGED" and pending[0]["gold_accounting"]
        assert allocation(pending)["aggregate_before"]==p["risk"]
        mt.orders_get=lambda: ()
        mt.orders=[order]
        mt.positions=[SimpleNamespace(ticket=22,identifier=22,magic=capital.GOLD_MAGIC,symbol="XAUUSD",
            sl=order.sl,tp=order.tp,type=0,volume=p["volume"],price_current=101,profit=0,swap=0)]
        def deal(ticket,entry,profit):
            return SimpleNamespace(ticket=ticket,position_id=22,symbol="XAUUSD",order=15 if not entry else 16,
                magic=capital.GOLD_MAGIC,entry=entry,price=101,volume=p["volume"],profit=profit,
                swap=0,fee=0,commission=0,reason=4,comment=p["token"],time_msc=mt.tick.time_msc+ticket)
        mt.deals=[deal(71,0,0)]
        mt.deals[0].volume=mt.positions[0].volume=p["volume"]/2
        mt.orders_get=lambda: (order,)
        partial=demo_live.reconcile_demo(db,mt)
        assert partial[0]["remaining_volume"]==p["volume"]/2
        assert allocation(partial)["aggregate_before"]==p["risk"]
        mt.orders_get=lambda: ()
        mt.deals.append(deal(73,0,0))
        mt.deals[-1].volume=p["volume"]/2
        mt.positions[0].volume=p["volume"]
        opened=demo_live.reconcile_demo(db,mt)
        assert opened[0]["state"]=="OPEN" and allocation(opened)["aggregate_before"]==p["risk"]
        mt.positions[0].sl=90
        bad=demo_live.reconcile_demo(db,mt)
        with pytest.raises(ValueError,match="unresolved"):
            allocation(bad)
        mt.positions=[]
        mt.deals.append(deal(72,1,-12))
        closed=demo_live.reconcile_demo(db,mt)
        assert allocation(closed)["aggregate_before"]==0 and allocation(closed)["losing_streak"]==1
        mt.positions=[SimpleNamespace(ticket=999,symbol="XAUUSD",magic=capital.GOLD_MAGIC)]
        with pytest.raises(ValueError,match="unpriced.*999"):
            allocation(closed)
        assert not mt.sent and demo.MAGIC!=capital.GOLD_MAGIC
    finally:
        f.doCleanups()

def test_crypto_budget_uses_the_smaller_equity_and_preserves_loss_reduction():
    mt = SimpleNamespace(positions_get=lambda: (), orders_get=lambda: ())
    with sqlite3.connect(":memory:") as db:
        db.execute("create table equity(day text, opening real, peak real)")
        db.execute("insert into equity values('today',10000,10000)")
        for symbol, expected in (("BTCUSD",4), ("ETHUSD",4), ("XRPUSD",4), ("SOLUSD",4), ("EURUSD",40)):
            loss = dict(state="CLOSED", exit_time_ms=123, diagnostics={"realized_net":-1})
            for reports, factor in (([],1), ([loss,loss],.75)):
                budget, allocation = capital.risk_limit(db,mt,symbol,reports,10000,"today",(8000,8000,8000))
                assert budget == pytest.approx(expected*factor)
                assert allocation["rate"] == pytest.approx(expected/8000)

def test_projected_limits_and_deleveraging():
    assert [capital.available(10000,10000,10000,0,0,s) for s in range(5)]==[50,50,37.5,25,12.5]
    assert capital.available(10000,10000,10000,299,100,0)==1
    assert capital.available(10000,10000,10000,149,149,0)==1
    for args in [(9400,9400,10000,0,0,0),(9600,10000,9600,0,0,0),(10000,10000,10000,150,150,0)]:
        with pytest.raises(ValueError):capital.available(*args)

def test_activated_submission_reconciles_and_cannot_repeat():
    from evolution.demo_test import SafetyTests
    fixture=SafetyTests()
    fixture.setUp()
    try:
        fixture.arm_fixture()
        db,mt=fixture.db,fixture.mt
        mt.order_calc_profit=lambda action,symbol,v,a,b:v*(b-a)*10*(1 if action==mt.ORDER_TYPE_BUY else -1)
        with db:db.execute("insert into controls values(?,?)",(capital.PROFILE,'{"since_ms":1}'))
        receipt=demo_live.submit_demo(db,mt,**fixture.kw)
        assert receipt["state"]=="ACKNOWLEDGED" and 25<receipt["packet"]["risk"]<=50
        assert demo_live.reconcile_demo(db,mt)[0]["state"]=="OPEN"
        with pytest.raises(ValueError,match="duplicate"):demo_live.submit_demo(db,mt,**fixture.kw)
        assert len(mt.sent)==1 and db.execute("select count(*) from capital_candidates").fetchone()[0]==1
    finally:fixture.doCleanups()

def test_virtual_paths_and_realized_costs():
    db=sqlite3.connect(":memory:");schema(db)
    b={k:initial(10000.) for k in "ABCDEF"};paths={}
    p=dict(symbol="BTCUSD",unit=11.,cost=1.,margin_unit=5.,margin_free=10000.,scale=1.,side=1,
           entry=100.,stop=90.,target=122.,target_net=21.,spread=.1,contract=dict(volume_min=.01,volume_max=100.,volume_step=.01))
    r=dict(signal="first",arm="BTCUSD/pullback/M15",seal_ms=100,plan=json.dumps(p))
    admit(db,b,paths,r)
    admit(db,b,paths,dict(r,signal="duplicate-opportunity",seal_ms=101))
    assert db.execute("select count(*) from trades where reason='symbol_occupied'").fetchone()[0]==6
    tick(db,b,paths,"BTCUSD",200,125.,125.1)
    assert b["B"]["closed"]==1 and b["B"]["balance"]==pytest.approx(10000+4.54*24)
    tick(db,b,paths,"BTCUSD",300,145.,145.1)
    assert not paths and db.execute("select count(*) from profit_targets").fetchone()[0]==12

def test_cross_market_concentration_uses_only_closed_hours(monkeypatch):
    bound=3600*100
    a={bound-3600*n:n/10000 for n in range(1,49)}
    monkeypatch.setattr(capital,"closed_returns",lambda mt,s,t:a if s=="XAUUSD" else {k:-v for k,v in a.items()})
    assert capital.correlated(None,"EURUSD","XAUUSD",bound)
    monkeypatch.setattr(capital,"closed_returns",lambda *args:{})
    assert capital.correlated(None,"EURUSD","XAUUSD",bound)
