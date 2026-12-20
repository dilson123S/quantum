import numpy as np
from types import SimpleNamespace
from evolution23.lifecycle import M,policy_exit,simulate

def ticks(times,prices):
    return np.array(list(zip(times,prices,[x+.1 for x in prices])),dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])

def test_stops_preempt_extension_and_trailing_never_widens():
    q=ticks([1,M,5*M+1,8*M,61*M],[100,101,102,100.9,103])
    ctx=lambda _:dict(favorable=True,intact=True,atr=1)
    assert policy_exit("ATR_TRAIL",q,0,100,1,98,108,1,1,ctx,61*M)==(3,"protected_stop")
    q=ticks([1,60*M,61*M],[100,99,97])
    assert policy_exit("EXTEND180",q,0,100,1,98,108,1,1,ctx,61*M)==(2,"protected_stop")

def test_deadline_and_no_future_bar():
    q=ticks([1,60*M,90*M+50],[100,101,102])
    seen=[]
    def ctx(bar):
        seen.append(bar)
        return dict(favorable=True,intact=True,atr=1)
    assert policy_exit("EXTEND90",q,0,100,1,90,110,1,1,ctx,100*M)==(2,"time")
    assert max(seen)<60*M
    assert policy_exit("TIME60",q,0,100,1,90,110,1,1,ctx,100*M)==(1,"time")

def test_short_uses_ask_and_no_retroactive_confirmation():
    q=ticks([1,5*M+1,60*M+1],[100,100,100])
    r=dict(packet=dict(stop_loss=105,take_profit=90),volume=1,entry_time_ms=0,diagnostics=dict(executed_price=100))
    out=simulate(q,r,dict(side=-1),lambda _:dict(favorable=False,intact=True,atr=1),
        SimpleNamespace(trade_contract_size=1,volume_step=.1,volume_min=.1),True,61*M)
    assert out["TIME60"][1]==-.1 and out["CONFIRM"][1]==0 and out["ONE_CORRELATED"][1]==0

def test_missing_native_bar_only_excludes_context_dependent_alternatives():
    from evolution23.lifecycle import MissingClosedContext
    def gap(bar):
        raise MissingClosedContext(bar)
    q=ticks([1,5*M+1,60*M+1],[100,100,100])
    r=dict(packet=dict(stop_loss=105,take_profit=90),volume=1,entry_time_ms=0,diagnostics=dict(executed_price=100))
    result=simulate(q,r,dict(side=-1),gap,SimpleNamespace(trade_contract_size=1,volume_step=.1,volume_min=.1),False,61*M)
    assert result["CONFIRM"][1] is None and result["ATR_TRAIL"][2]["unpriced_reason"]=="missing_closed_context"
    assert result["TIME60"][1]==-.1 and result["ABSTAIN"][1]==0

def test_advice_score_uses_first_post_seal_mark_and_respects_broker_exit():
    from evolution23.lifecycle import score_advice
    ms=np.array([100,101,102]);marks=np.array([105.,99.,110.])
    out=score_advice("PROTECT",ms,marks,None,102,102,5.,1,1,95.,100.)
    assert out==(-6.,101)
    assert score_advice("PROTECT",ms,marks,101,101,101,-4.,1,1,95.,100.)==(-4.,101)
    assert score_advice("CLOSE",ms,marks,None,102,102,5.,1,1,95.,100.)==(0.,100)
    assert score_advice("REASSESS",ms,marks,None,102,102,5.,1,1,95.,100.)==(None,102)


def test_shared_episodes_purge_transitive_overlap_and_require_compatible_peers():
    from evolution23.lifecycle import _shared_episodes, _shared_fit, _shared_score
    def row(i,arm,y,start,end):
        return dict(seal=start,end=end,ticket=i,arm=arm,market="crypto",r=y,forecast=0.,net_usd=y*10)
    overlaps=[row(i,"SOL",1.,start,end) for i,(start,end) in enumerate([(1,3),(3,6),(5,9),(10,11)])]
    assert list(map(len,_shared_episodes(overlaps)))==[3,1]
    blocks=[[row(i,"SOL",.1,i,i),row(i+100,"ETH",.2,i,i)] for i in range(30)]
    a,b=_shared_fit(blocks,"SOL","market","crypto")
    assert 0 < a < b < .2
    for block in blocks:
        block[1]["r"]=-1.
    assert _shared_fit(blocks,"SOL","market","crypto") is None
    scored=_shared_score(blocks,"SOL","market","crypto",(-.1,.2))
    assert scored["entries"]==30 and scored["net_usd"]==30
    assert scored["additional_gain_r"]>0 and scored["forgone_gain_r"]==0


def test_shared_coverage_counts_one_broker_fill_and_separates_policies(tmp_path,monkeypatch):
    import json,sqlite3
    from evolution23 import lifecycle,experience
    path=tmp_path/"memory.db"
    mem=sqlite3.connect(path)
    experience.initialize(mem)
    for key,ticket,policy in (("a",10,"TIME60"),("alias",10,"TIME60"),("b",11,"crypto-bracket-v2")):
        reason="eligible_crypto_demo_calibration" if policy=="TIME60" else "eligible_crypto_bracket_calibration"
        experience.record(mem,source="evolution",key=key,origin="mt5_demo_fill",symbol="SOLUSD",
            strategy="SOLUSD/pullback/M5",signal=1,seal=2,entry=3,end=5,state="CLOSED",accepted=True,
            eligible=True,reason=reason,version="v",decision="accepted",features=dict(market="crypto",strategy="pullback",minutes=5,eff=.5),
            pred=dict(version="v",expected_r=-.1),cost={},out=dict(net=-1,risk=10,crypto_calibration=dict(policy=policy),
            broker_report=dict(entry_deals=[ticket])))
    mem.commit()
    mem.close()
    monkeypatch.setattr(lifecycle,"DB",path)
    with sqlite3.connect(":memory:") as life:
        for _ in range(2):
            lifecycle.shared_review(life)
        snapshots=list(life.execute("select n,payload from shared_reviews"))
        assert len(snapshots)==2
        assert all(n==json.loads(v)["non_overlapping_intervals"]==1 for n,v in snapshots)


def test_shared_review_ignores_legacy_infeasible_split(tmp_path,monkeypatch):
    import json, sqlite3
    from evolution23 import lifecycle,experience
    path=tmp_path/"memory.db"
    mem=sqlite3.connect(path);experience.initialize(mem)
    for i in range(71):
        experience.record(mem,source="rejection_reference",key=str(i),origin="prospective_hypothetical",
            symbol="SOLUSD",strategy="SOLUSD/pullback/M5",signal=i,seal=i,entry=i,end=100,
            state="MATURE",accepted=False,eligible=True,reason="virtual_reference",version="v",
            decision="virtual",features=dict(market="crypto",strategy="pullback",minutes=5,eff=.5),
            pred=dict(version="v",expected_r=.1),cost={},
            out=dict(net=1,risk=2,target="SLTP",exit_reason="TP",mfe=1,mae=0))
    mem.commit()
    monkeypatch.setattr(lifecycle,"DB",path)
    name="virtual_rejection_per_lot/SLTP/v"
    with sqlite3.connect(":memory:") as life:
        lifecycle.shared_review(life)
        life.execute("insert into shared_reviews values(?,?,?)",(name,71,'{"train_blocks":1,"selection_blocks":0,"test_blocks":1}'))
        lifecycle.shared_review(life)
        frozen=json.loads(life.execute("select payload from shared_reviews where arm=?",(name+"/coverage",)).fetchone()[0])
        assert frozen["next_review"]==60 and not frozen["independent_split_feasible"]
        mem.execute("update experiences set sealed_ms=10*cast(id as integer), end_ms=10*cast(id as integer)+1")
        mem.commit()
        lifecycle.shared_review(life);lifecycle.shared_review(life)
        fit=json.loads(life.execute("select payload from shared_reviews where arm=?",(name,)).fetchone()[0])
        assert fit["reviewed_ms"] and (fit["train_blocks"],fit["selection_blocks"],fit["test_blocks"])==(42,14,15)
        assert life.execute("select count(*) from shared_reviews where arm=?",(name,)).fetchone()[0]==1
    mem.close()


def test_diagnosis_uses_only_pre_entry_evidence():
    from evolution23.experience import diagnose
    pred=dict(expected_r=-.2,shadow_confirmations=dict(confirmations=dict(aligned_BTC=False)))
    broker=dict(entry_time_ms=100,entry_deals=[4],exit_reasons=[4])
    facts=diagnose({}, {}, dict(net=-2),99,"CLOSED",broker,pred)
    assert facts["causas_comprobadas"]==[] and "stop_loss_confirmado_MT5" in facts["hechos"]
    assert facts["evidencia_previa"]["confirmaciones_ausentes"]==["aligned_BTC"]
    assert not diagnose({}, {}, dict(net=-2),100,"CLOSED",broker,pred)["evidencia_previa"]


def test_objective_selection_precedes_final_scoring():
    from evolution23.lifecycle import validate_objectives
    def sample(arm,y):
        return dict(arm=arm,market="crypto",family="momentum",global_scope="demo",symbol=arm,tf=5,
                    regime="trend",labels={"expectancy_net_r":y})
    train=[[sample("SOL",0.),sample("XRP",.2)] for _ in range(30)]
    selection=[[sample("SOL",.04)] for _ in range(12)]
    final=[[sample("SOL",-.5)] for _ in range(12)]
    review=validate_objectives(train,selection,final)
    assert len(review)==1 and review[0]["arm"]=="SOL"
    assert 0 < review[0]["candidate_mean"] < .2
    assert review[0]["test_lower_mse_gain"]<0 and not review[0]["supported"]
