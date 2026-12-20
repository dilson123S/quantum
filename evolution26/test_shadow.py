from contextlib import closing
import numpy as np
import pandas as pd
from .advisers import advice
from .observer import dbopen,relevant
from .pricing import bracket,settlement
from .router import events
from .labels import frames

def test_joint_targets_causal_and_idempotent(tmp_path):
    import json
    from . import market_intelligence as intel
    from .observer import joint_fills,joint_outcomes,sample_joint_equity
    from .pricing import mark_target
    spec=dict(trade_contract_size=1.,trade_tick_size=.01,point=.01,trade_stops_level=1)
    with closing(dbopen(tmp_path/"joint.db")) as c:
        intel.setup(c)
        plan=dict(symbol="ETHUSD",side=1,tf=5,distance=1.,e_multiple=None,carry_daily_debit_unit=0.,entry_quote=None)
        c.execute("insert into joint_targets values('sig','ETHUSD/pullback/M5',0,101,?,'waiting',null,null,null)",(json.dumps(plan),))
        def sample(stamp):
            return lambda sym:dict(ms=stamp,received_ms=stamp+1,bid=100.,ask=100.02)
        joint_fills(c,{"ETHUSD":spec},105,sample(101))
        assert c.execute("select count(*) from smart_paths").fetchone()[0]==0
        for i in range(2):joint_fills(c,{"ETHUSD":spec},110,sample(108))
        paths=c.execute("select * from smart_paths").fetchall()
        assert len(paths)==14 and len({(p['entry'],p['sl'],p['risk_unit']) for p in paths})==1
        ts=np.arange(108+30000,108+600001,30000)
        prices=np.linspace(100.5,104.,len(ts))
        ticks=np.rec.fromarrays([ts,prices,prices+.02],names="time_msc,bid,ask")
        for p in paths:
            nxt,last,status,end,net=mark_target(p,ticks,int(ts[-1]),spec)
            assert end>p['entry_ms'] and net>0
            c.execute("update smart_paths set state=?,net_unit=?,end_ms=? where id='sig' and policy=?",(status,net,end,p['policy']))
        joint_outcomes(c,int(ts[-1]))
        st,y=c.execute("select state,outcome from joint_targets").fetchone()
        assert st=="mature" and json.loads(y)["continuation"]==1
        assert json.loads(y)["legs"]["A"]["r"]==json.loads(y)["legs"]["E"]["r"]
        sample_joint_equity(c,int(ts[-1]))
        assert c.execute("select count(*) from joint_equity where samples=1").fetchone()[0]==5
        from evolution23.experience import initialize,index_entry_trials
        import sqlite3
        with closing(sqlite3.connect(tmp_path/"experience.db")) as dest:
            initialize(dest)
            for _ in range(2):index_entry_trials(dest,c,int(ts[-1]))
            assert dest.execute("select count(*),state from joint_target_memory").fetchone()==(1,"mature")

def test_reach_review_uses_independent_blocks_and_60_30(tmp_path):
    import json
    from . import market_intelligence as intel
    scope="virtual_crypto_bracket/pullback/M15/1/range/retroceso"
    with closing(dbopen(tmp_path/"reviews.db")) as c:
        intel.setup(c)
        def add(i,sibling=""):
            win=i%2
            leg=dict(hit=win,r=.8 if win else -1.)
            out=dict(legs={**{"R"+str(r):leg for r in intel.REACH},"A":leg},direction=win,continuation=None)
            c.execute("insert into joint_targets values(?,?,?,?,?,'mature',?,?,?)",
                (str(i)+sibling,"ETHUSD/pullback/M15",i*100,i*100+1,json.dumps(dict(scopes=[scope])),
                 i*100+2,i*100+50,json.dumps(out)))
        for i in range(59):
            add(i);add(i,"overlap")
        intel.joint_reviews(c,6000)
        assert not c.execute("select 1 from reach_reviews").fetchone()
        add(59)
        intel.joint_reviews(c,5940)
        assert not c.execute("select 1 from reach_reviews").fetchone()
        intel.joint_reviews(c,6000)
        n,fit=c.execute("select n,fit from reach_reviews").fetchone()
        assert n==60 and json.loads(fit)["economic_holdout"] is False
        for i in range(60,90):add(i)
        intel.joint_reviews(c,9000);intel.joint_reviews(c,9001)
        assert [r[0] for r in c.execute("select n from reach_reviews order by n")]==[60,90]

def test_joint_rollover_and_gap_are_separate():
    from .pricing import mark_target
    cutoff=22*3600000
    r=dict(policy="JT_A",side=1,cursor=cutoff-100,last_tick=cutoff-100,entry_ms=cutoff-100,
           entry=100.,tp=101.,sl=99.,fee=.05,carry_daily=.10)
    def ticks(at):
        return np.rec.fromarrays([[at],[101.],[101.1]],names="time_msc,bid,ask")
    spec=dict(point=.01,trade_contract_size=1.)
    assert abs(mark_target(r,ticks(cutoff+1),cutoff+1,spec)[4]-.65)<1e-9
    assert mark_target(r,ticks(cutoff+70000),cutoff+70000,spec)[2]=="tick_gap"

def test_order_sides_and_cost():
    spec=dict(trade_tick_size=.01,point=.01,trade_contract_size=1,trade_stops_level=0)
    for side in (-1,1):
        p=bracket(dict(side=side,dist=2),99.95,100.05,spec,1)
        t=np.array([1,2]);b=np.array([99.95,99.95-side*4]);a=b+.1
        x=settlement(p,t,b,a,10,spec,1)
        assert x["reason"]=="SL" and x["end"]==2 and x["net"]<0 and x["cost"]>0

def test_books_and_database(tmp_path):
    with closing(dbopen(tmp_path/"memory.db")) as c:
        assert c.execute("pragma quick_check").fetchone()[0]=="ok"
        assert relevant("B+Crypto","traditional") and not relevant("Synthetic","crypto")
        assert advice({"cutoff":200},{},200)["action"]=="OBSERVE"

def test_causal_router():
    df=frames("SOLUSD").iloc[:2400];btc=frames("BTCUSD").reindex(df.index)
    end=df.index[1800]
    a=events(df.loc[df.index<end],"SOLUSD",btc.loc[btc.index<end])
    b=events(df,"SOLUSD",btc)
    assert len(a)>0
    pd.testing.assert_frame_equal(a,b[b.index<=end])
