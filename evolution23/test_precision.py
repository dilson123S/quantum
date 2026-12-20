import json
import sqlite3
from types import SimpleNamespace as NS
import numpy as np
import pytest
import pandas as pd
from evolution import bracket_pilot as pilot
from evolution26.pricing import mark_target,target_plans
from evolution26.confirmations import evaluate
from evolution23.test_mastery import Contract
from evolution.demo_live import CRYPTO

@pytest.mark.parametrize("arm",sorted(CRYPTO))
def test_policy_epoch_is_per_specialist_and_survives_db_reopen(arm,tmp_path):
    path=tmp_path/"controls.db"
    with sqlite3.connect(path) as db:
        db.execute("create table controls(key primary key,value)")
        db.execute("insert into controls values(?,100)",(pilot.flag_for(arm),))
    with sqlite3.connect(path) as db:
        p=pilot.terms(db,Contract(),arm,100,"BUY",55,60)
        assert p["exit_policy"]==(pilot.POLICY if arm==pilot.ARM else pilot.EXPANDED)
        assert not pilot.terms(db,Contract(),arm,99,"BUY",55,60)
        other=next(k for k in CRYPTO if k!=arm)
        assert not pilot.terms(db,Contract(),other,101,"BUY",55,60)
    row=dict(candidate=arm,symbol=CRYPTO[arm],state="OPEN",entry_time_ms=100,
             open_swap=0,remaining_volume=2,packet=dict(p,side="BUY",stop_loss=55,take_profit=60))
    assert pilot.close_basis(row,4000000,False,Contract()) is None
    assert pilot.close_basis(dict(row,packet={}),4000000,False,Contract())=="time_limit"

@pytest.mark.parametrize("strategy",["pullback","expansion","breakout","mean_reversion","relative_strength"])
def test_sealed_families_and_spread_stages(strategy):
    idx=pd.date_range("2026-01-01",periods=72,freq="5min",tz="UTC")
    px=100+np.sin(np.arange(72)/4)
    bars=pd.DataFrame(dict(open=px,high=px+1,low=px-1,close=px,spread=1,tick_volume=30),index=idx)
    ms=int(idx[-1].timestamp()*1000)
    f=dict(ms=ms,minutes=5,side=1,context=1,symbol="SOLUSD",strategy=strategy,dist=5.01,atr=3,vol=1,spread_points=1)
    def check(q):return evaluate(f,bars,bars,{"quotes":{"SOLUSD":q}},.01)
    assert check({})["confirmations"]["spread_below_tenth_stop"] is None
    assert check(dict(ms=ms,spread=.01))["confirmations"]["spread_below_tenth_stop"] is None
    quote=dict(ms=ms,bid=99.5,ask=100.,spread=.5,tick_size=.01)
    v=check(quote)
    assert v["specialized"] and v["confirmations"]["spread_below_tenth_stop"]
    assert check(dict(quote,bid=99.4,spread=.6))["confirmations"]["spread_below_tenth_stop"] is False
    assert check(dict(quote,ms=ms-45000))["confirmations"]["spread_below_tenth_stop"] is None

@pytest.mark.parametrize("side",[1,-1])
def test_structural_room_grid_same_quote_and_permanent_levels(side):
    spec=dict(trade_tick_size=.01,trade_stops_level=2,point=.01,trade_contract_size=1)
    st=dict(support=90,resistance=110,pivot_low=99,pivot_high=101,prior_levels=[])
    p=dict(entry=100,stop=100-side*2,target=100+side*3.2,fee=.1)
    paths=target_plans(dict(side=side,atr=1,strategy="pullback"),dict(structure=st,specialized={}),p,99.95,100.05,spec)
    assert all(v[2]=="OPEN" for v in paths.values())
    st["prior_levels"]=[100+side*.1]
    assert target_plans(dict(side=side,atr=1,strategy="pullback"),dict(structure=st),p,99.95,100.05,spec)["STRUCT_2R"][2]=="insufficient_structural_room"
    dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")]
    row=dict(side=side,entry_ms=1000,entry=100,sl=p["stop"],tp=p["target"],fee=.1,cursor=1000,last_tick=1000)
    final=104 if side==1 else 96
    ticks=np.array([(1200,100.,100.1),(2000,final,final+.1)],dtype=dtype)
    assert mark_target(row,ticks,3000,spec)[2:4]==("TP",2000)
    assert mark_target(row,ticks[:0],65000,spec)[2:] == ("tick_gap",None,None)


def test_spread_wait_is_bounded_recoverable_and_never_chases(tmp_path, monkeypatch):
    from evolution26 import observer as obs
    from contextlib import closing
    s=dict(point=.01,trade_tick_size=.01,trade_stops_level=1,trade_contract_size=1)
    with closing(obs.dbopen(tmp_path/"s.db")) as c:
        for key in ("normal","chase","gap","expired"):
            c.execute("""insert into smart_paths(id,policy,arm,symbol,state,entry_ms,entry,cursor,last_tick,
                initial_price,skip_after,side,tp,sl,spread_cap,size) values(?,'WAIT_SPREAD','a',?,'WAIT',1000,
                100,1000,1000,100,31000,1,104,98,.12,1)""",(key,key))
        c.commit()
    with closing(obs.dbopen(tmp_path/"s.db")) as c:
        monkeypatch.setattr(obs,"tick",lambda symbol:NS(ask=100.2 if symbol=="chase" else 99.95,
                    bid=100.1 if symbol=="chase" else 99.90,time_msc=1500))
        obs.wait_spreads(c,{"normal":s,"chase":s},1600)
        state=dict(c.execute("select id,state from smart_paths"))
        assert state["normal"]=="OPEN" and state["chase"]=="WAIT"
        c.execute("update smart_paths set last_tick=29000 where id='expired'")
        obs.wait_spreads(c,{},31001)
        assert dict(c.execute("select id,state from smart_paths"))==dict(normal="OPEN",chase="observation_gap",gap="observation_gap",expired="expired")
        assert c.execute("select net_unit from smart_paths where id='expired'").fetchone()[0]==0


def test_excursions_across_restart_and_rank():
    from evolution26.pricing import mark_target
    from evolution26.market_intelligence import rank_simultaneous
    row=dict(last_tick=1000,cursor=1000,entry_ms=1000,entry=100,side=1,sl=98,tp=106,fee=.2)
    s=dict(point=.01,trade_contract_size=1)
    x=dict(mfe=0.,mae=0.,retracement=0.)
    typ=[("time_msc","i8"),("bid","f8"),("ask","f8")]
    first=np.array([(1100,99,99.1),(1500,104,104.1)],dtype=typ)
    second=np.array([(1900,101.,101.1),(2200,106,106.1)],dtype=typ)
    u=mark_target(row,first,1600,s,x);assert u[2]=="OPEN"
    row.update(cursor=u[0],last_tick=u[1])
    u=mark_target(row,second,2300,s,x)
    assert u[2]=="TP" and u[4]==pytest.approx(5.8) and x==dict(mfe=6.,mae=-1.,retracement=3.)
    group={k:dict(symbol=k,side=1,factors=dict(x=n)) for k,n in (("A",2),("B",1),("C",None))}
    frame=dict(correlations={k:{j:.6 for j in group} for k in group})
    ranks=rank_simultaneous(group,frame)
    assert ranks[0]["precision_rank"]>ranks[1]["precision_rank"] and ranks[2]["precision_rank"] is None


def test_quote_archive_same_timestamp_separate_from_lag(tmp_path,monkeypatch):
    from evolution26 import observer as obs
    from evolution import demo_live
    from contextlib import closing
    ledger=tmp_path/"live.db"
    with closing(demo_live.open_live(ledger)):pass
    monkeypatch.setattr(demo_live,"LIVE_DB",ledger)
    ticks=np.array([(1000,99.,100.)],dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    monkeypatch.setattr(obs.mt,"copy_ticks_range",lambda *args:ticks)
    with closing(obs.dbopen(tmp_path/"s.db")) as c:
        for phase,ask,stamp in (("seal",100.,1000),("detect",100.1,1000),("send",100.,1001)):
            obs.remember_quote(c,"SOLUSD",phase,"xx",dict(ms=stamp,received_ms=1001,bid=99.,ask=ask))
        obs.compare_archive(c,30000)
        assert dict(c.execute("select stage,status from quote_pairs"))==dict(seal="same_ms_match",detect="same_ms_difference",send="earlier_tick")

def test_natural_qualification_has_no_retroactive_or_duplicate_effect(tmp_path,monkeypatch):
    import time
    from contextlib import closing
    from evolution23 import bracket_qualification as gate
    from evolution26.observer import dbopen
    from evolution import demo_live
    at=time.time_ns()//1000000
    src=tmp_path/"evolution26/results/shadow.sqlite3";src.parent.mkdir(parents=True)
    with closing(dbopen(src)) as c:
        arms=["ETHUSD/pullback/M15","SOLUSD/pullback/M5","XRPUSD/pullback/M30"]
        for n,arm in enumerate(arms):
            t=at-20000 if n==0 else at-5000
            c.execute("insert into signals(id,arm,symbol,market,ms,seal,reason,features) values(?,?,?,'crypto',?,?,'natural',?)",
                (str(n),arm,arm.split('/')[0],t,t+1,json.dumps(dict(ms=t,arm=arm))))
        c.commit()
    live=tmp_path/"ledger.db"
    with closing(demo_live.open_live(live)) as c,c:
        c.execute("insert into controls values('prospective_bracket_start',?)",(str(at-10000),))
    monkeypatch.setattr(gate,"ROOT",tmp_path);monkeypatch.setattr(gate,"open_live",lambda:demo_live.open_live(live))
    monkeypatch.setattr(gate,"verify_worker",lambda at:None)
    monkeypatch.setattr(gate,"mt",NS(initialize=lambda:True, shutdown=lambda:None,account_info=lambda:object(),positions_get=lambda:(),orders_get=lambda:()))
    monkeypatch.setattr(gate,"reconcile_demo",lambda *args:[])
    monkeypatch.setattr(demo_live,"_reconcile",lambda *args:[])
    monkeypatch.setattr(gate,"authority",lambda *args:True)
    monkeypatch.setattr(gate.demo,"check_loss_latches",lambda *args:None)
    monkeypatch.setattr(gate.capital,"config",lambda db:True)
    checked=[]
    def verify(db,src,account,reports,day,symbol,arm,protected,features):
        checked.append(arm);return dict(passed=arm==arms[1])
    monkeypatch.setattr(gate,"verify",verify)
    gate.natural_review();gate.natural_review()
    assert set(checked)==set(arms[1:]) and len(checked)==2
    with closing(demo_live.open_live(live)) as c:
        assert c.execute("select count(*) from bracket_reviews").fetchone()[0]==2
        assert not gate.flag_for(arms[0]) in dict(c.execute("select * from controls"))
        stamp=int(dict(c.execute("select * from controls"))[gate.flag_for(arms[1])])
        assert stamp>at-5000 and gate.flag_for(arms[2]) not in dict(c.execute("select * from controls"))

def test_archive_basis_cannot_create_phantom_target(tmp_path,monkeypatch):
    from evolution26 import observer as obs
    from contextlib import closing
    s=dict(point=.01,trade_contract_size=1,trade_tick_size=.01,trade_stops_level=1)
    ticks=np.array([(2000,102.1,102.2),(6700,101.5,101.6)],dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    monkeypatch.setattr(obs.mt,"copy_ticks_range",lambda *args:ticks)
    with closing(obs.dbopen(tmp_path/"s.db")) as c:
        c.execute("""insert into smart_paths(id,arm,symbol,policy,side,entry_ms,entry,initial_ms,
            sl,tp,fee,cursor,last_tick,state,risk_unit) values('s','a','SOLUSD','ORIGINAL',1,1000,100,1000,98,102,.1,1000,1000,'OPEN',2.1)""")
        c.execute("insert into quote_pairs values('SOLUSD','shadow_entry','s',1000,1000,99,100.1,1000,99.5,99.6,'same_ms_difference')")
        obs.advance_targets(c,{"SOLUSD":s},9000)
        r=c.execute("select state,mfe,anchor_bid_delta,anchor_ask_delta from smart_paths").fetchone()
        assert tuple(r)==pytest.approx(("OPEN",1.6,-.5,.5))

def test_time60_mark_and_cost():
    from evolution26.pricing import mark_target
    x=dict(last_tick=3600000,cursor=3600000,entry_ms=1000,entry=100,side=-1,sl=103,tp=90,fee=.1,policy="TIME60")
    ticks=np.array([(3601000,98.,98.2)],dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    out=mark_target(x,ticks,3602000,dict(point=.01,trade_contract_size=1))
    assert out[2]=="TIME60" and out[4]==pytest.approx(1.69)

def test_crypto_admission_never_falls_back_to_time60(tmp_path):
    with sqlite3.connect(tmp_path/"gate.db") as db:
        db.execute("create table controls(key primary key,value)")
        for arm in CRYPTO:
            with pytest.raises(ValueError,match="awaiting_bracket_qualification"):
                pilot.admission_terms(db,Contract(),arm,101,"BUY",55,60,True)
            db.execute("insert into controls values(?,100)",(pilot.flag_for(arm),))
            with pytest.raises(ValueError,match="awaiting_bracket_qualification"):
                pilot.admission_terms(db,Contract(),arm,99,"BUY",55,60,True)
            assert pilot.admission_terms(db,Contract(),arm,101,"BUY",55,60,True)["exit_policy"] in pilot.POLICIES
        assert pilot.admission_terms(db,None,"B1-NE",101,"BUY",55,60,False)=={}
