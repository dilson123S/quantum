import json
import sqlite3
from types import SimpleNamespace
import numpy as np
from . import entry_precision as ep

def test_level_test_requires_later_retest_and_postseal_quote(monkeypatch):
    import pandas as pd
    t=3000000
    rows=[dict(high=99.9,low=99.3,close=99.6),dict(high=100.1,low=99.4,close=99.75)]
    assert ep.broken_level(dict(support=100.,low=100.),-1) is None
    assert ep.broken_level(dict(support=100.,low=99.9),-1)==100.
    plan=dict(f=dict(symbol="SOLUSD",side=-1,ms=t),level_test=dict(level=100.,quote_window_ms=30000),expires=t+900000)
    book=dict(legs=dict(A=dict(status="filled",plan=dict(stop=102.,target=97.,entry=99.5))))
    spec=dict(point=.01,trade_contract_size=1,trade_tick_size=.01,trade_stops_level=1)
    for i,row in enumerate(rows,1):
        bar=t+i*300000;seal=bar+2300
        monkeypatch.setattr(ep,"bars",lambda *a:pd.DataFrame([row],index=[ep.dt(bar-300000)]))
        monkeypatch.setattr(ep,"now",lambda:seal)
        q=SimpleNamespace(time_msc=seal,bid=99.75,ask=99.8)
        ep.level_tick(plan,book,q,spec,seal)
        assert len(book["level_test"]["legs"])==i-1
        q.time_msc+=1
        ep.level_tick(plan,book,q,spec,q.time_msc)
        ep.level_tick(plan,book,q,spec,q.time_msc)
    assert set(book["level_test"]["legs"])=={"accept","retest"}
    assert len(book["level_test"]["signals"])==2

def test_only_first_live_close_gets_a_direct_quote(tmp_path,monkeypatch):
    db=sqlite3.connect(tmp_path/"trial.db");ep.setup(db)
    life=sqlite3.connect(":memory:");life.execute("create table decisions(ticket,origin,sealed,payload)")
    for origin,seal in [("reconstruction",50),("live_advisory",1000),("live_advisory",3000)]:
        life.execute("insert into decisions values(1,?,?,?)",(origin,seal,'{"advice":"CLOSE"}'))
    pos=SimpleNamespace(ticket=4,symbol="XRPUSD",swap=0.,volume=1.)
    q=SimpleNamespace(time_msc=1000,bid=.8,ask=.81)
    monkeypatch.setattr(ep.mt,"history_deals_get",lambda **kw:[SimpleNamespace(position_id=4)])
    monkeypatch.setattr(ep.mt,"symbol_info_tick",lambda sym:q); monkeypatch.setattr(ep,"now",lambda:4000)
    ep.first_close_quote(db,life,{4:pos},4000)
    assert not db.execute("select 1 from entry_checks").fetchone()
    q.time_msc=3999
    ep.first_close_quote(db,life,{4:pos},4000);ep.first_close_quote(db,life,{4:pos},4000)
    assert db.execute("select at,quote_ms from entry_checks").fetchall()==[(1000,3999)]

def test_daily_first_close_uses_executable_side_and_costs():
    from evolution23.periodic import level_and_close_report
    db=sqlite3.connect(":memory:");ep.setup(db)
    db.execute("create table cases(ticket,signal,state,details)")
    db.execute("create table experiences(id,outcome,origin,state,end_ms)")
    r=dict(entry_deals=[1],exit_deals=[2],entry_time_ms=50,exit_time_ms=3000,volume=2,
           packet=dict(side="SELL",contract=dict(trade_contract_size=1,point=.01)),
           diagnostics=dict(realized_net=-9,executed_price=100))
    db.execute("insert into experiences values('s',?,'mt5_demo_fill','CLOSED',3000)",(json.dumps(dict(broker_report=r)),))
    db.execute("insert into cases values(1,'s','CLOSED',?)",(json.dumps(dict(receipts=[
        dict(ticket=1,commission=-.5,fee=0),dict(ticket=2,commission=-.5,fee=0)])),))
    vals=dict(received=1500,volume=2,bid=100,ask=101,swap=-.25)
    db.execute("insert into entry_checks values('1',1000,'first_close_direct',1400,?)",(json.dumps(vals),))
    results={k:dict(net_usd=v,lots=int(v!=0)) for k,v in (("immediate",3),("accept",2),("retest",0))}
    body=dict(mature_ms=2000,level_test=dict(results=results))
    db.execute("insert into entry_trials values('x','SOLUSD',0,5,'{}',?,'mature')",(json.dumps(body),))
    output="".join(level_and_close_report(db,db,db,0,4000))
    assert "-9.00 | -3.25 | 5.75" in output and "accept | 1 | 1 | 2.00 | -1.00 | 1.00" in output
    assert "5.75 | 2.00 | -3.27 | 0.00 | 5.75" in output

def test_native_recovery_uses_only_closed_broker_bars():
    import pandas as pd
    idx=pd.date_range("2026-12-01",periods=150,freq="5min",tz="UTC")
    px=100+np.sin(np.arange(len(idx))*.22)
    raw=pd.DataFrame(dict(open=px,close=px,high=px+.2,low=px-.2,spread=2,tick_volume=3),index=idx)
    end=idx[-1]+pd.Timedelta(minutes=5)
    bound=int(end.timestamp()*1000)
    f=dict(minutes=15,side=-1,symbol="SOLUSD")
    truth=ep.assess(raw,f,bound,{})
    missing=raw.drop(idx[-23])
    assert truth and ep.assess(missing,f,bound,{},native_reader=None) is None
    native=ep.resample(raw,15)
    native.index-=pd.Timedelta(minutes=15)
    extra=native.iloc[[-1]].copy()
    extra.index=[end]
    extra["close"]=100000
    reader=lambda *args:pd.concat([native,extra])
    first=ep.assess(missing,f,bound,{},native_reader=reader)
    assert first==ep.assess(missing,f,bound,{},native_reader=reader)
    assert first["native_mt5_recovered_closes"] and first["structure"]==truth["structure"]
    assert ep.assess(raw.drop(idx[-1]),f,bound,{},native_reader=reader) is None

def test_funding_paired_deadline_and_unknown_costs():
    spec=dict(point=.01,trade_tick_size=.01,trade_stops_level=1,trade_contract_size=1)
    cutoff=1320*ep.M
    for start in (cutoff-10*ep.M,cutoff+ep.M):
        leg={}
        assert ep.fill_leg(leg,SimpleNamespace(time_msc=start,bid=100.,ask=100.1),spec,1,99.,102.,start-10,"original")
        record=dict(leg=leg,volume=.2,signal_expiry=start+3*ep.M,signal_ms=start-10,seal=start-10,estimated_debit=.30)
        ticks=np.array([(start+i*30000,100.-(.4 if i else 0),100.1-(.4 if i else 0)) for i in range(122)],
                       dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
        r=ep.funding_comparison(record,{}, {},spec,ticks,"test")["policies"]
        assert r["abstain"]["net"]==0 and r["structural"]["net"] is None
        if start<cutoff:
            assert r["after_reference_debit"]["net"]==0 and r["original"]["net"] is None
            assert abs(r["original"]["modeled_one_debit_usd"]-r["original"]["modeled_triple_debit_usd"]-.60)<1e-8
        else:
            assert r["after_reference_debit"]["net"]==r["original"]["net"]<r["better_price"]["net"]
            assert r["original"]["end"]==r["better_price"]["end"]==start+60*ep.M

def test_capture_price_after_thesis_seal_and_management_pair(tmp_path):
    c=sqlite3.connect(tmp_path/"capture.db");ep.setup(c)
    spec=dict(point=.01,trade_tick_size=.01,trade_stops_level=1,trade_contract_size=1,
              volume_min=.1,volume_max=1000.,volume_step=.1)
    first=SimpleNamespace(time_msc=1000,bid=100.,ask=100.1)
    a={};assert ep.fill_leg(a,first,spec,1,99.,102.,900,"original")
    cfg=dict(route="context_price",joint="immediate",rr=1.6,fraction=.12,ttl_ms=45000,
             budget=10.,source=None,phase="retroceso",label="capped_bracket_20m")
    plan=dict(capture=cfg,f=dict(symbol="SOLUSD",arm="SOLUSD/pullback/M5",minutes=5,ms=0,vol=1.,strategy="pullback"),
              expires=60000,horizon=5000)
    native=dict(bar=0,seal=1100,structure=dict(failed_break=False),invalidation=99.,obstacle=104.)
    body=dict(legs=dict(A=a,B=dict(status="no_entry"),D={},F={}),native=native,
              capture=dict(legs={},votes=[],bid_offset=0.,basis_ms=1000))
    tick=SimpleNamespace(time_msc=1100,bid=99.6,ask=99.7)
    ep.capture_tick(c,"s",plan,body,spec,tick,1101)
    assert body["capture"]["legs"]["fixed_price"]["status"]=="waiting"
    tick.time_msc=1200;ep.capture_tick(c,"s",plan,body,spec,tick,1201)
    capture=body["capture"];assert capture["legs"]["D"]["ms"]==1200
    ticks=np.array([(1000,100.,100.1),(1200,99.6,99.7),(1900,101.2,101.3),(2000,101.4,101.5),
                    (2200,101.3,101.4),(2400,100.5,100.6),(5000,100.,100.1)],
                   dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    capture["votes"]=[dict(bar=1500,seal=2000,action="PROTECT",mark=101.4,stop=100.9,
                           partial=0.,invalid=False,reversal=False,atr=.8)]
    ep.capture_outcome(plan,body,spec,ticks)
    pairs=capture["results"];assert pairs["B"]["entered"] and pairs["E"]["net_r"]==pairs["A"]["net_r"]
    assert pairs["F"]["end"]==2400 and pairs["F"]["net_r"]>0>pairs["E"]["net_r"]
    assert ep.capture_summary([body])[-1]["converted"]==1
    assert json.loads(c.execute("select body from entry_checks where at=1101").fetchone()[0])["fixed_price"]==["post_seal"]
    c.close()

def test_capture_review_keeps_horizons_separate_and_blocks_overlaps(tmp_path):
    c=sqlite3.connect(tmp_path/"review.db");ep.setup(c)
    p=dict(f=dict(strategy="pullback",arm="SOLUSD/pullback/M5"),frame=dict(regime="normal"),
           capture=dict(scope="capture/test",phase="retroceso",label="capped_bracket_20m"))
    legs={k:dict(entered=True,net_r=.2,reason="TP") for k in "ABCDEF"}
    for i in range(60):
        for j in range(2):
            b=dict(mature_ms=i*100+90,capture=dict(results=legs))
            c.execute("insert into entry_trials values(?,?,?,?,?,?,'mature')",(f"{i}/{j}","SOLUSD",i*100,i*100+j,json.dumps(p),json.dumps(b)))
    ep.capture_review(c,5900);assert not c.execute("select * from entry_reviews").fetchall()
    ep.capture_review(c,6100);ep.capture_review(c,6200)
    rows=c.execute("select n,fit from entry_reviews").fetchall()
    assert len(rows)==1 and rows[0][0]==60 and not json.loads(rows[0][1])["authorize_orders"]
    c.close()

def test_crypto_capture_registers_once_and_indexes_mature_episode(tmp_path,monkeypatch):
    from evolution26.observer import dbopen
    from evolution26.market_intelligence import setup as market_setup
    from evolution23 import experience
    db=dbopen(tmp_path/"shadow.db");ep.setup(db);market_setup(db)
    t=300000;arm="SOLUSD/expansion/M5";i=arm+"/"+str(t)
    f=dict(symbol="SOLUSD",arm=arm,market="crypto",ms=t,side=1,dist=1.,atr=.4,minutes=5,strategy="expansion",vol=1.)
    probe=dict(structure=dict(previous_close=100.),confirmations=dict(no_failed_break=True,aligned_BTC=True,
        positive_momentum=True),specialized=dict(retest_level=100.),measurements=dict(target_room_r=2.,spread_stop=.1))
    orig=dict(id=i,arm=arm,side=1,dist=1.,quote=100.1)
    ctx=dict(regime="normal",phase_metrics=dict(phase="inicio",momentum_atr=1.2,acceleration_atr=1.,
        persistence=.8,depth_atr=.3,atr=.4,volatility_atr=.5))
    group=dict(original=i,candidates=[orig],context=ctx,selection=i,phase_trial=dict(D=dict(id=i,target="2")))
    db.execute("insert into signals(id,symbol,market,arm,ms,seal,features,vote,reason) values(?,?,?,?,?,?,?,?,?)",
        (i,"SOLUSD","crypto",arm,t,t+100,ep.encode(f),ep.encode(dict(shadow_confirmations=probe)),"natural"))
    db.execute("insert into market_frames values(?,?,?)",(t,t+50,ep.encode(dict(equity=10000.,instruments={"SOLUSD":ctx}))))
    stamp=[t+300];monkeypatch.setattr(ep,"now",lambda:stamp[0])
    ep.register(db,t,group);ep.register(db,t,group)
    q=SimpleNamespace(time_msc=t+1900,bid=100.,ask=100.1)
    monkeypatch.setattr(ep.mt,"symbol_info_tick",lambda _:q)
    fake=np.array([(t+1900,100.,100.1),(t+4000,102.5,102.6)],dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    monkeypatch.setattr(ep.mt,"copy_ticks_range",lambda *a:fake)
    monkeypatch.setattr(ep,"bars",lambda *a:None)
    monkeypatch.setattr(ep,"assess",lambda *a:dict(bar=t,confirmed=False,invalidation=99.,level=None,
        structure=dict(trend=1,failed_break=False,break_side=0),persistence=.75,atr=.5,obstacle=104.))
    s=dict(point=.01,trade_tick_size=.01,trade_stops_level=1,trade_contract_size=1,volume_min=.1,volume_step=.1,volume_max=100)
    stamp[0]=t+2000;ep.advance(db,{"SOLUSD":s},stamp[0])
    db.commit();db.close();db=dbopen(tmp_path/"shadow.db")
    p,b=map(json.loads,db.execute("select plan,body from entry_trials").fetchone())
    assert p["capture"]["route"]=="immediate" and b["capture"]["legs"]["E"]["ms"]==q.time_msc
    # Simulate verified observer continuity until the entry window expired.
    b["last"]=p["expires"];db.execute("update entry_trials set body=?",(ep.encode(b),))
    stamp[0]=p["horizon"]+ep.M+1;ep.advance(db,{"SOLUSD":s},stamp[0])
    state,data=db.execute("select state,body from entry_trials").fetchone()
    assert state=="mature" and json.loads(data)["capture"]["results"]["E"]["reason"]=="TP"
    mem=sqlite3.connect(tmp_path/"memory.db");experience.initialize(mem)
    # Use the same indexing path as the Experience Engine on the isolated observer database.
    db.commit()
    experience.index_entry_trials(mem,db,stamp[0]);experience.index_entry_trials(mem,db,stamp[0])
    copied=mem.execute("select state,body from entry_precision_memory").fetchall()
    assert len(copied)==1 and copied[0]==(state,data)
    mem.close();db.close()

def test_seal_geometry_and_net():
    s=dict(point=.01,trade_tick_size=.01,trade_stops_level=1,trade_contract_size=1)
    q=SimpleNamespace(time_msc=1000,bid=100.,ask=100.1)
    leg={}
    assert not ep.fill_leg(leg,q,s,1,99.,102.,1000,"E")
    assert not ep.fill_leg(leg,q,s,1,101.,102.,999,"E")
    assert ep.fill_leg(leg,q,s,1,99.,102.,999,"E")
    ticks=np.array([(1000,100.04,100.06),(2000,101.,101.02),(3000,102.1,102.12)],
                   dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    y=ep.value(leg,ticks,s,3000)
    assert y["reason"]=="TP" and 0<y["net_r"]<2 and y["cost_r"]>0
    assert ep.value(leg,ticks[1:],s,3000) is None


def test_post_seal_quote_deadlines_and_frozen_bracket(tmp_path):
    db=sqlite3.connect(tmp_path/"windows.db");ep.setup(db)
    bar=600000
    seal=bar+5491
    first=bar-300000+6226
    ref=dict(entry=100.,stop=99.,target=102.,side=1,unit=1.02)
    plan=dict(expires=bar+180000,f=dict(symbol="SOLUSD",minutes=5,ms=300000))
    obs=dict(seal=seal,bar_ms=bar,intact=True,favorable=True,support=98.9)
    native=dict(seal=bar+1000,bar=bar,invalidation=98.9,obstacle=103.,persistence=.75,
                structure=dict(trend=1,failed_break=False))
    spec=dict(trade_contract_size=1,point=.001,trade_stops_level=1,trade_tick_size=.001)
    def run(delay,bid=99.78,ask=99.98,alter=None):
        b=dict(legs={"A":dict(plan=ref,ms=first)},legacy=obs,native=dict(native))
        if alter:b["native"].update(alter)
        for ms in (seal,seal+delay):
            tick=SimpleNamespace(time_msc=ms,bid=bid,ask=ask)
            ep.timing_check(db,"event",b,plan,spec,tick,ms)
        return b["timing"]["legs"]
    legs=run(8923)
    assert legs["original"]["status"]=="expired" and legs["15s"]["latency_ms"]==8923
    assert legs["60s"]["plan"]["stop"]==99 and legs["adaptive"]["status"]=="filled"
    # Spread exceeds 10% of stop distance yet executable net room remains sufficient.
    assert legs["15s"]["ms"]>seal
    assert run(15001)["15s"]["status"]=="expired" and run(15001)["30s"]["status"]=="filled"
    assert run(30001)["30s"]["status"]=="expired" and run(30001)["60s"]["status"]=="filled"
    assert run(60001)["60s"]["status"]=="expired" and run(60001)["adaptive"]["status"]=="filled"
    assert run(8923,ask=100.5)["60s"]["status"]=="waiting"
    assert run(8923,alter={"obstacle":100.15})["30s"]["status"]=="waiting"
    assert run(8923,alter={"persistence":.25})["adaptive"]["status"]=="thesis_expired"
    assert run(8923,alter={"invalidation":99.9})["15s"]["status"]=="waiting"


def test_coverage_links_idempotent_and_predeployment_excluded(tmp_path,monkeypatch):
    from . import feed
    from .observer import dbopen
    path=tmp_path/"evolution/results";path.mkdir(parents=True)
    with sqlite3.connect(path/"memory.sqlite3") as mem:
        mem.execute("create table opportunities(id,symbol,reason,ticket,features,decision_ms,origin,decision)")
        for key,stamp in (("prior",50),("later",105)):
            mem.execute("insert into opportunities values(?,?,?,?,?,?,?,?)",(key,"SOLUSD","minimum_lot",
                json.dumps({"source_id":"source"}),"{}",stamp,"demo","rejected"))
    monkeypatch.setattr(feed,"ROOT",tmp_path)
    db=dbopen(tmp_path/"lab.db");ep.setup(db)
    db.execute("update rejection_epochs set at=100 where name='coverage'")
    db.execute("insert into signals(id,symbol,market,ms,seal,features,state,reason) values(?,?,?,?,?,?,?,?)",
        ("source","SOLUSD","crypto",100,102,json.dumps(dict(side=1.,minutes=5)),"REJECTED","financing_window"))
    ep.link_rejections(db,110);ep.link_rejections(db,120)
    assert tuple(db.execute("select count(*),count(distinct episode),count(distinct signal_id) from rejection_links").fetchone())==(2,1,1)
    assert db.execute("select count(*) from rejection_links where key='prior'").fetchone()[0]==0
    from command_center.lifecycle import execution_precision
    assert execution_precision(db)["Cobertura única entre fuentes"][0]["episodios"]==1
    from evolution23 import experience
    mem=sqlite3.connect(":memory:");experience.initialize(mem)
    db.execute("update signals set arm='SOLUSD/pullback/M5',vote=?",(json.dumps(dict(expected_r=-.1,version="test")),))
    db.execute("""insert into smart_paths(id,policy,entry_ms,end_ms,net_unit,risk_unit,state)
        values('source','REJECTED_TIME60',108,200,2,4,'TP')""")
    experience.rejection_memory(mem,db,220);experience.rejection_memory(mem,db,230)
    assert tuple(mem.execute("select count(*),source,origin,eligible,json_extract(outcome,'$.target') from experiences").fetchone())==(
        1,"rejection_reference","prospective_hypothetical",1,"TIME60")
    mem.close()
    db.close()

def test_review_purges_overlaps_and_deduplicates(tmp_path):
    c=sqlite3.connect(tmp_path/"trial.db");ep.setup(c)
    for n in range(60):
        legs={k:dict(status="filled" if k!="H" else "no_entry",result=dict(net_r=1 if k=="E" else 0,cost_r=.01)) for k in ep.POLICIES}
        c.execute("insert into entry_trials values(?,?,?,?,?,?,'mature')",(str(n),"SOLUSD",100*n,100*n+1,json.dumps(dict(scope="test")),json.dumps(dict(mature_ms=100*n+150,legs=legs))))
    ep.review(c,6050);assert not c.execute("select * from entry_reviews").fetchall()
    ep.review(c,6051);ep.review(c,6052)
    fit=json.loads(c.execute("select fit from entry_reviews").fetchone()[0])
    assert fit["policy"]=="E" and fit["train"]==44 and not fit["authorize_orders"]
    c.commit();c.close()
    with sqlite3.connect(tmp_path/"trial.db") as c:assert c.execute("select count(*) from entry_reviews").fetchone()[0]==1


def test_rejected_financing_uses_presealed_stop_and_separate_goals(tmp_path,monkeypatch):
    from .observer import dbopen
    db=dbopen(tmp_path/"funding.db");ep.setup(db)
    f=dict(symbol="SOLUSD",market="crypto",arm="SOLUSD/expansion/M5",minutes=5,side=1,dist=1.)
    db.execute("insert into signals(id,features) values(?,?)",("event",json.dumps(f)))
    quote=SimpleNamespace(time_msc=1234,bid=99.8,ask=99.9)
    monkeypatch.setattr(ep.mt,"symbol_info_tick",lambda _:quote)
    spec=dict(trade_contract_size=1,point=.01,trade_tick_size=.01,trade_stops_level=1)
    b=dict(arm=f["arm"],symbol="SOLUSD",signal_expiry=2000,volume=.1,estimated_debit=None,
           pricing_version=2,frozen_bracket=dict(stop=99.,target=102.),leg=dict(status="waiting"))
    db.execute("insert into financing_trials values(?,?,'waiting',?)",("event",1000,json.dumps(b)))
    ep.financing_follow(db,{"SOLUSD":spec},1240);ep.financing_follow(db,{"SOLUSD":spec},1250)
    assert [tuple(r) for r in db.execute("select policy,sl,tp,entry_ms from smart_paths order by policy")]==[
        ("REJECTED_BRACKET",99.,102.,1234),("REJECTED_TIME60",99.,102.,1234)]
    assert db.execute("select state from financing_trials").fetchone()[0]=="open"
    db.close()


def test_observer_cycle_persists_and_matures(tmp_path,monkeypatch):
    # Synthetic quotes and temporary DB only. No broker transport.
    from .market_intelligence import setup as init_market
    c=sqlite3.connect(tmp_path/"pipeline.db");ep.setup(c);init_market(c)
    c.execute("create table signals(id,symbol,ms,reason,arm,features,vote,seal)")
    ident="X/pullback/M5/300000";t=300000
    f=dict(arm="X/pullback/M5",symbol="X",minutes=5,side=1,dist=1,strategy="pullback")
    v=dict(shadow_confirmations=dict(structure=dict(previous_close=99),specialized=dict(retest_level=100)))
    c.execute("insert into signals values(?,?,?,?,?,?,?,?)",(ident,"X",t,"natural",f["arm"],json.dumps(f),json.dumps(v),t+1))
    plan=dict(original=ident,candidates=[dict(id=ident,arm=f["arm"])],context=dict(regime="normal"))
    clock=[t+100]
    monkeypatch.setattr(ep,"now",lambda:clock[0])
    ep.register(c,t,plan);ep.register(c,t,plan)
    q=SimpleNamespace(time_msc=t+500,bid=100.,ask=100.1)
    monkeypatch.setattr(ep.mt,"symbol_info_tick",lambda s:q)
    monkeypatch.setattr(ep,"bars",lambda *a:None)
    monkeypatch.setattr(ep,"assess",lambda raw,f,bar,frame:dict(bar=bar,confirmed=False,invalidation=None,level=None,
        structure=dict(trend=0,failed_break=False,break_side=0),persistence=0,atr=1,obstacle=None))
    s=dict(point=.01,trade_tick_size=.01,trade_stops_level=1,trade_contract_size=1)
    ep.advance(c,{"X":s},t+600);c.commit();c.close()
    c=sqlite3.connect(tmp_path/"pipeline.db")
    body=json.loads(c.execute("select body from entry_trials").fetchone()[0])
    body["legacy"]=dict(seal=t+300001,intact=True,favorable=False,improving=False)
    c.execute("update entry_trials set body=?",(json.dumps(body),))
    legs=body["legs"]
    assert legs["A"]["ms"]>legs["A"]["seal"] and len(legs)==8
    # Persist polling through the entry window with unchanged price.
    for elapsed in range(30000,1200000,30000):
        clock[0]=q.time_msc=t+elapsed
        ep.advance(c,{"X":s},t+elapsed)
    ticks=np.array([(t+500+j*30000,100.+min(j*.2,3),100.1+min(j*.2,3)) for j in range(43)],
                    dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    monkeypatch.setattr(ep.mt,"copy_ticks_range",lambda *args:ticks)
    ep.advance(c,{"X":s},t+1300000)
    state,body=c.execute("select state,body from entry_trials").fetchone()
    assert state=="mature" and json.loads(body)["legs"]["H"]["result"]["net_r"]==0
