import sqlite3
import numpy as np
import pandas as pd
from .market_intelligence import market_frame, vectors, setup as init_context, ridge, predict, CRYPTOS

def test_future_bars_do_not_change_context_or_baseline():
    ix=pd.date_range("2026-01-01",periods=110,freq="5min",tz="UTC")
    raw={}
    for j,s in enumerate(CRYPTOS):
        x=100+np.sin(np.arange(110)/(2+j))+np.arange(110)*.01
        raw[s]=pd.DataFrame(dict(close=x,open=x-.1,low=x-.2,high=x+.2,spread=1,tick_volume=2),index=ix)
    b=ix[-2].value//1000000
    f=market_frame(raw,b)
    for d in raw.values():d.loc[ix[-2]:,'close']=1000000
    assert f==market_frame(raw,b)
    f.update(exposure=dict.fromkeys(CRYPTOS,0),equity=1000,quotes=dict.fromkeys(CRYPTOS,dict(spread=.1)))
    x=vectors(f,'SOLUSD',dict(side=-1,eff=.2,minutes=5,dist=1),.3)
    db=sqlite3.connect(':memory:');init_context(db)
    assert len(x['E'])>len(x['B']) and x['D'][-1]==.1
    assert predict(db,'scope','E',x['E'],.3,b)['trained'] is False

def test_duplicate_simultaneous_rows_do_not_increase_fit_weight():
    row=dict(bound=1,x={'E':[1.,2.]},orig=.1,y=-.5)
    other=dict(row,bound=2,y=1.)
    assert np.allclose(ridge([row,other],'E'),ridge([row,row,other],'E'))

def test_numpy_predicates_persist_as_json_booleans():
    from .entry_precision import encode
    import json
    result=json.loads(encode({"accepted":np.bool_(True),"count":np.int64(2)}))
    assert result["accepted"] is True and result["count"]==2

def test_clock_features_and_executable_labels_are_causal():
    from .market_intelligence import clock_features,clock_labels,clock_alternatives
    ix=pd.date_range("2026-01-01",periods=80,freq="5min",tz="UTC")
    close=100+np.sin(np.arange(len(ix))*.2)
    raw=pd.DataFrame(dict(open=close,high=close+.3,low=close-.3,close=close),index=ix)
    old,_=clock_features(raw,"EURUSD",{})
    stamp=ix[50];raw.loc[stamp:,"close"]=1.e5
    new,_=clock_features(raw,"EURUSD",{})
    assert old.loc[stamp].equals(new.loc[stamp])
    gap,_=clock_features(raw.drop(ix[48]),"EURUSD",{})
    assert stamp not in gap.index
    t=np.arange(180000,480001,1000);bid=np.linspace(100,100.4,len(t));ask=bid+.1
    y=clock_labels((t,bid,ask),0,5,1,.01,1)
    assert y[0]==1 and y[7]==0 and 0<y[10]<.3 and y[11]<-.5
    assert clock_labels((t[40:],bid[40:],ask[40:]),0,5,1,.01,1) is None
    plan=dict(side=1,break_level=100,obstacle=100.25)
    alt=clock_alternatives(plan,(t,bid,ask),0,5,dict(atr=1,point=.01))
    assert np.isclose(alt["immediate"]["net_atr"],y[10]) and not alt["better_price"]["filled"]
    assert alt["structural_target"]["hit"] and alt["confirmed"]["filled"]

def test_multi_paths_stop_precedes_rebound_and_unfilled_arms_share_budget():
    from . import market_intelligence as mi
    g=dict(side=1,stop=99.,target=101.4,ref=100.1,atr=1.,risk=1.14,point=.01,better=99.95,level=100.)
    t=np.arange(180000,1980001,1000)
    bid=np.interp(np.arange(len(t)),[0,10,20,30,len(t)-1],[100,99.8,98.9,102.,102.])
    v=mi.multi_path(g,(t,bid,bid+.1),0)
    assert v["labels"][:3]==[0.,0.,0.] and v["labels"][4]==30.
    a=v["legs"];assert a["immediate"]["reason"]=="sl" and a["better_price"]["net"]>a["immediate"]["net"]
    assert not a["confirmed"]["filled"] and a["immediate"]["exit_ms"]<t[30]
    past=dict(policies={"D":dict(side=0,timing="immediate"),"B":dict(side=1,timing="better_price")},technical=dict(side=0))
    result=mi.multi_settle(past,{"1":v})["policies"]
    assert result["B"]["no_technical"] and not result["D"]["filled"]
    stats=mi.multi_metrics([(0,"SOLUSD",result)])
    assert stats["D"]["wins"]==0 and stats["B"]["introduced_loss_book_r"]>0

def test_multihorizon_can_use_m30_despite_opposing_h1_and_missing_technical():
    from . import market_intelligence as mi
    x=[1.,.4,1.,0.,0.,1.,1.,1.,0.,0.]
    forecasts={h:np.array([.5]*10+[1. if h!=60 else -2.,-1.]) for h in mi.MARKET_HORIZONS}
    plan=mi.multi_plan(forecasts,x,{"1":dict(features=x)},"transicion",None,{})
    assert plan["policies"]["C"]["side"]==1 and plan["policies"]["A60"]["side"]==0
    assert "D" not in plan["policies"]

def test_coherent_outputs_preserve_original_and_censor_time():
    from . import market_intelligence as mi
    raw=dict(zip(mi.MULTI_TARGETS,[.2,.8,.5,.7,34,-1,2,-.7,.1]),minutes_conditional_on_hit=-4.)
    v=mi.coherent_objective(raw)
    assert [v[k] for k in mi.MULTI_TARGETS[:3]]==[.5,.5,.5]
    assert (v["mfe_r"],v["mae_r"],v["restricted_minutes_to_one"],v["minutes_conditional_on_hit"])==(0,0,15,0)
    assert raw["mfe_r"]==-1 and raw["restricted_minutes_to_one"]==34
    pred=[.2,.8,.9,-3,2,-1,3,.3,.8,-2,-.4,.8]
    result=mi.coherent_market(pred,1)
    assert abs(sum(result[1:3])-1)<1e-12 and result[3:7]==[0]*4 and result[10:]==pred[10:]
    assert mi.coherent_market(pred,0)[1:3]==[0,0]

def test_target_first_crossed_after_horizon_is_not_a_hit():
    from . import market_intelligence as mi
    g=dict(side=1,stop=99.,target=104.,ref=100.,atr=1.,risk=1.,point=.001,better=99.95,level=100.)
    t=np.array([180000,1979000,1989000]);bid=np.array([100.,100.1,102.])
    labels=mi.multi_path(g,(t,bid,bid+.01),0)["labels"]
    assert labels[:3]==[0,0,0] and labels[4]==30 and labels[5]<.11

def test_strategic_selection_requires_natural_signal_and_prior_qualification():
    from . import market_intelligence as mi
    arm="SOLUSD/pullback/M15"
    signal=dict(symbol="SOLUSD",arm=arm,strategy="pullback",side=1,minutes=15)
    empty=mi.strategic_plan(100,{},[],{})
    assert all(v is None for v in empty["picks"].values())
    blocked=mi.strategic_plan(100,{"SOLUSD":{}},[],{})
    assert blocked["picks"]==empty["picks"]
    blocked=mi.strategic_plan(100,{"SOLUSD":{"phase":"retroceso"}},[(signal,{})],{arm:(1,101)})
    assert blocked["candidates"][0]["block"]=="sin_calificacion_bracket"
    assert all(v is None for v in blocked["picks"].values())

def test_strategic_metrics_neutral_arms_and_unknown_do_not_generate_profit():
    from . import market_intelligence as mi
    blank={k:dict(net=0.,filled=False) for k in "ABCDE"}
    outcome=dict(blank,E=dict(net=1.,filled=True,direction_correct=True,peak=2.,low=-.5,within_dd=1.,phase="ruptura",family="expansion"))
    rows=[(0,None,outcome),(5*mi.M,None,outcome),(35*mi.M,None,dict(blank,A=None))]
    metrics=mi.strategic_metrics(rows)
    assert metrics["A"]["wins"]==0 and metrics["E"]["blocks"]==1
    assert metrics["E"]["new_wins"]==1 and metrics["E"]["floating_dd"]==1.

def test_strategic_shadow_requires_recovery_before_hold_and_one_risk_slot():
    from . import market_intelligence as mi
    side=1;g=dict(side=side,ref=100.,stop=99.,target=102.,risk=1.1,atr=1.,level=100.,better=99.8,point=.001)
    arm="SOLUSD/pullback/M15"
    u=dict(arm=arm,symbol="SOLUSD",side=1,family="pullback",phase="retroceso",tf=15,geo=g,recover_level=100.)
    m=dict(markup=0.,spec=dict(trade_contract_size=1,point=.001,volume_step=.1,volume_min=.1,volume_max=100))
    plan=dict(picks=dict(A=arm,B=arm,C=None,D=None,E=None),candidates=[u],markets=dict(SOLUSD=m))
    t=np.arange(3*mi.M,33*mi.M+1,1000)
    bid=np.interp(t,[t[0],4*mi.M,5*mi.M,10*mi.M,t[-1]],[100.15,99.9,100.2,100.25,101.])
    o=mi.strategic_outcome(plan,{"SOLUSD":(t,bid,bid+.02)},0)
    assert o["A"]["entry_ms"]==3*mi.M and o["B"]["entry_ms"]>10*mi.M
    assert o["B"]["risk"]<=10 and o["available_winners"]==[("SOLUSD",1)]
    assert not mi.strategic_outcome(plan,{"SOLUSD":(t,bid+1,bid+1.02)},0)["B"]["filled"]

def test_selector_c_better_price_uses_executable_anchor_and_excludes_unavailable_switches():
    from . import market_intelligence as mi
    for side in (1,-1):
        g=dict(ref=100.,side=side,stop=100-side,target=100+side*2,risk=1.1,atr=1.,level=100.,better=100-side*.15,point=.001)
        m=dict(spec=dict(trade_contract_size=1,point=.001,volume_step=.1,volume_min=.1,volume_max=100))
        arm="SOLUSD/pullback/M5"
        u=dict(arm=arm,symbol="SOLUSD",side=side,family="pullback",phase="rango",geo=g,priority=(0,0),score_c=-.1)
        p=dict(candidates=[u],markets=dict(SOLUSD=m),picks=dict(C=arm))
        p["c_entry_trial"]=mi.c_entry_plan(p)
        t=np.arange(3*mi.M,33*mi.M+1,1000)
        mid=100+side*np.interp(t,[t[0],t[60],t[-1]],[-.2,-.5,.3])
        legs=mi.c_entry_outcome(p,{"SOLUSD":(t,mid-.01,mid+.01)},0)
        a,b=legs["C"],legs["C_price"]
        assert b["entry_ms"]>a["entry_ms"] and side*(a["entry_price"]-b["entry_price"])>=.15-1e-9
        assert legs["C_other"]["reason"]=="sin_otro_especialista"
        assert mi.c_entry_outcome(p,{},0)["C_price"] is None
        c=sqlite3.connect(":memory:");mi.clock_tables(c)
        for bound in (0,5*mi.M):
            c.execute("insert into strategic_entry_blocks values(?,?,?,?,?)",(bound,bound+1,mi.encode(p),bound+34*mi.M,mi.encode(dict(c_entry_trial=legs))))
        result=mi.c_entry_daily(c,0,50*mi.M)
        assert [r["pairs"] for r in result]==[1,1,0]
        c.close()

def test_strategic_review_and_experience_use_only_mature_independent_blocks():
    import json
    from . import market_intelligence as mi
    from evolution23 import experience
    c=sqlite3.connect(":memory:");mi.clock_tables(c)
    memory=sqlite3.connect(":memory:");experience.initialize(memory)
    for i in range(90):
        b=i*7200000;plan=dict(protocol="test",review_inputs=[i],picks={"A":"signal"})
        out={k:dict(net=float(k=="E"),filled=True) for k in "ABCDE"}
        c.execute("insert into strategic_entry_blocks values(?,?,?,?,?)",(b,b+1,mi.encode(plan),b+34*mi.M,mi.encode(out)))
    for n,expected in ((59,0),(60,1),(89,1),(90,2)):
        at=(n-1)*7200000+35*mi.M
        mi.strategic_review(c,at)
        assert c.execute("select count(*) from strategic_entry_reviews").fetchone()[0]==expected
    experience.index_strategic(memory,c,at);experience.index_strategic(memory,c,at)
    assert memory.execute("select count(*),sum(eligible) from experiences where origin='prospective_virtual'").fetchone()==(90,90)
    fit=json.loads(c.execute("select model from strategic_entry_reviews where n=60").fetchone()[0])
    assert fit["holdout"]==15 and fit["delta_holdout_usd"]==15.

def test_nasdaq_reference_requires_completed_scan_by_cutoff(tmp_path,monkeypatch):
    import evolution22.status as sources
    from . import market_intelligence as mi
    monkeypatch.setattr(sources,"ROOT",tmp_path)
    path=tmp_path/"specialist_lab/prospective/memory.sqlite3";path.parent.mkdir(parents=True)
    b=30*mi.M
    with sqlite3.connect(path) as db:
        db.executescript("create table opportunities(technical,features,symbol,strategy,minutes,signal_ms,sealed_ms);create table scans(symbol,minutes,signal_ms,scanned_ms,state);")
        db.execute("insert into scans values('US Tech 100',30,?,?, 'scanned')",(b,b+100))
    assert mi.clock_technical(None,"US Tech 100",b,b+99) is None
    assert mi.clock_technical(None,"US Tech 100",b,b+100)==dict(side=0,reason="completed_specialist_scan_no_candidate",scan_ms=b+100)

def test_multihorizon_reports_respect_cutoff_and_correlated_sides():
    from . import market_intelligence as mi
    c=sqlite3.connect(":memory:");mi.clock_tables(c)
    head=dict.fromkeys(mi.MULTI_TARGETS,.5)
    packet=mi.encode(dict(multi=dict(version="v",objectives={"1":head,"-1":head},technical=dict(side=0),policies={})))
    out=mi.encode(dict(multi=dict(targets={"1":[1]*9,"-1":[0]*9})))
    for sym,b in (("X",0),("Y",0),("X",300000)):
        c.execute("insert into market_clock values(?,?,?,?,?,?,'mature',?,?,?)",(sym,b,30,b+1,"{}",packet,b+2000000,"[]",out))
    assert mi.multi_progress(c,0,100)[0]["pendientes"]==2
    assert not mi.multi_objective_scores(c,0,100)
    score=mi.multi_objective_scores(c,0,3000000)[0]
    assert (score["pares"],score["bloques"],score["error"])==(4,1,.25)
    c.close()

def test_clock_forward_update_counts_only_mature_fixed_blocks(tmp_path):
    from .market_intelligence import clock_tables,clock_review,clock_predict,encode
    c=sqlite3.connect(tmp_path/"m.sqlite");clock_tables(c)
    prior=[.5]*12;x=[1.]*10;y=[.4]*12
    for i in range(60):
        for off in (0,300000):
            b=i*7200000+off;c.execute("insert into market_clock values(?,?,?,?,?,?,'mature',?,?,null)",
                ("S",b,15,b+1,encode(dict(x=x)),encode(dict(frozen=prior,historical_hash="v")),b+1100000,encode(y)))
    at=59*7200000+1100000
    clock_review(c,at);assert not c.execute("select 1 from market_clock_reviews").fetchone()
    clock_review(c,at+1);clock_review(c,at+2);c.commit();c.close()
    import json
    c=sqlite3.connect(tmp_path/"m.sqlite")
    rows=c.execute("select n,model from market_clock_reviews").fetchall()
    assert len(rows)==1 and rows[0][0]==60
    model=json.loads(rows[0][1]);assert model["train"]==45 and model["holdout"]==15
    assert abs(clock_predict(model,x,prior)[0]-.4)<1e-9
    c.close()

def test_clock_cycle_seal_restart_maturity_without_any_signal(tmp_path,monkeypatch):
    import json
    from types import SimpleNamespace
    from . import market_intelligence as mi
    path=tmp_path/"observer.sqlite"
    c=sqlite3.connect(path);mi.clock_tables(c)
    bound=8*3600000
    times=pd.date_range(end=mi.dt(bound-300000),periods=70,freq="5min")
    z=100+np.sin(np.arange(70)*.2)+np.arange(70)*.03
    raw=pd.DataFrame(dict(open=z-.02,close=z,high=z+.1,low=z-.2),index=times)
    monkeypatch.setattr(mi,"bars",lambda *a:raw)
    start=bound+3*60000
    tape=np.array([(start+i*1000,100+i*.001,100.01+i*.001) for i in range(316)],
                  dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    monkeypatch.setattr(mi,"mt",SimpleNamespace(TIMEFRAME_M5=5,COPY_TICKS_ALL=0,
        symbol_info=lambda s:SimpleNamespace(point=.001),copy_ticks_range=lambda *args:tape))
    model=mi.clock_fit(np.ones((60,10)),np.full((60,12),.4))
    bundle=dict(version="x",models={"SOLUSD/5":model})
    monkeypatch.setattr(mi,"now",lambda:bound+4000)
    mi.clock_cycle(c,bundle,bound,bound+4000,True);c.commit();c.close()
    c=sqlite3.connect(path)
    row=c.execute("select seal,prediction,state from market_clock").fetchone()
    assert row[0]<start and row[2]=="pending"
    packet=json.loads(row[1])
    assert packet["technical_reference"]["state"]=="unknown" and packet["side"]==0
    assert packet["technical_reference"]["asof_ms"]<=row[0] and packet["hypotheses"]=={}
    at=start+316000
    monkeypatch.setattr(mi,"now",lambda:at)
    mi.clock_cycle(c,bundle,bound,at,False);mi.clock_cycle(c,bundle,bound,at,False)
    rows=c.execute("select seal,prediction,state,available,outcome,alternatives from market_clock").fetchall()
    assert len(rows)==1 and rows[0][:2]==row[:2] and rows[0][2:4]==("mature",at)
    assert len(json.loads(rows[0][4]))==12 and "by_direction" in json.loads(rows[0][5])
    c.close()

def test_review_preserves_threshold_and_chronological_groups():
    import json
    from .market_intelligence import GROUPS,fit_cohort,labelled
    def review(db,at):fit_cohort(db,at,labelled(db,at),"prospective_shadow")
    db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row;init_context(db)
    db.execute("create table signals(id primary key,entry_ms,exit_ms,state,label)")
    arm='ETHUSD/pullback/M5'
    for n in range(60):
        bound=1000*n;key=str(n)
        db.execute("insert into signals values(?,?,?,'MATURE',?)",(key,bound+2,bound+5,json.dumps(dict(r=.4))))
        db.execute("insert into context_votes values(?,?,?,?,?,?,?)",(key,bound,bound+1,'ETHUSD',arm,
            json.dumps({k:[1.] for k in GROUPS}),json.dumps(dict(A=dict(r=.1)))))
        if n==58:
            review(db,100000);assert not db.execute("select 1 from context_reviews").fetchone()
    review(db,100000);review(db,100001)
    assert db.execute('select count(*) from context_reviews').fetchone()[0]==4
    scope="virtual/TIME60/unknown/specialist/"+arm
    assert predict(db,scope,'E',[1.],.1,100000)['trained'] is False
    assert predict(db,scope,'E',[1.],.1,100001)['trained'] is True

def test_family_threshold_overlap_reopen_and_next_review(tmp_path):
    from .market_intelligence import fit_cohort,contextual_candidates,GROUPS
    path=tmp_path/"context.db"
    c=sqlite3.connect(path);init_context(c)
    def samples(n):
        rows=[]
        for i in range(n):
            arm=("SOLUSD" if i%2 else "XRPUSD")+"/pullback/M15"
            item=dict(arm=arm,bound=i*100,end=i*100+20,orig=.1,y=.2,version="v",x={k:[1.] for k in GROUPS})
            rows.extend([item,dict(item,bound=i*100+10)])
        return rows
    fit_cohort(c,10000,samples(59),"prospective_shadow")
    assert not c.execute("select 1 from context_reviews").fetchone()
    fit_cohort(c,10000,samples(60),"prospective_shadow");c.commit();c.close()
    c=sqlite3.connect(path)
    for stamp,trained in [(10000,False),(10001,True)]:
        v=contextual_candidates(c,"XRPUSD/pullback/M15","B",[1.],.1,stamp,"v")
        assert not v["trained"] and not v.get("family_candidate")
        assert predict(c,"virtual/TIME60/v/family/pullback/M15","B",[1.],.1,stamp)["trained"]==trained
    for n in [89,90,90]:fit_cohort(c,12000,samples(n),"prospective_shadow")
    assert c.execute("select distinct n from context_reviews order by n").fetchall()==[(60,),(90,)]
    assert not contextual_candidates(c,"XRPUSD/pullback/M15","B",[1.],.1,20000,"other").get("family_candidate")
    c.close()
 
def test_demo_target_specific_inference_and_mature_labels(tmp_path):
    from .market_intelligence import demo_context_samples,fit_cohort,contextual_candidates,GROUPS
    import json
    c=sqlite3.connect(tmp_path/"context.db");c.row_factory=sqlite3.Row;init_context(c)
    c.executescript("""create table cases(ticket primary key,signal,state);
        create table ticket_context(ticket primary key,source_id,entry_ms);
        create table experiences(id,source,origin,eligible,reason,state,outcome,end_ms);""")
    arm="ETHUSD/pullback/M15"
    for i in range(62):
        t=100*i
        c.execute("insert into cases values(?,?,'CLOSED')",(i,str(i)))
        c.execute("insert into ticket_context values(?,?,?)",(i,str(i),t+2))
        payload=dict(risk=2,net=1,crypto_calibration=dict(policy="TIME60" if i==60 else "crypto-bracket-v2"))
        c.execute("insert into experiences values(?,'evolution','mt5_demo_fill',1,'eligible_crypto_bracket_calibration','CLOSED',?,?)",
                  (str(i),json.dumps(payload),t+50))
        c.execute("insert into context_votes values(?,?,?,?,?,?,?)",(str(i),t,t+(3 if i==61 else 1),"ETHUSD",arm,
            json.dumps({k:[1.] for k in GROUPS}),json.dumps(dict(A=dict(r=-.3,version="v")))))
    assert len(demo_context_samples(c,c,c,5950))==59
    data=demo_context_samples(c,c,c,7000)
    assert len(data)==61 and sum(r["orig"]==0 for r in data)==60
    fit_cohort(c,7000,data,"mt5_demo");c.commit();c.close()
    c=sqlite3.connect(tmp_path/"context.db")
    def verdict(t):return contextual_candidates(c,arm,"B",[1.],-.3,t,"v")
    assert "demo_candidates" not in verdict(7000)
    vote=verdict(7001)
    assert not vote["trained"] and list(vote["demo_candidates"])==["crypto-bracket-v2"]
    assert vote["demo_candidates"]["crypto-bracket-v2"]["r"]>0
    c.close()

def test_adaptive_protection_and_ratchet():
    from evolution.demo_live import protection_check
    from types import SimpleNamespace
    for d in (-1,1):
        p=dict(side="BUY" if d==1 else "SELL",stop_loss=100-d,take_profit=100+2*d)
        pos=SimpleNamespace(sl=100+.5*d,tp=p["take_profit"])
        result=protection_check(p,[pos],{})
        assert result["status"]=="reduced_risk"
        assert protection_check(p,[],result)==result
        pos.sl=100
        assert protection_check(p,[pos],result)["status"]=="increased_risk"
        pos.sl=0
        assert protection_check(p,[pos],result)["status"]=="missing"
        pos.sl=100;pos.tp=100+d
        assert protection_check(p,[pos],{})["status"]=="target_changed"

def test_gap_does_not_become_return():
    ix=pd.date_range("2026-01-01",periods=110,freq="5min",tz="UTC")
    raw={}
    for j,s in enumerate(CRYPTOS):
        x=100+np.sin(np.arange(110)/(2+j))+np.arange(110)*.01
        raw[s]=pd.DataFrame(dict(close=x,open=x-.1,low=x-.2,high=x+.2,spread=1,tick_volume=2),index=ix).drop(ix[-20])
    f=market_frame(raw,ix[-2].value//1000000)
    assert f["instruments"]["SOLUSD"]["missing_m5"]==1
    assert f["leader"] in CRYPTOS

def test_paired_seal_and_duplicate():
    from .market_intelligence import resolve_choices,scorecard
    import json
    c=sqlite3.connect(":memory:");init_context(c)
    c.execute("create table smart_paths(id,policy,entry_ms,end_ms,net_unit,risk_unit,fee,state,side,entry)")
    for i in (1,2):
        c.execute("insert into smart_paths values(?,'TIME60',20,30,?,2,.02,'TIME60',1,100)",(str(i),2*i-3))
    plan=json.dumps(dict(candidates=[dict(id="1"),dict(id="2")],original="1",selection="2"))
    for k in (10,20):c.execute("insert into adaptive_choices values('SOLUSD',?,?,?,null)",(k,k,plan))
    resolve_choices(c,40);resolve_choices(c,50)
    a,b=[json.loads(r[0]) for r in c.execute("select outcome from adaptive_choices order by bound")]
    assert b["excluded"] and scorecard([a,b])["increment_r"]==1 and a["converted"]

def test_adaptive_review_purges_overlap_and_waits_for_60():
    from .market_intelligence import review_selection
    import json
    c=sqlite3.connect(":memory:");init_context(c)
    u=dict(id="a",arm="SOLUSD/pullback/M15",scenario=dict(conflict=True),r=.1,viable=True)
    for i in range(60):
        c.execute("insert into adaptive_choices values(?,?,?,?,?)",("SOLUSD",i*10,i*10+1,json.dumps(dict(candidates=[u])),json.dumps(dict(end=i*10+20,values=dict(a=.5),base_r=.1))))
    review_selection(c,610)
    assert not c.execute("select * from adaptive_reviews").fetchall()
    review_selection(c,620);review_selection(c,630)
    rows=c.execute("select fit from adaptive_reviews").fetchall()
    assert len(rows)==1 and json.loads(rows[0][0])["train"]==43

def test_phase_future_and_nonexclusive():
    from .market_intelligence import phase_metrics
    ix=pd.date_range("2026-01-01",periods=65,freq="5min",tz="UTC")
    x=np.arange(65)+100.
    b=pd.DataFrame(dict(close=x,high=x+.2,low=x-.3,open=x-.1),index=ix)
    t=ix[-2].value//1000000
    p=phase_metrics(b,t)
    b.loc[ix[-2]:,:]=-2000
    assert p==phase_metrics(b,t)
    assert "ruptura" in p["flags"] and "sobreextension" in p["flags"]
    assert p["resistance"] is None

def test_phase_paired_targets_require_coverage():
    from .market_intelligence import phase_targets
    q=np.array([(i*30000,100.+min(i*.1,2.1),100.1+min(i*.1,2.1)) for i in range(121)],
        dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])
    p=dict(ms=0,bid=100.,ask=100.1,side=1,entry=100.1,stop=99.1,mid=100.05,unit=1.1,fee=.01)
    s=dict(trade_tick_size=.01,point=.01,trade_contract_size=1)
    y=phase_targets(p,q,s)
    assert y["1.6"]["hit"] and not y["3"]["hit"]
    assert phase_targets(p,q[1:],s) is None
    assert phase_targets(p,q[:-2],s) is None

def test_phase_review_threshold_and_purging():
    from .market_intelligence import phase_review,TARGETS
    import json
    c=sqlite3.connect(":memory:");init_context(c)
    plan=dict(phase_trial=dict(options=[dict(target="1.6",bucket="arm",id="k")]))
    for i in range(60):
        y=dict(phase=dict(available_ms=i*100+250,net_r=dict(A=.1),paths=dict(k={k:dict(r=.2,hit=True) for k in TARGETS})))
        c.execute("insert into adaptive_choices values(?,?,?,?,?)",("X",100*i,100*i+1,json.dumps(plan),json.dumps(y)))
    phase_review(c,6150)
    assert not c.execute("select * from phase_reviews").fetchall()
    phase_review(c,6151);phase_review(c,6251)
    rows=c.execute("select fit from phase_reviews").fetchall()
    assert len(rows)==1
    fit=json.loads(rows[0][0])
    assert fit["train"]==43 and not fit["execution"] and fit["test"]==15
