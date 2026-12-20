import json
import sqlite3
from .lifecycle import profit_step,profit_actions,profit_setup,profit_review,profit_groups
from .experience import profit_memory

def episode():
    terms=dict(entry=100.,point=.01,size=1.,fee=.02,spread=.1,side=1,tp=110.,minimum=1.,risk=10.,volume=2,
        symbol="TEST",family="pullback",tf=60,regime="normal",phase="continuation",tick=.01,guard=.1,step=1,vol_ratio=1)
    return dict(terms=terms,policies={k:dict(qty=2.,sl=95.,cash=0.,cost=0.,mfe=0.,mae=0.,dd=0.) for k in "ABCDE"})

def test_management_causal_restart_partial_and_outcome(tmp_path):
    tr=episode()
    d=dict(actions=dict(A="HOLD",B="PROTECT",C="EXIT",D="MONITOR",E="PARTIAL"),partial=1,stop=102.,seal=100)
    assert not profit_step(tr,100,104.,d)
    assert tr["policies"]["C"]["qty"]==2.
    assert not profit_step(tr,101,104.,d)
    assert tr["policies"]["C"]["qty"]==0 and tr["policies"]["E"]["qty"]==1
    path=tmp_path/"source.db"
    with sqlite3.connect(path) as c:
        profit_setup(c)
        c.execute("insert into profit_tracks values(1,99,101,'OPEN',?)",(json.dumps(tr),))
    with sqlite3.connect(path) as c:
        tr=json.loads(c.execute("select body from profit_tracks").fetchone()[0])
        assert not profit_step(tr,102,101.99,d)
        assert tr["policies"]["B"]["reason"]=="SL" and tr["policies"]["E"]["qty"]==1
        assert profit_step(tr,103,110.02)
        a=tr["policies"]["A"];assert a["net"]>19. and tr["policies"]["C"]["sacrificed"]>0
        tr["eligible"]=False
        c.execute("update profit_tracks set state='MATURE',body=?",(json.dumps(tr),))
        for _ in range(2):profit_memory(c,tmp_path/"dest.db")
        with sqlite3.connect(tmp_path/"dest.db") as dest:
            assert dest.execute("select count(*),eligible,actual_usd from profit_experiences").fetchone()==(1,0,None)

def test_partial_contract_and_structure():
    tr=episode();st=dict(atr=.5,pivot=103.,retest=None,local_support=102.,local_resistance=111.,
        exhaustion=True,acceleration=-1,flags=["H"],reversal=False,invalid=False)
    v=profit_actions(st,tr["terms"],104.,95.,3.,1.,None)
    assert v["partial"]==0 and v["stop"]>100 and v["actions"]["D"]=="MONITOR" and "EXIT" not in v["actions"].values()
    st.update(invalid=True,reversal=True)
    assert profit_actions(st,tr["terms"],104.,95.,3.,2.,None)["actions"]["C"]=="EXIT"

def test_thesis_recovery_and_pre_stop_geometry():
    import pandas as pd
    from .lifecycle import thesis_decision
    st=dict(momentum=-.73,acceleration=-1.1,atr=.16,failed_recovery=False,adverse_expansion=False)
    b=pd.DataFrame(dict(close=[61.57,61.52,61.64]))
    th=dict(level=61.61,original_sl=61.914,family="expansion")
    u=dict(side=-1,entry_ms=1000,tf=5,spread=.14,point=.001)
    base=dict(actions={"B":"HOLD"},partial=1.,stop=None)
    def vote():
        return thesis_decision(th,b,st,{},None,u,61.735,900000,-.055,base,None)
    v=vote()
    assert v["state"]=="thesis_invalid" and v["actions"]==dict(A="HOLD",B="HOLD",C="EXIT",D="HOLD",E="PARTIAL",F="HOLD")
    assert v["recovery_probability"] is None
    st["momentum"]=.1
    assert vote()["state"]=="unconfirmed_retest"
    st["momentum"]=-.73
    th["level"]=62.07
    assert vote()["state"]=="ineffective_before_stop"
    th.update(family="pullback",resumption_origin=61.65);u["entry"]=61.535
    fallback=vote()
    assert fallback["anchor"]=="resumption_origin" and fallback["original_level"]==62.07 and fallback["pre_stop_feasible"]
    th.pop("resumption_origin");th["family"]="expansion"
    th["level"]=61.61;b.close=[61.62,61.63,61.64];st["failed_recovery"]=True
    assert vote()["actions"]["D"]=="EXIT"
    u["side"]=1;th["original_sl"]=62.
    assert vote()["state"]=="ineffective_before_stop"

def test_pretrade_thesis_chain_and_version_boundary():
    import pandas as pd
    from evolution26.confirmations import entry_thesis,THESIS_RULES
    from .lifecycle import sealed_thesis
    idx=pd.date_range("2026-12-06",periods=24,freq="5min",tz="UTC")
    bar=int(idx[-1].timestamp()*1000)
    b=pd.DataFrame(dict(high=range(30,54),close=range(29,53),low=range(28,52)),index=idx)
    for family in THESIS_RULES:
        th=entry_thesis(b,family,1,"TEST/"+family+"/M5",bar,"impulse",.12,50.)
        assert th["level"]>0 and th["momentum_price"]==3.
    assert entry_thesis(b,"expansion",1,"TEST",bar+1,None,None,50.) is None
    c=sqlite3.connect(":memory:")
    c.execute("create table opportunities(id,origin,decision_ms,features,prediction,version,symbol)")
    arm=th["arm"];c.execute("insert into opportunities values('sig','demo',?,'{}',?,?,'TEST')",
        (bar+1,json.dumps({"entry_thesis":th}),arm))
    r=dict(entry_time_ms=bar+3,signal="sig",candidate=arm,symbol="TEST",
        packet=dict(bar_close_ms=bar,side="BUY",stop_loss=47.,take_profit=60.))
    assert sealed_thesis(c,r,bar,bar+2)["original_sl"]==47.
    assert sealed_thesis(c,r,bar+1,bar+2) is None and sealed_thesis(c,r,bar,bar) is None
    r["entry_time_ms"]=bar+1
    assert sealed_thesis(c,r,bar,bar+2) is None

def test_paired_thesis_review_and_recovery_until_bracket():
    from .lifecycle import THESIS_LEGS
    tr=episode();tr["thesis"]={"version":"entry-thesis-v1"};tr["terms"]["arm"]="TEST/pullback/M60"
    for k in THESIS_LEGS.values():tr["policies"].setdefault(k,tr["policies"]["A"].copy())
    actions={k:"EXIT" if k=="thesis_exit" else "HOLD" for k in tr["policies"]}
    sealed=dict(actions=actions,seal=10,stop=None,partial=1.)
    assert not profit_step(tr,10,99.,sealed) and tr["policies"]["thesis_exit"]["qty"]==2
    assert not profit_step(tr,11,99.,sealed)
    assert profit_step(tr,15,111.)
    alt=tr["policies"]["thesis_exit"]
    assert alt["regained_entry_after_exit"] and alt["later_tp"] and alt["gain_forgone_usd"]>0
    c=sqlite3.connect(":memory:");profit_setup(c)
    for i in range(60):
        tr.update(mature=i*100+20,eligible=True,first_exit=-1.)
        c.execute("insert into profit_tracks values(?,?,0,'MATURE',?)",(i,i*100,json.dumps(tr)))
    profit_review(c,6000)
    fit=json.loads(c.execute("select fit from profit_reviews where scope like 'thesis/%'").fetchone()[0])
    assert fit["choice"]=="A" and not fit["validated"] and fit["recovery_probability"]==1.

def test_speed_comparison_survives_restart_and_keeps_single_ticket(tmp_path):
    from .lifecycle import SPEED_LEGS,speed_events,speed_result
    from evolution26.entry_precision import setup
    tr=episode();tr["terms"]["entry_ms"]=10
    tr.update(thesis={"level":99},eligible=True,last=10,reaction=dict(position=99,cursor=10,closed_bars=0,
        observations=0,samples={k:dict(n=0,ms=0.,cpu_ms=0.) for k in "ABCD"}))
    for k in SPEED_LEGS.values():tr["policies"][k]=tr["policies"]["A"].copy()
    event=dict(entry_ms=10,type="closed_bar",initial=False,flags=["invalidated"],event=15,
        decisions=dict(C="EXIT",D="HOLD"),timing=dict(cpu_ms=1.,processing_ms=2.),thesis=dict(state="thesis_invalid"))
    path=tmp_path/"ticks.db"
    with sqlite3.connect(path) as c:
        setup(c)
        for _ in range(2):
            c.execute("insert or ignore into reaction_events values(99,'bar/15',20,?,null)",(json.dumps(event),))
        speed_events(tr,c,19)
        assert tr["reaction"]["observations"]==0
    with sqlite3.connect(path) as c:
        setup(c)
        speed_events(tr,c,21)
        tr=json.loads(json.dumps(tr));speed_events(tr,c,21)
        assert tr["reaction"]["observations"]==1
        assert not profit_step(tr,20,99.) and tr["policies"]["speed_C"]["qty"]==2
        assert not profit_step(tr,21,99.) and tr["policies"]["speed_C"]["qty"]==0
        assert profit_step(tr,24,111.)
        speed_result(tr)
        result=tr["reaction"]["outcomes"]
        assert result["C"]["quality"]=="premature" and result["C"]["sacrificed"]>0
        assert result["D"]["net"]==result["A"]["net"]

def test_light_trigger_and_funding_are_consultative():
    from evolution26.entry_precision import event_flags,financing_plan,mt
    from collections import namedtuple
    from types import SimpleNamespace
    old=dict(mark=101.,bar=100,peak=5.,move=.2)
    pos=SimpleNamespace(sl=96.,tp=106.)
    flags=event_flags(old,99.,1,1.,pos,100.,100,None)
    assert "level_cross" in flags and "native_close" not in flags and "range_shock" in flags
    f=dict(symbol="SOLUSD",side=-1,dist=2,arm="SOLUSD/expansion/M5",ms=20*3600000)
    fields=dict(volume_min=.5,swap_mode=mt.SYMBOL_SWAP_MODE_INTEREST_CURRENT,swap_short=-16.2,
        swap_long=-20.,trade_contract_size=1.,trade_tick_size=.001,point=.001,trade_stops_level=1,
        currency_profit="USD",currency_margin="USD",swap_rollover3days=1)
    spec=namedtuple("Spec",fields)(**fields)
    q=SimpleNamespace(time_msc=f["ms"],bid=60.,ask=60.1)
    rec=financing_plan(f,dict(expected_r=.2),spec,q,f["ms"])
    assert rec["decision"]=="admit" and rec["rate"]==-16.2 and rec["volume"]==.5
    assert rec["current_usd"]==0 and rec["contract_debit_time"] is None
    assert rec["expected_before"]>rec["expected_after_one_debit"]>0
    bad=financing_plan(f,{},spec._replace(swap_mode=999),q,f["ms"])
    assert bad["estimated_debit"] is None and bad["decision"]=="unknown"

def test_profit_cohort_purging():
    c=sqlite3.connect(":memory:");c.execute("create table config(key primary key,value)");profit_setup(c)
    for i in range(60):
        tr=episode();tr.update(eligible=True,mature=100*i+50,first_exit=2.)
        for k,p in tr["policies"].items():p.update(net=3. if k=="B" else 1.,reason="TP")
        c.execute("insert into profit_tracks values(?,?,0,'MATURE',?)",(i,100*i,json.dumps(tr)))
    profit_review(c,5950)
    assert c.execute("select count(*) from profit_reviews").fetchone()[0]==0
    profit_review(c,5951);profit_review(c,6000)
    assert c.execute("select count(*) from profit_reviews").fetchone()[0]==len(profit_groups(tr["terms"]))
