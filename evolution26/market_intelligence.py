"""Prospective crypto context, sealed before virtual and demo fills. No transport."""
from collections import defaultdict
import json
import math
import numpy as np
import pandas as pd
from .feed import CRYPTOS,mt,bars,dt,now
from .router import resample

M=60000
GROUPS=("A","B","C","D","E")
REACH=(.5,.8,.96,1.2,1.36,1.6,2.)
TARGET_ARMS=("A","B","C","D","E")
def encode(v):
    def scalar(value):
        if isinstance(value,(np.bool_,np.integer,np.floating)):return value.item()
        raise TypeError(f"Unsupported JSON value: {type(value).__name__}")
    return json.dumps(v,allow_nan=False,sort_keys=True,default=scalar)

# Joint virtual target comparisons. The signal producer only seals forecasts; the
# independent observer prices an entry from a later tick, including after restarts.
def reach_scopes(arm, side, regime, phase):
    symbol,family,tf=arm.split("/")
    base=f"virtual_crypto_bracket/{family}/{tf}/{int(side)}/{regime}/{phase}"
    return (base+"/"+symbol,base)

def joint_plan(c,f,vote,frame,phase,quote,spec,bound):
    from .feed import FEE_RATE
    sym=f["symbol"];side=int(f["side"]);arm=f["arm"]
    local=(frame or {}).get("instruments",{}).get(sym,{})
    regime=local.get("regime","unknown");stage=phase.get("phase","unknown")
    scopes=reach_scopes(arm,side,regime,stage)
    fit=None;scope=None
    for scope in scopes:
        row=c.execute("select n,seal,fit from reach_reviews where scope=? and seal<? order by n desc limit 1",(scope,bound)).fetchone()
        if row:
            candidate=json.loads(row[2])
            if candidate["calibrated"]:
                fit=dict(candidate,n=row[0],seal=row[1]);break
    forecasts={str(r):{"p_before_sl":None,"net_R":None,"interval":None} for r in REACH}
    if fit:forecasts={k:dict(value) for k,value in fit["targets"].items()}
    winner=max(forecasts,key=lambda k:forecasts[k]["net_R"]) if fit and fit["economic_holdout"] else None
    entry=(quote or {}).get("ask" if side==1 else "bid")
    unit=f["dist"]*spec.trade_contract_size if spec else None
    fee=entry*spec.trade_contract_size*FEE_RATE if entry and spec else None
    carry=None
    if spec and entry:
        from evolution.bracket_pilot import funding_unit
        try:carry=funding_unit(mt,spec,"BUY" if side==1 else "SELL",entry+2*f["dist"])
        except ValueError:pass
    if fit and unit and fee is not None:
        for k,v in forecasts.items():
            prob=v["p_before_sl"]
            win=float(k)-fee/unit
            loss=-1-(fee+2*spec.point*spec.trade_contract_size)/unit
            v["quoted_ev_before_carry_R"]=prob*win+(1-prob)*loss
            v["quoted_ev_rollover_stress_R"]=None if carry is None else v["quoted_ev_before_carry_R"]-3*carry/unit
        if winner and (carry is None or forecasts[winner]["quoted_ev_rollover_stress_R"]<=0):winner=None
    else:winner=None
    correlations=(frame or {}).get("correlations",{}).get(sym,{})
    incumbents=[]
    # Same-close comparisons already live in opportunity_groups. Here record the
    # incumbent that was actually observable at the later, staggered decision.
    for prior,other,oldside,oldarm,last_tick in c.execute("""select j.id,p.symbol,p.side,j.arm,p.last_tick from joint_targets j
        join smart_paths p on p.id=j.id and p.policy='JT_A' where p.state='OPEN' and j.bound<? and p.symbol!=?
        and p.last_tick>=? order by j.seal,j.id""",(bound,sym,bound-60000)):
        rho=correlations.get(other)
        if rho is not None and side*oldside*rho>=.7:
            incumbents.append(dict(id=prior,arm=oldarm,symbol=other,signed_rho=side*oldside*rho,last_tick=last_tick))
    return dict(version="reach-bracket-v1",authority="consultative",origin="prospective_virtual",symbol=sym,arm=arm,
        demo_key=f"demo:crypto:{sym}:{bound}",side=side,tf=int(f["minutes"]),distance=f["dist"],
        strategy=f["strategy"],phase=phase,regime=regime,original_expected_r=vote.get("expected_r"),
        scenario=vote.get("adaptive"),entry_thesis=vote.get("entry_thesis"),entry_quote=quote,
        confirmations=vote.get("shadow_confirmations"),context_frame_available=bool(frame),
        exposure=(frame or {}).get("exposure"),correlations=correlations,correlated_incumbents=incumbents,
        timing_comparison="entry_trials by symbol/bound",scopes=scopes,
        modeled_fee_unit=fee,carry_daily_debit_unit=carry,targets=forecasts,
        p_direction=fit["p_direction"] if fit else None,p_continuation=fit["p_continuation"] if fit else None,
        p_economic_reversal=fit.get("p_economic_reversal") if fit else None,
        uncertainty="holdout_checked" if fit else "insufficient_calibrated_evidence",
        model_scope=scope if fit else None,model_seal=fit["seal"] if fit else None,
        e_multiple=float(winner) if winner else None,e_fallback=None if winner else "original",
        payoff_scenarios={str(r):dict(win_before_carry_R=r-fee/unit,loss_before_carry_R=-1-(fee+2*spec.point*spec.trade_contract_size)/unit,
            one_day_debit_R=carry/unit if carry is not None else None) for r in REACH} if fee is not None and unit and unit>0 else {})

def joint_reviews(c,at):
    """One observation per connected time block, shared only within compatible cohorts."""
    samples=defaultdict(list)
    censored=defaultdict(list)
    for start,plan in c.execute("select fill_ms,plan from joint_targets where state in ('incomplete','tracking') and fill_ms<?",(at,)):
        for scope in json.loads(plan)["scopes"]:censored[scope].append(start)
    for arm,start,end,plan,out in c.execute("select arm,fill_ms,completed,plan,outcome from joint_targets where state='mature' and completed<? order by fill_ms,id",(at,)):
        p=json.loads(plan);y=json.loads(out)
        for scope in p["scopes"]:samples[scope].append((start,end,y))
    for scope,rows in samples.items():
        blocks=[];bound=-1
        for start,end,y in rows:
            if start>bound:blocks.append([])
            blocks[-1].append(y);bound=max(bound,end)
        n=len(blocks)
        prev=c.execute("select max(n) from reach_reviews where scope=?",(scope,)).fetchone()[0]
        if n<60 or prev is not None and n-prev<30:continue
        cut=3*n//4;train,test=blocks[:cut],blocks[cut:]
        def values(blocks,fn):
            groups=[[v for y in group if (v:=fn(y)) is not None] for group in blocks]
            return np.array([np.mean(g) for g in groups if g],dtype=float)
        targets={};passes=True
        def calibrated(train_y,test_y):
            if len(train_y)<25 or len(test_y)<10:return False
            prob=float(train_y.mean())
            return 0<prob<1 and abs(prob-test_y.mean())<=.10
        for r in REACH:
            k=str(r);leg="R"+k
            train_y=values(train,lambda y:y["legs"][leg]["hit"])
            test_y=values(test,lambda y:y["legs"][leg]["hit"])
            prob=float(train_y.mean());passes=passes and calibrated(train_y,test_y)
            # Hoeffding interval on bounded independent block means.
            width=math.sqrt(math.log(40)/(2*len(train_y)))
            targets[k]=dict(p_before_sl=prob,interval=[max(0.,prob-width),min(1.,prob+width)],
                net_R=float(values(train,lambda y:y["legs"][leg]["r"]).mean()),
                holdout_frequency=float(test_y.mean()),holdout_brier=float(np.mean((test_y-prob)**2)))
        choice=max(targets,key=lambda k:targets[k]["net_R"])
        delta=values(test,lambda y:y["legs"]["R"+choice]["r"]-y["legs"]["A"]["r"])
        probs={}
        for label in ("direction","continuation","economic_reversal"):
            tr=values(train,lambda y:y.get(label));te=values(test,lambda y:y.get(label))
            probs["p_"+label]=float(tr.mean()) if calibrated(tr,te) else None
        missing=sum(t<=rows[-1][0] for t in censored[scope])
        censor_bound=missing/(len(test)+missing)
        for value in targets.values():
            lo,hi=value["interval"]
            value["interval"]=[max(0.,lo-censor_bound),min(1.,hi+censor_bound)]
        robust=all(abs(v["p_before_sl"]-v["holdout_frequency"])+censor_bound<=.10 for v in targets.values())
        result=dict(targets=targets,**probs,calibrated=bool(passes and robust),censored_or_pending=missing,
                    economic_holdout=bool(np.mean(delta)>0 and np.median(delta)>0),
                    incremental_holdout_R=float(np.mean(delta)),blocks=n,train=cut,test=n-cut,authority="consultative")
        c.execute("insert or ignore into reach_reviews values(?,?,?,?)",(scope,n,at,encode(result)))


def setup(c):
    c.executescript("""
    create table if not exists joint_targets(id text primary key,arm text,bound integer,seal integer,plan text,
        state text,fill_ms integer,completed integer,outcome text);
    create index if not exists joint_state on joint_targets(state,seal);
    create table if not exists joint_equity(day integer,policy text,stamp integer,peak real,drawdown real,
        samples integer,gaps integer,primary key(day,policy));
    create table if not exists reach_reviews(scope text,n integer,seal integer,fit text,primary key(scope,n));
    create table if not exists phase_reviews(bucket text,n integer,seal integer,fit text,primary key(bucket,n));
    create table if not exists adaptive_reviews(segment text,n integer,seal integer,fit text,primary key(segment,n));
    create table if not exists adaptive_paths(symbol text,bound integer,side integer,seal integer,setup text,fill text,result text,primary key(symbol,bound,side));
    create table if not exists adaptive_choices(symbol text,bound integer,seal integer,plan text,outcome text,primary key(symbol,bound));
    create table if not exists frame_errors(bound integer primary key,at integer,error text);
    create table if not exists market_frames(bound integer primary key,seal integer,data text);
    create table if not exists context_votes(id text primary key,bound integer,seal integer,symbol text,arm text,inputs text,votes text);
    create table if not exists context_reviews(scope text,model text,n integer,seal integer,fit text,primary key(scope,model,n));
    create table if not exists opportunity_groups(bound integer primary key,seal integer,plan text,outcome text);
    """)


def joint_metrics(c,start,stop):
    """Paired, prospective outcomes only. Count a market episode once per policy."""
    if not c.execute("select 1 from sqlite_master where name='joint_targets'").fetchone():return {}
    rows=c.execute("select arm,bound,seal,plan,outcome,completed from joint_targets where completed>=? and completed<? order by seal,id",(start,stop)).fetchall()
    from evolution.demo_live import CRYPTO_PRIORITY
    picked={}
    for arm,bound,seal,plan,out,end in rows:
        sym=arm.split("/")[0]
        if arm not in CRYPTO_PRIORITY.get(sym,()):continue
        rank=CRYPTO_PRIORITY[sym].index(arm)
        # A lower priority candidate must not replace an earlier unresolved canonical opportunity.
        choice=c.execute("select arm from joint_targets where bound=? and arm like ?",(bound,sym+"/%")).fetchall()
        if any(a in CRYPTO_PRIORITY[sym][:rank] for a, in choice):continue
        picked[sym,bound]=(json.loads(plan),json.loads(out))
    report={}
    for k in TARGET_ARMS:
        pairs=[]
        for plan,out in picked.values():
            leg=out["legs"][k];a=out["legs"]["A"]
            if leg["r"] is not None and a["r"] is not None:pairs.append((leg,a,plan))
        pairs.sort(key=lambda x:x[0]["end"])
        val=np.array([leg["r"] for leg,a,p in pairs]);base=np.array([a["r"] for leg,a,p in pairs])
        eq=np.cumsum(np.r_[0.,val]);loss=-val[val<0].sum()
        report[k]=dict(n=len(pairs),net_R=float(val.sum()),expected_R=float(val.mean()) if len(val) else None,
            profit_factor=float(val[val>0].sum()/loss) if loss else None,realized_drawdown_R=float(max(np.maximum.accumulate(eq)-eq)),
            profitable_captured=int(sum(val>0)),profitable_missed_vs_A=int(sum((base>0)&(val<=0))),
            losses_to_gains=int(sum((base<0)&(val>0))),gains_sacrificed_R=float(np.maximum(0,base[val<base]-np.maximum(0,val[val<base])).sum()),
            incremental_target_R=float((val-base).sum()),frequency_per_day=len(pairs)*86400000/max(1,stop-start),
            max_intratrade_giveback_R=max((leg["floating_drawdown_unit"]/leg["risk_unit"] for leg,a,p in pairs if leg.get("risk_unit") and leg["floating_drawdown_unit"] is not None),default=None))
    directions=[];reach=[];continuations=[]
    for p,y in picked.values():
        for key,lab,dst in (("p_direction","direction",directions),("p_continuation","continuation",continuations)):
            if p[key] is not None and y[lab] is not None:dst.append((p[key],y[lab]))
        for r in REACH:
            pred=p["targets"][str(r)]["p_before_sl"];lab=y["legs"]["R"+str(r)]["hit"]
            if pred is not None and lab is not None:reach.append((pred,lab))
    def quality(pairs):
        return dict(n=len(pairs),brier=float(np.mean([(a-b)**2 for a,b in pairs])) if pairs else None,
                    accuracy=float(np.mean([(a>=.5)==bool(b) for a,b in pairs])) if pairs else None)
    exposure=[];used=set()
    for p,y in picked.values():
        if y["legs"]["A"]["r"] is None:continue
        current_id=p["arm"]+"/"+p["demo_key"].rsplit(":",1)[1]
        if current_id in used:continue
        for incumbent in p.get("correlated_incumbents",[]):
            if incumbent["id"] in used:continue
            old=c.execute("select outcome from joint_targets where id=? and completed<?",(incumbent["id"],stop)).fetchone()
            if not old or not old[0]:continue
            prior=json.loads(old[0])["legs"]["A"]
            bound=int(p["demo_key"].rsplit(":",1)[1])
            current=c.execute("select seal from joint_targets where arm=? and bound=?",(p["arm"],bound)).fetchone()
            if prior["r"] is None or not current or prior["end"]<=current[0]:continue
            second=y["legs"]["A"]["r"];first=prior["r"]
            exposure.append(dict(first=incumbent["id"],second=p["arm"]+"/"+str(bound),rho=incumbent["signed_rho"],
                both_R=first+second,keep_incumbent_R=first,reserved_half_each_R=(first+second)/2,
                marginal_second_R=second))
            used.update((incumbent["id"],p["arm"]+"/"+str(bound)));break
    drawdowns=list(c.execute("""select day,policy,drawdown,samples,gaps from joint_equity
        where day between ? and ? order by day,policy""",((start-18000000)//86400000,(stop-1-18000000)//86400000)))
    return dict(policies=report,direction=quality(directions),continuation=quality(continuations),reach=quality(reach),exposure=exposure,
        daily_equity=drawdowns,
        mature_eligible=c.execute("select count(*) from joint_targets where state='mature' and completed>=? and completed<?",(start,stop)).fetchone()[0],
        reviews=c.execute("select count(*) from reach_reviews where seal>=? and seal<?",(start,stop)).fetchone()[0])

def market_frame(raw,bound):
    series={}
    info={}
    for sym in CRYPTOS:
        b=raw[sym]
        b=b.loc[b.index<pd.Timestamp(bound,unit='ms',tz='UTC')]
        if len(b)<60 or b.index[-1]!=pd.Timestamp(bound-5*M,unit='ms',tz='UTC') or not b.index.is_unique or not b.index.is_monotonic_increasing:
            raise ValueError("incomplete_M5_"+sym)
        # Never treat a gap as a five-minute return. Use actual endpoint closes.
        b=b.asfreq("5min")
        returns=b.close.pct_change(fill_method=None)
        series[sym]=returns.tail(48)
        mom={}
        for n in (5,15,30,60):
            cut=bound//(n*M)*(n*M)
            last=pd.Timestamp(cut-5*M,unit="ms",tz="UTC")
            a,z=(b.close.get(t) for t in (last,last-pd.Timedelta(minutes=3*n)))
            mom[str(n)]=float(100*(a/z-1)) if a and z and np.isfinite([a,z]).all() else None
        if mom["5"] is None:raise ValueError("missing_M5_endpoint_"+sym)
        s=b.iloc[-1];spread=s.high-s.low
        vol=returns.tail(12).std()
        prior=returns.iloc[-49:-12].std()
        ratio=float(vol/prior) if prior>0 else None
        if ratio is None or not np.isfinite(ratio):raise ValueError("missing_volatility_"+sym)
        info[sym]=dict(phase_metrics=phase_metrics(raw[sym],bound),momentum=mom,vol_pct=float(vol*100),vol_ratio=ratio,
            regime="expansion" if ratio>1.25 else "contraction" if ratio<.8 else "normal",
            missing_m5=int(b.close.tail(60).isna().sum()),contradiction=None if mom["60"] is None else mom["5"]*mom["60"]<0,upper_wick=float((s.high-max(s.close,s.open))/spread) if spread else 0.,
            lower_wick=float((min(s.close,s.open)-s.low)/spread) if spread else 0.)
    corr=pd.DataFrame(series).corr(min_periods=40)
    if not np.isfinite(corr.to_numpy()).all():raise ValueError("incomplete_correlations")
    breadth=float(np.mean([np.sign(v["momentum"]["5"]) for v in info.values()]))
    for sym,v in info.items():
        v["relative_btc"]={k:None if x is None or info["BTCUSD"]["momentum"][k] is None else x-info["BTCUSD"]["momentum"][k] for k,x in v["momentum"].items()}
        v["diverges"]=v["momentum"]["5"]*breadth<0
    leader=max(info,key=lambda s:info[s]["momentum"]["5"])
    return dict(instruments=info,correlations=corr.to_dict(),breadth=breadth,leader=leader,
        complete=all(None not in v["momentum"].values() for v in info.values()),
        shared_impulse=abs(breadth)>=.75)

def snapshot(bound):
    data=market_frame({s:bars(s,mt.TIMEFRAME_M5,dt(bound-12*60*M),dt(bound-1)) for s in CRYPTOS},bound)
    positions=mt.positions_get()
    if positions is None:raise ValueError("inventory_unknown")
    data["exposure"]={s:0. for s in CRYPTOS};data["quotes"]={}
    for s in CRYPTOS:
        q=mt.symbol_info_tick(s);spec=mt.symbol_info(s)
        if not spec or not q or not (0<=now()-q.time_msc<30000 and q.ask>=q.bid>0):raise ValueError("quote_"+s)
        data["quotes"][s]=dict(ms=q.time_msc,bid=q.bid,ask=q.ask,tick_size=spec.trade_tick_size,spread=q.ask-q.bid,minimum=spec.volume_min,step=spec.volume_step)
        for p in positions:
            if p.symbol==s:
                data["exposure"][s]+=(1 if p.type==mt.POSITION_TYPE_BUY else -1)*p.volume*spec.trade_contract_size*(q.ask+q.bid)/2
    data["equity"]=mt.account_info().equity
    return data

def vectors(frame,sym,f,original):
    side=f["side"];v=frame["instruments"][sym]
    base=[1.,original,f["eff"],math.log2(f["minutes"]/5),int(f["eff"]>.42)]+[float(sym==s) for s in CRYPTOS[1:]]
    btc=[side*x for x in (frame["instruments"]["BTCUSD"]["momentum"][str(n)] for n in (5,15,30,60))]
    multi=[side*v["momentum"][str(n)] for n in (5,15,30,60)]+[side*v["relative_btc"]["15"],int(v["contradiction"]),v["vol_ratio"],v["upper_wick"] if side>0 else v["lower_wick"],side*frame["breadth"],int(v["diverges"])]
    corr=[frame["correlations"][sym][s] for s in CRYPTOS]
    exposure=[side*frame["exposure"][s]/frame["equity"] for s in CRYPTOS]
    risk=corr+exposure+[sum(a*b for a,b in zip(corr,exposure)),frame["quotes"][sym]["spread"]/f["dist"]]
    return dict(A=base,B=base+btc,C=base+multi,D=base+risk,E=base+btc+multi+risk)

def scopes(arm):
    sym,family,tf=arm.split("/")
    return ("general","symbol/"+sym,"family/"+family,"time/"+tf,"specialist/"+arm,"hybrid/"+arm)

def predict(c,scope,group,x,original,bound,*,transfer_arm=None):
    if group=="A":return dict(r=original,version="frozen",trained=False)
    row=c.execute("select n,fit from context_reviews where scope=? and model=? and seal<? order by n desc limit 1",(scope,group,bound)).fetchone()
    if not row:return dict(r=original,version="awaiting_evidence",trained=False)
    fit=json.loads(row[1])
    if transfer_arm and transfer_arm not in fit.get("supported_arms",[]):
        return dict(r=original,version="insufficient_transfer_evidence",trained=False)
    delta=float(np.dot(x,fit["beta"]))
    return dict(r=original+delta,version=f"{scope}/{group}/{row[0]}",trained=True)

def contextual_candidates(c,arm,k,x,original,bound,version):
    """Keep advisory forecasts in their own provenance, target and frozen feature version."""
    family,tf=arm.split("/")[1:]
    prefix=f"virtual/TIME60/{version}/"
    vote=predict(c,prefix+"specialist/"+arm,k,x,original,bound)
    if k!="A":
        # The pooled forecast is recorded alongside the individual challenger.
        # It cannot replace its vote or authorize an entry.
        pool=predict(c,prefix+f"family/{family}/{tf}",k,x,original,bound,transfer_arm=arm)
        if pool["trained"]:vote["family_candidate"]=pool
        for policy in ("TIME60","crypto-bracket-v2","SOL-M15-bracket-v1"):
            base=original if policy=="TIME60" else 0.
            trial=predict(c,f"demo/{policy}/{version}/specialist/{arm}",k,x,base,bound)
            if trial["trained"]:vote.setdefault("demo_candidates",{})[policy]=trial
    return vote

def frame_for(c,bound):
    row=c.execute("select data from market_frames where bound=?",(bound,)).fetchone()
    if not row:
        frame=snapshot(bound);seal=now()
        if not bound<=seal<bound+180000:return
        prior=c.execute("select data from market_frames where bound=?",(bound-5*M,)).fetchone()
        prev=json.loads(prior[0]) if prior else {}
        frame["rotation"]=frame["leader"]!=prev["leader"] if prev.get("leader") else None
        for sym,v in frame["instruments"].items():
            v["correlation_change"]={k:x-prev["correlations"][sym][k] for k,x in frame["correlations"][sym].items()} if prev else {}
            v["independent"]=all(abs(x)<.4 for k,x in frame["correlations"][sym].items() if k!=sym)
            prior_regime=json.loads(prior[0])["instruments"][sym]["regime"] if prior else None
            v["regime_changed"]=None if prior_regime is None else v["regime"]!=prior_regime
        c.execute("insert into market_frames values(?,?,?)",(bound,seal,encode(frame)))
    else:frame=json.loads(row[0])
    return frame

def seal_vote(c,frame,bound,f,o,key):
    original=o.get("expected_r")
    if not frame or not frame.get("complete",True):return
    arm=f["arm"];sym=f["symbol"];x=vectors(frame,sym,f,original)
    votes={k:(contextual_candidates(c,arm,k,x[k],original,bound,o.get("version")) if original is not None else
              dict(r=None,version="missing_original_forecast",trained=False)) for k in GROUPS}
    votes["A"]["version"]=o.get("version")
    seal=now()
    if bound<=seal<bound+180000:
        c.execute("insert or ignore into context_votes values(?,?,?,?,?,?,?)",(key,bound,seal,sym,arm,encode(x),encode(votes)))

def rank_simultaneous(chosen,frame):
    """Equal-weight ordinal ranks, sealed across permitted specialist candidates."""
    values=list(chosen.values())
    for u in values:
        risks=[frame["correlations"][u["symbol"]][v["symbol"]]*u["side"]*v["side"] for v in values if v!=u]
        u["factors"]["diversification"]=-max([0.,*risks])
    eligible=[u for u in values if all(isinstance(x,(int,float)) and math.isfinite(x) for x in u["factors"].values())]
    for u in values:
        u["precision_rank"]=None
        if u in eligible:
            u["precision_rank"]=sum(sum((v["factors"][k]<x)+.5*(v["factors"][k]==x) for v in eligible)
                for k,x in u["factors"].items())/(len(eligible)*len(u["factors"]))
    return values

def capture(c,bound,frame):
    if not frame:return
    grouped=c.execute("select 1 from opportunity_groups where bound=?",(bound,)).fetchone()
    chosen={};pool=defaultdict(list)
    from evolution.demo_live import CRYPTO_PRIORITY
    for row in c.execute("select * from signals where market='crypto' and ms=? and state='PENDING' and entry_ms is null order by symbol,arm",(bound,)):
        f=json.loads(row["features"]);o=json.loads(row["vote"]);sym=row["symbol"];arm=row["arm"]
        sealed=c.execute("select votes from context_votes where id=?",(row["id"],)).fetchone()
        votes=json.loads(sealed[0]) if sealed else {"E":{"r":o.get("expected_r")}}
        if arm in CRYPTO_PRIORITY[sym]:
            rank=CRYPTO_PRIORITY[sym].index(arm)
            probe=o.get("shadow_confirmations",{});m=probe.get("measurements",{});st=probe.get("structure",{})
            factors=probe.get("confirmations",{});spread=m.get("spread_stop");room=m.get("target_room_r")
            exposure=sum(frame["exposure"][s]*frame["correlations"][sym][s]*f["side"] for s in frame["exposure"])/frame["equity"]
            q=(o.get("execution_quotes",{}).get("seal") or {});entry=q.get("ask" if f["side"]==1 else "bid")
            dist=f["dist"];unc=o.get("uncertainty")
            friction=(q["spread"]+entry*.00015)/dist if entry and dist>0 else None
            candidate=dict(id=row["id"],symbol=sym,side=f["side"],priority=rank,r=votes["E"]["r"],
                factors=dict(forecast=votes["E"]["r"],structure=factors.get("aligned_swings"),
                    momentum=st.get("immediate_momentum")/f["atr"] if st.get("immediate_momentum") is not None else None,
                    timing=-f["side"]*(entry-f["close"])/f["atr"] if entry else None,room=room,
                    net_rr=(1.6-friction)/(1+friction) if friction is not None else None,
                    spread=-spread if spread is not None else None,uncertainty=-unc if unc is not None else None,
                    exposure=-max(0.,exposure)))
            candidate.update(direct=q,quote=entry,dist=dist,friction=friction,arm=arm,scenario=o.get("adaptive"),uncertainty=unc)
            pool[sym].append(candidate)
            if sealed and (sym not in chosen or chosen[sym]["priority"]>rank):chosen[sym]=candidate
    for sym,items in pool.items():
        if not all(x["scenario"] for x in items):continue
        ranked=rank_simultaneous({x["id"]:x for x in items},frame)
        for u in ranked:
            model=c.execute("select fit,n from adaptive_reviews where segment=? and seal<? order by n desc limit 1",(segment(u),bound)).fetchone()
            u["challenger_r"]=u["r"]+json.loads(model[0])["adjustment_R"] if model and u["r"] is not None else None
            u["review_n"]=model[1] if model else 0
        plan=select_opportunity(ranked,frame,sym,CRYPTO_PRIORITY[sym])
        phase_plan(c,plan,bound)
        stamp=now()
        if bound<=stamp<bound+180000:
            c.execute("savepoint seal_choice")
            try:
                inserted=c.execute("insert or ignore into adaptive_choices values(?,?,?,?,null)",(sym,bound,stamp,encode(plan))).rowcount
                if inserted and c.execute("select 1 from sqlite_master where name='entry_trials'").fetchone():
                    from . import entry_precision
                    entry_precision.register(c,bound,plan)
            except Exception:
                c.execute("rollback to seal_choice")
                raise
            finally:c.execute("release seal_choice")
            if inserted:
                sc=items[0]["scenario"]
                for side in (-1,1):
                    reasons=[k for k in ("confirmation","momentum","breakout","reversal") if sc.get(k)==side]
                    reasons.extend(k for k in ("E","F") if sc.get("hypotheses",{}).get(k)==side)
                    if reasons:
                        dist=max(1.25*sc["atr"],side*(sc["close"]-sc["low" if side==1 else "high"]))
                        c.execute("insert or ignore into adaptive_paths values(?,?,?,?,?,null,null)",(sym,bound,side,stamp,encode(dict(side=side,dist=dist,reasons=reasons))))
    if chosen and not grouped and now()<bound+180000:
        clusters=[rank_simultaneous(chosen,frame)]
        c.execute("insert into opportunity_groups values(?,?,?,null)",(bound,now(),encode(clusters)))

def labelled(c,at):
    rows=c.execute("""select v.*,s.entry_ms,s.exit_ms,s.label from context_votes v join signals s using(id)
        where s.state='MATURE' and v.seal<s.entry_ms and s.entry_ms<s.exit_ms and s.exit_ms<? order by v.bound,v.id""",(at,))
    samples=[]
    for r in rows:
        y=json.loads(r["label"]).get("r")
        if y is None or not math.isfinite(y) or json.loads(r["votes"])["A"]["r"] is None:continue
        samples.append(dict(arm=r["arm"],bound=r["bound"],end=r["exit_ms"],version=json.loads(r["votes"])["A"].get("version","unknown"),x=json.loads(r["inputs"]),
                            orig=json.loads(r["votes"])["A"]["r"],y=y))
    return samples

def ridge(rows,k):
    from collections import Counter
    counts=Counter(r.get("block",r["bound"]) for r in rows)
    w=np.array([1/counts[r.get("block",r["bound"])] for r in rows]);x=np.array([r["x"][k] for r in rows])
    y=np.array([r["y"]-r["orig"] for r in rows])
    return np.linalg.solve(x.T@(w[:,None]*x)+np.eye(x.shape[1])*8,x.T@(w*y))

def context_batches(samples,origin):
    from evolution23.lifecycle import _shared_episodes
    buckets=defaultdict(list)
    for r in samples:
        version=r.get("version","unknown")
        base="virtual/TIME60" if origin=="prospective_shadow" else "demo/"+r["policy"]
        prefix=f"{base}/{version}/"
        arm=r["arm"]
        local=dict(r,seal=r["bound"],ticket=arm+"/"+str(r["bound"]))
        buckets[prefix+"specialist/"+arm].append(local)
        if origin=="prospective_shadow":
            family,tf=arm.split("/")[1:]
            buckets[prefix+f"family/{family}/{tf}"].append(local)
    for scope,rows in buckets.items():
        if "/family/" in scope and len({r["arm"] for r in rows})<2:continue
        yield scope,_shared_episodes(rows)

def fit_cohort(c,at,samples,origin):
    for scope,blocks in context_batches(samples,origin):
        n=len(blocks)
        old=c.execute("select max(n) from context_reviews where scope=?",(scope,)).fetchone()[0]
        if n<60 or old is not None and n-old<30:continue
        split=n*3//4
        cut=blocks[split][0]["bound"]
        train=[dict(r,block=i) for i,block in enumerate(blocks[:split]) for r in block]
        held=blocks[split:]
        if split<25 or len(held)<10:continue
        mean=float(np.mean([np.mean([r["y"] for r in b]) for b in blocks[:split]]))
        for k in GROUPS[1:]:
            beta=ridge(train,k)
            scores=[]
            for block in held:
                actual=np.array([r["y"] for r in block])
                base=np.array([r["orig"] for r in block])
                estimate=base+np.array([np.dot(r["x"][k],beta) for r in block])
                income=np.where(estimate>0,actual,0.)
                ref=np.where(base>0,actual,0.)
                scores.append([np.abs(estimate-actual).mean(),np.abs(base-actual).mean(),
                    np.abs(actual-mean).mean(),(income-ref).mean(),income.mean(),actual.mean(),
                    (np.maximum(income,0)-np.maximum(ref,0)).mean()])
            mae,baseline,constant,delta,income,immediate,positive=np.mean(scores,axis=0)
            fit=dict(beta=beta.tolist(),holdout=len(held),cut=cut,train=len(train),train_blocks=split,
                mae_r=mae,original_mae_r=baseline,constant_mae_r=constant,constant_r=mean,
                incremental_r=delta,net_per_block_r=income,immediate_per_block_r=immediate,
                incremental_positive_profit_r=positive,origin=origin,baseline="zero" if origin=="mt5_demo"
                and train[0]["policy"]!="TIME60" else "original_TIME60",authority="consultative")
            if "/family/" in scope:
                supported=[]
                for arm in sorted({r["arm"] for r in train}):
                    evidence=[]
                    for block in held:
                        items=[r for r in block if r["arm"]==arm]
                        if not items:continue
                        deltas=[]
                        for r in items:
                            base=r["orig"];y=r["y"];estimate=base+np.dot(r["x"][k],beta)
                            deltas.append([abs(base-y)-abs(estimate-y),y*(int(estimate>0)-int(base>0))])
                        evidence.append(np.mean(deltas,axis=0))
                    if len(evidence)>=10:
                        lo=np.mean(evidence,axis=0)-2.4*np.std(evidence,axis=0,ddof=1)/math.sqrt(len(evidence))
                        if np.all(lo>0):supported.append(arm)
                fit["supported_arms"]=supported
            c.execute("insert or ignore into context_reviews values(?,?,?,?,?)",(scope,k,n,at,encode(fit)))

def context_progress(c,samples,origin,at):
    previous=dict(c.execute("select scope,max(n) from context_reviews where seal<? group by scope",(at,)))
    rows=[]
    for scope,blocks in context_batches(samples,origin):
        threshold=previous[scope]+30 if scope in previous else 60
        rows.append(dict(ambito=scope,experiencias=sum(map(len,blocks)),bloques=len(blocks),
                         siguiente_revision=threshold,faltan=max(0,threshold-len(blocks))))
    return sorted(rows,key=lambda r:(r["faltan"],r["ambito"]))

def demo_context_samples(c,life,mem,at):
    rows=[]
    for source_id,signal,entry in life.execute("select t.source_id,k.signal,t.entry_ms from ticket_context t join cases k using(ticket) where k.state='CLOSED'"):
        row=mem.execute("""select outcome,end_ms from experiences where source='evolution' and origin='mt5_demo_fill'
            and id=? and eligible=1 and reason in ('eligible_crypto_demo_calibration','eligible_crypto_bracket_calibration')
            and state='CLOSED' and end_ms>? and end_ms<?""",(signal,entry,at)).fetchone()
        vote=c.execute("select * from context_votes where id=? and seal<?",(source_id,entry)).fetchone()
        if not row or not vote:continue
        actual=json.loads(row[0]);baseline=json.loads(vote["votes"])["A"]
        policy=actual["crypto_calibration"]["policy"]
        if baseline["r"] is None or not actual.get("risk",0)>0:continue
        rows.append(dict(arm=vote["arm"],bound=vote["bound"],end=row[1],policy=policy,
            version=baseline["version"],x=json.loads(vote["inputs"]),
            orig=baseline["r"] if policy=="TIME60" else 0.,y=actual["net"]/actual["risk"]))
    return rows

def review(c,at):
    phase_review(c,at)
    review_selection(c,at)
    fit_cohort(c,at,labelled(c,at),"prospective_shadow")
    from contextlib import closing
    from evolution22.status import ROOT,readonly
    with closing(readonly(ROOT/"evolution23/results/lifecycle.sqlite3")) as life,closing(readonly(ROOT/"evolution23/results/experience.sqlite3")) as mem:
        if not life.execute("select 1 from sqlite_master where name='ticket_context'").fetchone():return
        fit_cohort(c,at,demo_context_samples(c,life,mem,at),"mt5_demo")

def confirm_net(r,spec,lot):
    """Reprice a predefined five-minute confirmation at the next executable tick."""
    from .pricing import bracket,settlement
    bar=r["ms"]+5*M
    b=bars(r["symbol"],mt.TIMEFRAME_M5,dt(bar-5*M),dt(bar-1))
    if len(b)!=1:return None
    f=json.loads(r["features"])
    if (b.close.iloc[0]-b.open.iloc[0])*f["side"]<=0:return (0.,0.)
    q=mt.copy_ticks_range(r["symbol"],dt(bar+1),dt(bar+65*M),mt.COPY_TICKS_ALL)
    if q is None:return None
    q=q[(q["time_msc"]>bar)&(q["ask"]>=q["bid"])&(q["bid"]>0)]
    if len(q)<2 or q[0]["time_msc"]-bar>30000 or np.diff(q["time_msc"]).max()>60000:return None
    plan=bracket(f,q["bid"][0],q["ask"][0],spec,1)
    if not plan:return (0.,0.)
    # Never exceed the original admitted risk with delayed entry.
    return delayed_value(r,lot,spec,q,plan)

def delayed_value(r,lot,spec,q,plan):
    from .pricing import settlement
    amount=math.floor((min(lot,lot*json.loads(r["plan"])["unit"]/plan["unit"])+1e-10)/spec["volume_step"])*spec["volume_step"]
    if amount<spec["volume_min"]:return (0.,0.)
    direction=mt.ORDER_TYPE_BUY if plan["side"]==1 else mt.ORDER_TYPE_SELL
    margin=mt.order_calc_margin(direction,r["symbol"],amount,plan["entry"])
    if margin is None:return None
    if margin>r["margin"]+1e-8:return (0.,0.)
    v=settlement(plan,q["time_msc"][1:],q["bid"][1:],q["ask"][1:],int(q["time_msc"][0])+60*M,spec,1)
    return (amount*v["net"],amount*v["cost"]) if v else None

def settle_groups(c,at):
    for g in c.execute("select * from opportunity_groups where outcome is null and bound+?<? order by bound limit 16",(70*M,at)).fetchall():
        outputs=[];pending=False
        for cluster in json.loads(g["plan"]):
            if len(cluster)<2:continue
            result={name:dict(net=0.,cost=0.,avoided=0.,forgone=0.) for name in ("ALL","BEST","SPLIT","CONFIRM","ABSTAIN")}
            new=all("precision_rank" in u for u in cluster)
            selectable=[u for u in cluster if u.get("precision_rank") is not None]
            selected=max(selectable,key=lambda u:(u["precision_rank"],u["symbol"]))["id"] if selectable else None
            if new:result["PRECISION"]=dict(net=0.,cost=0.,avoided=0.,forgone=0.)
            ranked=[u for u in cluster if u["r"] is not None]
            best=max(ranked,key=lambda u:(u["r"],u["symbol"]))["id"] if ranked else None
            available=True
            paired={"all_usd":0.,"selected_usd":0.,"avoided_usd":0.,"forgone_usd":0.,"funded":0}
            complete=new
            for u in cluster:
                r=c.execute("""select s.*,h.lot,h.margin,h.state as allocated from signals s left join holdings h
                        on s.id=h.id and h.book='Crypto' where s.id=?""",(u["id"],)).fetchone()
                if r["allocated"]=="REJECTED" or r["state"] in ("EXPIRED","REJECTED"):continue
                if r["state"] in ("PENDING","OPEN"):
                    pending=True;available=False;break
                if r["state"]!="MATURE" or r["allocated"]!="CLOSED" or g["seal"]>=r["entry_ms"]:
                    available=False;break
                l=json.loads(r["label"]);lot=r["lot"];base=lot*l["net"];cost=lot*l["cost"]
                if new:
                    path=c.execute("select state,net_unit from smart_paths where id=? and policy='TIME60'",(u["id"],)).fetchone()
                    if path and path[0]=="OPEN":pending=True
                    if not path or path[1] is None:complete=False
                    else:
                        value=lot*path[1];paired["funded"]+=1;paired["all_usd"]+=value
                        if u["id"]==selected:paired["selected_usd"]+=value
                        else:
                            paired["avoided_usd"]+=max(0,-value);paired["forgone_usd"]+=max(0,value)
                spec=mt.symbol_info(r["symbol"])
                if spec is None:available=False;break
                spec=spec._asdict();step=spec["volume_step"]
                half=math.floor((lot/len(cluster)+1e-10)/step)*step
                fraction=half/lot if half>=spec["volume_min"] else 0.
                confirmed=confirm_net(r,spec,lot)
                for name,weight in ([("PRECISION",float(u["id"]==selected))] if new else [])+[("ALL",1),("BEST",float(u["id"]==best)),("SPLIT",fraction),("ABSTAIN",0),("CONFIRM",0)]:
                    if result[name] is None:continue
                    if name=="CONFIRM" and confirmed is None:result[name]=None;continue
                    net,fees=confirmed if name=="CONFIRM" else (base*weight,cost*weight)
                    a=result[name];a["net"]+=net;a["cost"]+=fees
                    a["avoided"]+=max(0,min(-base,net-base));a["forgone"]+=max(0,min(base,base-net))
            if available:
                for a in result.values():
                    if a:a["incremental"]=a["net"]-result["ALL"]["net"]
            paired["delta_usd"]=paired["selected_usd"]-paired["all_usd"]
            outputs.append(dict(anchored_TIME60=paired if available and complete else None,scope="simultaneous" if new else "correlated",selected_id=selected,rank_coverage=len(selectable),instruments=[u["symbol"] for u in cluster],comparison=result if available else None,origin="shadow_Crypto_book"))
        if pending:continue
        c.execute("update opportunity_groups set outcome=? where bound=?",(encode(outputs),g["bound"]))
    
def scenario(raw,f):
    """Closed M5 structure. No direction is derived from a losing trade."""
    b=raw.loc[raw.index<pd.Timestamp(f["ms"],unit="ms",tz="UTC")].tail(25)
    if len(b)<25 or b.index[-1]!=pd.Timestamp(f["ms"]-5*M,unit="ms",tz="UTC") or b.index[-1]-b.index[-17]!=pd.Timedelta(minutes=80):
        return {"status":"insufficient_contiguous_bars"}
    c=b.close;x=float(c.iloc[-1]);prior=b.iloc[-13:-1];h=float(prior.high.max());l=float(prior.low.min())
    tr=pd.concat([b.high-b.low,(b.high-c.shift()).abs(),(b.low-c.shift()).abs()],axis=1).max(axis=1)
    a=float(tr.tail(16).mean())
    if a<=0:return {"status":"flat"}
    direction=int(np.sign(c.iloc[-2]-c.iloc[-13]))
    move=float(x-c.iloc[-4]);swing=int(x>h)-int(x<l)
    turn=int(x>b.high.iloc[-4:-1].max() and move>0)-int(x<b.low.iloc[-4:-1].min() and move<0)
    trend=int(f["context"]);depth=float((h-x if trend>0 else x-l)/a)
    z=float((x-prior.close.mean())/max(prior.close.std(),1e-12))
    expansion=bool(tr.iloc[-1]>1.35*a)
    momentum=int(np.sign(move)) if abs(move)>a and np.sign(move)==np.sign(x-c.iloc[-2]) else 0
    change=turn if turn*direction<0 else 0
    mean=int(-np.sign(z)) if abs(z)>1.9 and (x-c.iloc[-2])*z<0 else 0
    evidence=dict(A=trend==turn==1,B=trend==turn==-1,C=change==1,D=change==-1,
        E=swing or (momentum if expansion else 0),F=mean,G=not turn or trend!=turn)
    return dict(status="ok",H4=trend,M5=direction,conflict=bool(trend*move<0),
        retracement="deep" if depth>1 else "shallow" if depth>0 else "extension",
        exhaustion=bool(abs(z)>1.9 and abs(x-b.open.iloc[-1])<.3*a),
        failed_break=bool((b.high.iloc[-1]>h and x<=h) or (b.low.iloc[-1]<l and x>=l)),
        consolidation=bool(abs(x-c.iloc[-13])<a),compression=bool(tr.tail(4).mean()<.7*a),
        expansion=expansion,breakout=swing,momentum=momentum,confirmation=turn,reversal=change,
        support=l,resistance=h,atr=a,close=x,low=float(b.low.tail(4).min()),high=float(b.high.tail(4).max()),hypotheses=evidence)

def select_opportunity(items,frame,sym,catalog):
    original=min(items,key=lambda x:x["priority"])
    for u in items:
        sc=u["scenario"];side=u["side"];f=u["factors"]
        independent=sc.get("confirmation")==side and (sc.get("momentum")==side or sc.get("breakout")==side or sc.get("reversal")==side)
        u["independent"]=independent
        u["viable"]=bool(independent and u["precision_rank"] is not None and u["r"]>0 and f["room"]>=1.6 and f["net_rr"]>0 and f["structure"])
    best=max((u for u in items if u["viable"]),key=lambda u:(u["precision_rank"],u["r"]),default=None)
    challenger=max((u for u in items if u["viable"] and (u.get("challenger_r") or 0)>0),key=lambda u:u["challenger_r"],default=None)
    return dict(challenger=challenger["id"] if challenger else None,original=original["id"],selection=best["id"] if best else "WAIT" if original["scenario"].get("hypotheses",{}).get("G") else "ABSTAIN",
        H=best is None,reason="ranked_positive_forecast" if best else "no_independent_positive_setup_with_room",
        candidates=items,inactive=sorted(set(catalog)-{u["arm"] for u in items}),context=frame["instruments"][sym],
        leader=frame.get("leader"),rotation=frame.get("rotation"),breadth=frame["breadth"],authority="shadow")

def resolve_choices(c,at):
    for sym,bound,seal,body in c.execute("select symbol,bound,seal,plan from adaptive_choices where outcome is null").fetchall():
        plan=json.loads(body);result=None;values={};costs={};ends=[];failure=None
        for u in plan["candidates"]:
            key=u["id"]
            r=c.execute("select entry_ms,end_ms,net_unit,risk_unit,fee,state,side,entry from smart_paths where id=? and policy='TIME60'",(key,)).fetchone()
            if not r or r[5]=="OPEN":
                if at>bound+7200000:failure="missing_path"
                break
            if r[0]<=seal or r[2] is None or not r[3] or not r[1] or r[1]>=at:
                failure="unpaired_or_noncausal";break
            values[key]=r[2]/r[3];costs[key]=r[4]/r[3];ends.append(r[1])
        else:
            base=values[plan["original"]];pick=plan["selection"]
            if pick=="WAIT":
                # Only the next closed bar may confirm. Reuse its sealed specialist path.
                nxt=c.execute("select plan,outcome from adaptive_choices where symbol=? and bound=?",(sym,bound+5*M)).fetchone()
                if not nxt and not c.execute("select 1 from market_frames join scans on scans.symbol=? and scans.bound>=market_frames.bound where market_frames.bound=?",(sym,bound+5*M)).fetchone():
                    if at>bound+7200000:c.execute("update adaptive_choices set outcome=? where symbol=? and bound=?",(encode(dict(excluded="missing_confirmation_frame")),sym,bound))
                    continue
                if nxt and json.loads(nxt[0])["selection"] not in ("WAIT","ABSTAIN"):
                    if not nxt[1]:continue
                    alt=json.loads(nxt[1])
                    if "selected_r" not in alt:
                        c.execute("update adaptive_choices set outcome=? where symbol=? and bound=?",(encode(dict(excluded="invalid_confirmation_path")),sym,bound))
                        continue
                    values["WAIT"]=alt["selected_r"];ends.append(alt["end"]);costs["WAIT"]=alt["fee_r"]
            chosen=values.get(pick,0.)
            later=c.execute("select data from market_frames where bound=? and seal<?",(bound+60*M,at)).fetchone()
            materialized=json.loads(later[0])["instruments"][sym] if later else None
            result=dict(market_after_60m=materialized,origin="hypothetical_TIME60",end=max(ends),values=values,challenger_r=values.get(plan.get("challenger")),base_r=base,selected_r=chosen,
                fee_r=costs.get(pick,0.),increment_r=chosen-base,missed_r=max(0.,max(values.values())-max(0.,chosen)),
                avoided_r=max(0.,max(0.,-base)-max(0.,-chosen)),captured=chosen>0,converted=base<0<chosen,
                realized="favorable" if base>0 else "adverse" if base<0 else "flat",best_observed=max(values,key=values.get))
        if failure:result={"excluded":failure}
        elif result is None:continue
        elif plan.get("phase_trial"):
            phase=phase_outcome(c,sym,bound,seal,plan,result,at)
            if phase is None:continue
            result["phase"]=phase
        c.execute("update adaptive_choices set outcome=? where symbol=? and bound=? and outcome is null",(encode(result),sym,bound))

def follow_paths(c,specs,at):
    from .pricing import bracket,settlement
    for sym,t,side,seal,setup_json,fill,_ in c.execute("select * from adaptive_paths where result is null").fetchall():
        spec=specs.get(sym)
        if not spec:continue
        key=(sym,t,side)
        if not fill:
            q=mt.symbol_info_tick(sym)
            if at>=t+180000:result=dict(excluded="expired")
            elif not q or not (seal<q.time_msc<=at and at-q.time_msc<30000 and q.ask>=q.bid>0):continue
            else:
                p=bracket(json.loads(setup_json),q.bid,q.ask,spec,1)
                if p:
                    p.update(ms=q.time_msc,bid=q.bid,ask=q.ask)
                    c.execute("update adaptive_paths set fill=? where symbol=? and bound=? and side=?",(encode(p),*key))
                    continue
                result=dict(excluded="invalid_geometry")
        else:
            p=json.loads(fill);start=p["ms"];end=start+60*M
            if at<end+M:continue
            q=mt.copy_ticks_range(sym,dt(start-1000),dt(end+M),mt.COPY_TICKS_ALL)
            if q is None:continue
            anchor=q[q["time_msc"]==start]
            q=q[(q["time_msc"]>start)&(q["ask"]>=q["bid"])&(q["bid"]>0)]
            if not len(anchor) or not len(q) or np.diff(np.r_[start,q["time_msc"]]).max()>M:
                result=dict(excluded="missing_anchor_or_gap")
            else:
                b=q["bid"]+(p["bid"]-anchor[-1]["bid"]);a=q["ask"]+(p["ask"]-anchor[-1]["ask"])
                result=settlement(p,q["time_msc"],b,a,end,spec,1) if np.all(a>=b) else None
                if not result:result=dict(excluded="incomplete_quotes")
                elif (start+7200000)//86400000!=(result["end"]+7200000)//86400000:result=dict(excluded="unknown_carry")
                else:result.update(net_r=result["net"]/p["unit"],origin="hypothetical_anchored_TIME60")
        c.execute("update adaptive_paths set result=? where symbol=? and bound=? and side=?",(encode(result),*key))


def scorecard(rows):
    paired=[r for r in rows if "increment_r" in r]
    chronological=sorted(paired,key=lambda r:r["end"])
    def stats(k):
        a=np.array([r[k] for r in chronological],dtype=float)
        curve=np.cumsum(np.r_[0.,a]);loss=-a[a<0].sum()
        return dict(net_R=float(a.sum()),expectancy_R=float(a.mean()) if len(a) else None,
            PF=float(a[a>0].sum()/loss) if loss else None,drawdown_R=float(max(np.maximum.accumulate(curve)-curve)),
            profitable=int((a>0).sum()),nonzero=int((a!=0).sum()))
    return dict(paired=len(paired),original=stats("base_r"),adaptive=stats("selected_r"),
        **{k:sum(r[k] for r in paired) for k in ("increment_r","missed_r","avoided_r","converted","fee_r")},
        promotion="shadow_only_explicit_approval_required")

def segment(u):
    s=u["scenario"]
    return "/".join([u["arm"],"conflict" if s.get("conflict") else "aligned",
        "break" if s.get("breakout") else "range" if s.get("consolidation") else "trend"])

def review_selection(c,at):
    """Fit a separate economic challenger. Purge overlapping outcome horizons."""
    groups=defaultdict(dict)
    for t,body,out in c.execute("select bound,plan,outcome from adaptive_choices where outcome is not null order by bound"):
        plan=json.loads(body);y=json.loads(out)
        if not y.get("end") or y["end"]>=at:continue
        for u in plan["candidates"]:
            if u["r"] is None:continue
            groups[segment(u)][t]=(y["end"],u["r"],y["values"][u["id"]],y["base_r"],u["viable"])
    for key,batch in groups.items():
        n=len(batch)
        if n<60:continue
        previous=c.execute("select max(n) from adaptive_reviews where segment=?",(key,)).fetchone()[0]
        if previous and n-previous<30:continue
        cut=sorted(batch)[3*n//4]
        train=[y-r for end,r,y,_,_ in batch.values() if end<cut]
        test=[v for t,v in batch.items() if t>=cut]
        if len(train)<25 or len(test)<10:continue
        correction=float(np.mean(train))
        deltas=[y-base if valid and r+correction>0 else 0. for _,r,y,base,valid in test]
        result=dict(cut=cut,train=len(train),test=len(test),adjustment_R=correction,
            holdout_increment_R=float(np.mean(deltas)),authority="consultative",
            stage="manual_review_only" if sum(deltas)>0 else "research_only")
        c.execute("insert or ignore into adaptive_reviews values(?,?,?,?)",(key,n,at,encode(result)))

TARGETS=("1.6","2","2.5","3")
AFFINITY={"inicio":["breakout","expansion"],"ruptura":["breakout","expansion"],
    "aceleracion":["momentum","weekend_momentum"],"continuacion":["momentum","pullback"],
    "retroceso":["pullback"],"consolidacion":["mean_reversion"],"posible_acumulacion":["breakout"],
    "sobreextension":["mean_reversion"],"desaceleracion":["pullback"],"agotamiento":["mean_reversion"],
    "reversion":["mean_reversion","breakout"]}

def phase_metrics(raw,bound):
    b=raw.loc[raw.index<pd.Timestamp(bound,unit="ms",tz="UTC")].tail(144)
    sc=scenario(b,dict(ms=bound,context=1))
    if sc["status"]!="ok":return {"phase":"sin_cobertura"}
    a=sc["atr"];x=sc["close"];c=b.close
    drift=float((x-c.iloc[-13])/a);m=float((x-c.iloc[-4])/a)
    prev=float((c.iloc[-4]-c.iloc[-7])/a);acc=m-prev
    side=int(np.sign(m or drift))
    persistence=float((c.diff().tail(6)*side>0).mean())
    high=b.high;low=b.low
    hh=int(np.sign(high.tail(4).max()-high.iloc[-8:-4].max()))
    ll=int(np.sign(low.tail(4).min()-low.iloc[-8:-4].min()))
    depth=float((high.tail(6).max()-x if drift>0 else x-low.tail(6).min())/a)
    # Only pivots with two subsequent closed bars are observable.
    up=high[(high==high.rolling(5,center=True).max())&(high>x)]
    down=low[(low==low.rolling(5,center=True).min())&(low<x)]
    flags=dict(reversion=bool(sc["reversal"]),agotamiento=sc["exhaustion"] and abs(m)<abs(prev),
        sobreextension=abs(drift)>3,ruptura=bool(sc["breakout"]),inicio=abs(prev)<.5 and abs(m)>1,
        aceleracion=side*acc>.5 and abs(m)>1,retroceso=drift*m<0 and 0<depth<=1 and hh*drift>=0 and ll*drift>=0,
        desaceleracion=m*prev>0 and abs(m)<.6*abs(prev),posible_acumulacion=sc["consolidation"] and sc["compression"] and ll>0,
        consolidacion=sc["consolidation"],continuacion=drift*m>0)
    phases=[k for k,v in flags.items() if v]
    return dict(phase=next(iter(phases),"transicion"),flags=phases,direction=side,displacement_atr=drift,
        momentum_atr=m,acceleration_atr=acc,persistence=persistence,depth_atr=depth,high_step=hh,low_step=ll,
        atr=a,close=x,volatility_atr=float(c.diff().tail(12).std()/a),
        resistance=float(up.min()) if len(up) else None,support=float(down.max()) if len(down) else None,
        resistance_atr=float((up.min()-x)/a) if len(up) else None,support_atr=float((x-down.max())/a) if len(down) else None)

def phase_plan(c,plan,bound):
    ctx=plan["context"];p=ctx.get("phase_metrics",{})
    if not p.get("atr"):return
    options=[]
    pool=list(plan["candidates"])
    first=pool[0];sc=first["scenario"];d=sc.get("confirmation")
    # Reuse a single previously defined M5 trajectory for simultaneous technical reasons.
    if d and d not in {u["side"] for u in pool} and d in (sc.get("breakout"),sc.get("momentum"),sc.get("reversal")):
        q=first["direct"];price=q.get("ask" if d==1 else "bid")
        if price:
            family="breakout" if sc["breakout"]==d else "momentum" if sc["momentum"]==d else "reversal"
            distance=max(1.25*sc["atr"],d*(sc["close"]-sc["low" if d==1 else "high"]))
            pool.append(dict(id="independent/"+str(d),arm=first["arm"].split("/")[0]+"/"+family+"/M5_shadow",
                side=d,quote=price,dist=distance,friction=(q["spread"]+.00015*price)/distance,r=None))
    for u in pool:
        side=u["side"];family=u["arm"].split("/")[1]
        level=p["resistance"] if side>0 else p["support"]
        if not u.get("quote") or not u.get("dist"):return
        room=side*(level-u["quote"])/u["dist"] if level else None
        affinity=any(family in AFFINITY.get(k,[]) for k in p["flags"]) or (family=="relative_strength" and ctx["diverges"])
        segment_key="/".join([u["arm"],str(side),p["phase"],ctx["regime"],"wide" if u["friction"]>.1 else "normal"])
        row=c.execute("select fit,n from phase_reviews where bucket=? and seal<? order by n desc limit 1",(segment_key,bound)).fetchone()
        learned=json.loads(row[0]) if row else {}
        for target in TARGETS:
            rr=float(target);cost=u["friction"]
            prior=(u["r"] or 0)+.1*affinity+.05*side*p["momentum_atr"]-.1*cost
            prior-=.1*max(0,rr-room) if room is not None else .05
            prior-=.04*abs(rr-1.6)
            if room is not None and room>=rr and p["persistence"]>=.66 and side==p["direction"]:prior+=.06*(rr-1.6)
            fit=learned.get(target,{})
            options.append(dict(id=u["id"],arm=u["arm"],side=side,target=target,room_r=room,
                net_rr=(rr-cost)/(1+cost),bucket=segment_key,n=row[1] if row else 0,
                probability=fit.get("probability"),expected_r=fit.get("mean_r"),score=fit.get("mean_r",prior)))
    if not options:return
    def pick(opts):
        best=max(opts,key=lambda o:o["score"])
        return best if best["score"]>0 else None
    plan["phase_trial"]=dict(A=plan["original"],B=plan["selection"],C=pick([o for o in options if o["target"]=="1.6" and not o["id"].startswith("independent/")]),
        D=pick(options),options=options,authority="shadow",basis="equal_initial_R_TIME60",phase=p)

def phase_targets(p,q,spec):
    from .pricing import settlement
    start=p["ms"];end=start+60*M;side=p["side"]
    anchor=q[q["time_msc"]==start]
    q=q[(q["time_msc"]>start)&(q["time_msc"]<=end+M)&(q["ask"]>=q["bid"])&(q["bid"]>0)]
    if not len(anchor) or not len(q) or q[-1]["time_msc"]<end:return
    gaps=np.diff(np.r_[start,q["time_msc"]])
    if gaps.max()>M or gaps.min()<0 or (start+7200000)//86400000!=(end+7200000+M)//86400000:return
    b=q["bid"]+(p["bid"]-anchor[-1]["bid"]);a=q["ask"]+(p["ask"]-anchor[-1]["ask"])
    if not np.all(a>=b):return
    results={}
    for target in TARGETS:
        tick=spec["trade_tick_size"]
        px=(p["entry"]+side*float(target)*abs(p["entry"]-p["stop"]))/tick
        tp=(math.ceil(px) if side==1 else math.floor(px))*tick
        out=settlement(dict(p,target=tp),q["time_msc"],b,a,end,spec,1)
        if not out:return
        results[target]=dict(r=out["net"]/p["unit"],hit=out["reason"]=="TP",end=out["end"],reason=out["reason"],
            mfe_r=out["favorable"]/p["unit"],mae_r=out["adverse"]/p["unit"],cost_r=out["cost"]/p["unit"],
            move_r=side*(out["px"]-p["entry"])/abs(p["entry"]-p["stop"]))
    return results


def phase_outcome(c,sym,t,seal,plan,base,at):
    trial=plan["phase_trial"]
    if at<t+64*M:return
    paths={}
    for u in plan["candidates"]:
        row=c.execute("select entry_ms,plan from signals where id=?",(u["id"],)).fetchone()
        if not row or not row[0] or row[0]<=seal:return {"excluded":"unsealed_fill"}
        p=json.loads(row[1]);quote=p.get("target_comparison",{})
        if quote.get("quote_ms")!=row[0]:return {"excluded":"unknown_quote"}
        p.update(ms=row[0],bid=quote["bid"],ask=quote["ask"])
        spec=mt.symbol_info(sym)
        ticks=mt.copy_ticks_range(sym,dt(row[0]-1000),dt(row[0]+61*M),mt.COPY_TICKS_ALL)
        if spec is None or ticks is None:return
        values=phase_targets(p,ticks,spec._asdict())
        if not values:return {"excluded":"incomplete_ticks_or_rollover"}
        if abs(values["1.6"]["r"]-base["values"][u["id"]])>1e-6:return {"excluded":"reference_mismatch"}
        paths[u["id"]]=values
    for option in trial["options"]:
        if option["id"] in paths:continue
        row=c.execute("select fill from adaptive_paths where symbol=? and bound=? and side=? and seal=?",(sym,t,option["side"],seal)).fetchone()
        if not row or not row[0]:return {"excluded":"missing_independent_fill"}
        p=json.loads(row[0])
        if p["ms"]<=seal:return {"excluded":"noncausal_independent_fill"}
        ticks=mt.copy_ticks_range(sym,dt(p["ms"]-1000),dt(p["ms"]+61*M),mt.COPY_TICKS_ALL)
        if ticks is None:return
        values=phase_targets(p,ticks,spec._asdict())
        if not values:return {"excluded":"incomplete_independent_path"}
        paths[option["id"]]=values
    scores=dict(A=base["base_r"],B=base["selected_r"])
    for k in ("C","D"):
        pick=trial[k];scores[k]=paths[pick["id"]][pick["target"]]["r"] if pick else 0.
    best=max([0.]+[v["r"] for targets in paths.values() for v in targets.values()])
    errors={o["id"]+"/"+o["target"]:dict(net_error_r=paths[o["id"]][o["target"]]["r"]-o["expected_r"] if o["expected_r"] is not None else None,
        target_shortfall_r=max(0.,float(o["target"])-paths[o["id"]][o["target"]]["move_r"])) for o in trial["options"]}
    return dict(paths=paths,net_r=scores,errors=errors,available_ms=at,
        diagnostics={k:dict(increment=r-scores["A"],avoided=max(0,min(0,r)-min(0,scores["A"])),
            sacrificed=max(0,max(0,scores["A"])-max(0,r)),new_win=scores["A"]<=0<r,
            missed=max(0,best-max(0,r)),negative_net=r<0) for k,r in scores.items()})

def phase_review(c,at):
    batches=defaultdict(dict)
    for t,body,out in c.execute("select bound,plan,outcome from adaptive_choices where outcome is not null and json_extract(outcome,'$.phase.paths') is not null order by bound"):
        y=json.loads(out)["phase"]
        if y["available_ms"]>=at:continue
        for o in json.loads(body)["phase_trial"]["options"]:
            if o["target"]=="1.6":batches[o["bucket"]][t]=(y["available_ms"],y["paths"][o["id"]],y["net_r"]["A"])
    for bucket,rows in batches.items():
        n=len(rows)
        old=c.execute("select max(n) from phase_reviews where bucket=?",(bucket,)).fetchone()[0]
        if n<60 or old and n-old<30:continue
        cut=sorted(rows)[3*n//4]
        train=[v for end,v,_ in rows.values() if end<cut]
        test=[(v,b) for t,(_,v,b) in rows.items() if t>=cut]
        if len(train)<25 or len(test)<10:continue
        fit={k:dict(mean_r=float(np.mean([v[k]["r"] for v in train])),
                    probability=float(np.mean([v[k]["hit"] for v in train]))) for k in TARGETS}
        winner=max(TARGETS,key=lambda k:fit[k]["mean_r"])
        delta=[v[winner]["r"]-b for v,b in test]
        fit.update(train=len(train),cut=cut,test=len(test),target=winner,holdout_increment=float(np.mean(delta)),
            stage="review_only" if min(np.mean(delta),fit[winner]["mean_r"])>0 else "collect",
            requires_explicit_approval=True,execution=False)
        c.execute("insert or ignore into phase_reviews values(?,?,?,?)",(bucket,n,at,encode(fit)))

def phase_summary(results):
    rows=[r for r in results if "net_r" in r]
    output=[]
    for k in "ABCD":
        vals=[r["net_r"][k] for r in rows]
        curve=np.cumsum([0.]+vals);loss=sum(-x for x in vals if x<0)
        output.append(dict(policy=k,paired=len(vals),net_R=sum(vals),expectancy_R=sum(vals)/len(vals) if vals else None,
            PF=sum(max(0,x) for x in vals)/loss if loss else None,drawdown_R=float(max(np.maximum.accumulate(curve)-curve)),
            wins=sum(x>0 for x in vals),**{name:sum(r["diagnostics"][k][name] for r in rows)
                for name in ("increment","avoided","sacrificed","new_win","missed")}))
    return output


# Clock-sampled market observations. All columns use a completed M5 bar.
MARKET_HORIZONS=(5,15,30,60)
MARKET_CLOCK_VERSION="market-clock-v1"
MARKET_OUTPUTS=("up","continue","reverse","long_mfe","long_mae","short_mfe","short_mae",
                "long_touch","short_touch","volatility","long_net","short_net")
MARKET_BINARY=(0,1,2,7,8)

def clock_features(raw,symbol,leaders):
    """A gap creates a fresh warm-up period, including in aligned leader features."""
    close=raw.close
    delta=close.diff()
    atr=pd.concat([raw.high-raw.low,(raw.high-close.shift()).abs(),(raw.low-close.shift()).abs()],axis=1).max(axis=1).rolling(16).mean()
    mom=close.diff(3)/atr
    prior_high=raw.high.shift().rolling(12).max()
    prior_low=raw.low.shift().rolling(12).min()
    swing=(close>prior_high).astype(float)-(close<prior_low).astype(float)
    ratio=delta.abs().rolling(4).mean()/delta.abs().rolling(16).mean().replace(0,np.nan)
    recent=delta.rolling(6).sum()
    own=pd.DataFrame(dict(mom=mom,accel=mom-mom.shift(3),drift=close.diff(12)/atr,
        breakout=swing,failed=((raw.high>prior_high)&(close<=prior_high)).astype(float)-
        ((raw.low<prior_low)&(close>=prior_low)).astype(float),vol_ratio=ratio,
        distance_high=(prior_high-close)/atr,distance_low=(close-prior_low)/atr,
        persistence=recent/delta.abs().rolling(6).sum().replace(0,np.nan),
        wick=(raw.high+raw.low-2*close)/atr),index=raw.index)
    continuous=raw.index.to_series().diff(25)==pd.Timedelta(minutes=125)
    own=own.where(continuous,axis=0)
    extra={}
    if symbol in CRYPTOS:
        for lead in ("BTCUSD","ETHUSD"):
            if lead==symbol:continue
            z=leaders[lead].close.reindex(raw.index)
            r=z.pct_change(fill_method=None);local=close.pct_change(fill_method=None)
            scale=r.rolling(18).std().replace(0,np.nan)
            extra[lead+"_impulse"]=r.rolling(3).sum()/scale
            extra[lead+"_lag"]=r.shift(3).rolling(3).sum()/scale
            extra[lead+"_relative"]=own.mom-extra[lead+"_impulse"]
            extra[lead+"_corr"]=local.rolling(18).corr(r)
            extra[lead+"_lead_corr"]=local.rolling(18).corr(r.shift(1))
    frame=own.assign(**extra,atr=atr)
    frame.index=frame.index+pd.Timedelta(minutes=5)
    return frame.replace([np.inf,-np.inf],np.nan).dropna(),len(own.columns)

def clock_labels(ticks,bound,h,atr,point,trend):
    """Unit = presealed ATR. Strictly post-seal anchor and executable bid/ask tick path."""
    anchor=bound+3*M;end=anchor+h*M
    if ticks is None:return
    t,b,a=ticks
    i,j=np.searchsorted(t,[anchor,end],side="left")
    if j>=len(t) or i>=j or t[i]-anchor>15000 or t[j]-end>15000:return
    t,b,a=t[i:j+1],b[i:j+1],a[i:j+1]
    if not atr>0 or np.any(np.diff(t)>60000) or np.any(np.diff(t)<0) or not np.all(np.isfinite(b+a)&(b>0)&(a>=b)):return
    mid=(a+b)/2;change=mid[-1]-mid[0]
    long=(b-a[0])/atr;short=(b[0]-a)/atr
    # Reserve one adverse point each way and a modeled round-trip commission.
    from .feed import FEE_RATE
    fees=(FEE_RATE*mid[0]+2*point)/atr
    volatility=np.sqrt(np.sum(np.diff(mid)**2))/atr
    return [float(v) for v in (change>0,trend*change>0,trend*change<0,
        max(0,long.max()),min(0,long.min()),max(0,short.max()),min(0,short.min()),
        long.max()>=1,short.max()>=1,volatility,long[-1]-fees,short[-1]-fees)]

def clock_fit(x,y,prior=None):
    x=np.asarray(x,float);y=np.asarray(y,float)
    center=x.mean(axis=0);std=x.std(axis=0);std[std<1e-8]=1.
    z=np.clip((x-center)/std,-6,6);avg=y.mean(axis=0)
    residual=y-(np.asarray(prior) if prior is not None else 0)
    bias=residual.mean(axis=0)
    coef=np.linalg.solve(z.T@z+16*np.eye(z.shape[1]),z.T@(residual-bias))
    return dict(center=center.tolist(),std=std.tolist(),bias=bias.tolist(),coef=coef.tolist(),constant=avg.tolist())

def clock_predict(model,x,prior=None,*,binary=MARKET_BINARY):
    z=np.clip((np.asarray(x)[...,:len(model["center"])]-model["center"])/model["std"],-6,6)
    v=z@model["coef"]+model["bias"]+(np.asarray(prior) if prior is not None else 0)
    v[...,list(binary)]=np.clip(v[...,list(binary)],0,1)
    return v

def clock_side(x,forecast):
    """Only compare directions supported by current breakout, impulse or confirmed turn."""
    mom,acc,drift,brk,failed=x[:5]
    available=[]
    for side in (1,-1):
        if brk==side:reason="breakout"
        elif failed==-side and mom*side>0 and acc*side>0:reason="confirmed_turn"
        elif drift*side>0 and mom*side>0:reason="continuation"
        else:continue
        ev=forecast[10 if side==1 else 11]
        if ev>0:available.append((ev,side,reason))
    return max(available)[1:] if available else (0,"wait")

def coherent_market(pred,trend):
    """Keep immutable model outputs separately. These restrictions follow clock_labels."""
    v=np.asarray(pred,dtype=float).copy()
    if not trend:v[1:3]=0
    else:
        up,down=(1,2) if trend>0 else (2,1)
        v[up]=v[0]
        v[down]=min(v[down],1-v[0])
    v[[3,5,9]]=np.maximum(0,v[[3,5,9]])
    v[[4,6]]=np.minimum(0,v[[4,6]])
    return v.tolist()

def coherent_objective(raw):
    from sklearn.isotonic import isotonic_regression
    v=raw.copy()
    reach=MULTI_TARGETS[:3]
    v.update(zip(reach,isotonic_regression([raw[k] for k in reach],increasing=False,y_min=0,y_max=1).tolist()))
    v["mfe_r"]=max(0.,raw["mfe_r"])
    v["mae_r"]=min(0.,raw["mae_r"])
    # A miss is censored at 30 minutes in the training target.
    p=v["p_one_before_sl"]
    if "minutes_conditional_on_hit" in raw:
        v["minutes_conditional_on_hit"]=float(np.clip(raw["minutes_conditional_on_hit"],0,30))
        v["restricted_minutes_to_one"]=(1-p)*30+p*v["minutes_conditional_on_hit"]
    else:v["restricted_minutes_to_one"]=float(np.clip(raw["restricted_minutes_to_one"],(1-p)*30,30))
    return v

def clock_hypotheses(x,forecast):
    """A prior counter-move followed by a resumption is distinct from a fresh breakout."""
    mom,acc,drift,brk,failed=x[:5];items={}
    for side,name in ((1,"buy"),(-1,"sell")):
        reasons=[]
        if side*drift>0 and side*mom>0:
            reasons.append("continuation")
            if side*(mom-acc)<0:reasons.append("pullback_resumed")
        if brk==side:reasons.append("breakout")
        if failed==-side and mom*side>0 and acc*side>0:reasons.append("confirmed_turn")
        if reasons:items[name]=dict(side=side,reasons=reasons,net_forecast_atr=forecast[10 if side==1 else 11])
    return items

def clock_alternatives(plan,path,bound,h,inputs):
    """Compare presealed orders on the same bid/ask path and terminal horizon."""
    side=plan["side"]
    if not side:return {"wait":0.}
    t,b,a=path
    start=bound+3*M;stop=start+h*M
    i,j=np.searchsorted(t,[start,stop])
    t,b,a=t[i:j+1],b[i:j+1],a[i:j+1]
    buy=a if side==1 else b
    sell=b if side==1 else a
    atr=inputs["atr"];point=inputs["point"]
    from .feed import FEE_RATE
    def value(entry,exit):
        return float((side*(sell[exit]-buy[entry])-(b[entry]+a[entry])*.5*FEE_RATE-2*point)/atr)
    entry={}
    within=t<=start+min(3*M,h*M//2)
    def first(mask):
        hits=np.flatnonzero(mask)
        return int(hits[0]) if len(hits) else None
    entry["immediate"]=0
    entry["better_price"]=first(within & (side*(buy-buy[0])<=-.15*atr))
    entry["confirmed"]=first(within & (t>=start+M) & (side*(sell-buy[0])>=.10*atr))
    level=plan.get("break_level")
    if level is not None:
        touch=first(within & (side*(sell-level)<=0))
        if touch is not None:
            entry["retest"]=first(within & (t>t[touch]) & (side*(sell-level)>=.1*atr))
        else:entry["retest"]=None
    result={k:dict(filled=v is not None,net_atr=value(v,-1) if v is not None else 0.) for k,v in entry.items()}
    target=plan.get("obstacle")
    if target is not None and side*(target-buy[0])>buy[0]*FEE_RATE+2*point:
        hit=first(side*(sell-target)>=0)
        result["structural_target"]=dict(filled=True,hit=hit is not None,net_atr=value(0,hit if hit is not None else -1))
    return result

def clock_tables(c):
    c.executescript("""create table if not exists market_clock(symbol text,bound integer,h integer,seal integer,
        inputs text,prediction text,state text,available integer,outcome text,alternatives text,primary key(symbol,bound,h));
        create index if not exists market_clock_pending on market_clock(state,bound);
        create table if not exists market_clock_reviews(symbol text,h integer,n integer,seal integer,model text,
        primary key(symbol,h,n));
        create table if not exists strategic_entry_blocks(bound integer primary key,seal integer not null,
        plan text not null,available integer,result text);
        create table if not exists strategic_entry_reviews(n integer primary key,seal integer,model text);""")

# All policies share one virtual risk unit, one pre-entry structure and a 30-minute exit ceiling.
MULTI_TARGETS=("p_half_before_sl","p_one_before_sl","p_one_half_before_sl","p_better_fill",
               "restricted_minutes_to_one","mfe_r","mae_r","immediate_net_r","wait_increment_r")

def multi_structure(row,close,spread,point,side,context,quote=None):
    from .feed import FEE_RATE
    atr=float(row.atr)
    high=float(close+row.distance_high*atr);low=float(close-row.distance_low*atr)
    support=context.get("support");resistance=context.get("resistance")
    stop,target=(low,resistance if resistance is not None else high) if side==1 else (high+spread,(support if support is not None else low)+spread)
    ref=float((quote[1] if side==1 else quote[0]) if quote else (close+spread if side==1 else close))
    cost=FEE_RATE*ref+2*point
    risk=side*(ref-stop)+cost
    if not (spread>=0 and point>0 and side*(ref-stop)>spread and side*(target-ref)>cost):return
    x=row.iloc[:10].to_numpy()
    features=[side*x[0],side*x[1],side*x[2],side*x[3],side*x[4],x[5],side*x[8],side*x[9],
              (ref-(low+high)/2)*side/atr,spread/risk,side*(target-ref)/risk,risk/atr]
    return dict(side=side,stop=stop,target=target,ref=ref,atr=atr,point=point,risk=risk,cost=cost,
        spread=spread,better=ref-side*.15*atr,level=high if side==1 else low+spread,features=features)

def multi_path(plan,path,bound,*,cost_scale=1.,latency_ms=0):
    """The caller verifies complete tick coverage. A missed fill earns zero on its reserved budget."""
    from .feed import FEE_RATE
    t,b,a=path;start=bound+3*M;end=start+30*M
    first,last=np.searchsorted(t,[start+latency_ms,end])
    if last>=len(t) or first>=last:return
    t,b,a=t[first:last+1],b[first:last+1],a[first:last+1]
    side=plan["side"];mid=(a+b)/2;half=(a-b)*cost_scale/2
    entry=mid+side*half;mark=mid-side*half
    sl,tp=plan["stop"],plan["target"];risk=plan["risk"];atr=plan["atr"]
    fee=(mid*FEE_RATE+2*plan["point"])*cost_scale
    def index(mask):
        hits=np.flatnonzero(mask)
        return int(hits[0]) if len(hits) else len(t)
    stop=index(side*(mark-sl)<=0);profit=index(side*(mark-tp)>=0)
    alive=(np.arange(len(t))<min(stop,profit)) & (t<=start+3*M)
    good=alive & (side*(tp-entry)>fee) & (side*(entry-sl)>0)
    eligible=lambda mask:index(good & mask)
    touch=index(alive & (side*(mark-plan["level"])<=0))
    retest=eligible((t>(t[touch] if touch<len(t) else end)) & (side*(mark-plan["level"])>=.1*atr))
    choices=dict(immediate=0 if good[0] else len(t),better_price=eligible(side*(entry-plan["better"])<=0),
                 confirmed=eligible((t>=start+M)&(side*(mark-entry[0])>=.1*atr)),retest=retest)
    legs={}
    for k,i in choices.items():
        if i==len(t):
            legs[k]=dict(net=0.,filled=False);continue
        size=1/max(risk,side*(entry[i]-sl)+fee[i])
        j=min(stop,profit,len(t)-1)
        legs[k]=dict(net=float((side*(mark[j]-entry[i])-fee[i])*size),filled=True,entry_ms=int(t[i]),exit_ms=int(t[j]),
            entry=float(entry[i]),exit=float(mark[j]),reason="sl" if j==stop else "tp" if j==profit else "horizon")
    # For reach labels extend past the chosen structural TP until the common SL or horizon.
    labels=None
    if choices["immediate"]==0:
        dist=side*(entry[0]-sl)
        move=side*(mark-entry[0])
        hits=[index((t<=end)&(move>=q*dist)) for q in (.5,1.,1.5)]
        before=[j<len(t) and j<stop for j in hits]
        valid=move[:min(np.searchsorted(t,end,side="right"),stop+1)]
        labels=[*map(float,before),float(legs["better_price"]["filled"]),
            float((t[hits[1]]-t[0])/M if before[1] else 30.),float(max(0,valid.max())/risk),
            float(min(0,valid.min())/risk),legs["immediate"]["net"],legs["better_price"]["net"]-legs["immediate"]["net"]]
    return dict(legs=legs,labels=labels)

def multi_plan(predictions,features,structures,phase,technical,objective_models):
    """Hypotheses frozen before the next prospective episode. Technical coverage may be unknown."""
    picks={}
    for h,p in predictions.items():
        side,reason=clock_side(features,p)
        picks["A"+str(h)]=dict(side=side,why=reason,timing="immediate")
    combined=np.mean([np.asarray(p)/math.sqrt(h/30) for h,p in predictions.items()],axis=0)
    side,reason=clock_side(features,combined)
    picks["B"]=dict(side=side,why=reason,timing="immediate")
    h=5 if phase in ("inicio","ruptura","aceleracion") else 15 if phase in ("retroceso","reversion","agotamiento") else 60 if phase=="continuacion" else 30
    picks["C"]=dict(picks["A"+str(h)],h=h)
    assessments={}
    for key,p in structures.items():
        model=objective_models.get(key)
        if not model:continue
        pred=clock_predict(model,p["features"],binary=(0,1,2,3))
        assessments[key]=dict(zip(MULTI_TARGETS,pred.tolist()))
        if "time_if_hit" in model:
            assessments[key]["minutes_conditional_on_hit"]=float(clock_predict(model["time_if_hit"],p["features"],binary=())[0])
    if technical is not None:
        original=int(technical.get("side",0))
        picks["D"]=dict(side=original,why=technical.get("arm","sin señal"),timing="immediate")
        p=assessments.get(str(original),{})
        picks["E"]=dict(picks["D"],timing="better_price" if p.get("wait_increment_r",0)>0 else "immediate")
    adaptive=picks["A30"].copy()
    if assessments.get(str(adaptive["side"]),{}).get("wait_increment_r",0)>0:adaptive["timing"]="better_price"
    picks["adaptive_price"]=adaptive
    for k in ("better_price","confirmed","retest"):picks[k]=dict(picks["A30"],timing=k)
    for p in picks.values():
        if p["side"] and str(p["side"]) not in structures:p.update(side=0,why="sin bracket estructural admisible")
        if p["timing"]=="retest" and p["why"]!="breakout":p.update(side=0,why="sin ruptura sellada")
    return dict(policies=picks,objectives_raw=assessments,objectives={k:coherent_objective(v) for k,v in assessments.items()},
        geometry=structures,phase=phase,technical=technical)

def multi_settle(plan,paths):
    out={}
    for k,p in plan["policies"].items():
        side=p["side"]
        out[k]=dict(paths[str(side)]["legs"][p["timing"]],side=side) if side else dict(net=0.,filled=False,side=0)
        out[k]["no_technical"]=plan["technical"] is not None and not plan["technical"].get("side")
        out[k]["correlations"]=plan.get("correlations",{})
    return dict(policies=out,targets={k:v["labels"] for k,v in paths.items()})

def multi_corr(raw,bound):
    grid=pd.date_range(end=dt(bound-5*M),periods=49,freq="5min")
    close=pd.DataFrame({s:b.close.reindex(grid) for s,b in raw.items() if not b.empty})
    return close.pct_change(fill_method=None).corr(min_periods=24)

def multi_metrics(rows,baseline="D"):
    """Paired episodes, fixed one-twelfth book weight; missing comparisons are excluded."""
    result={}
    for policy in sorted({k for _,_,legs in rows for k in legs}):
        pairs=[(b,s,legs[policy],legs[baseline]) for b,s,legs in rows if policy in legs and baseline in legs]
        if not pairs:continue
        blocks=defaultdict(float);shared=defaultdict(int);positions=defaultdict(list);legs=[];refs=[]
        for b,s,leg,ref in sorted(pairs,key=lambda p:p[0]):
            blocks[b]+=leg["net"]/12
            if s in CRYPTOS and leg["filled"]:shared[b,leg["side"]]+=1
            if leg["filled"]:positions[b].append((s,leg))
            legs.append(leg["net"]);refs.append(ref["net"])
        a,b=np.asarray(legs),np.asarray(refs);curve=np.cumsum([0.,*blocks.values()])
        loss=-a[a<0].sum();taken=sum(p[2]["filled"] for p in pairs)
        measured=correlated=0
        for group in positions.values():
            for i,(symbol,leg) in enumerate(group):
                for other,peer in group[:i]:
                    if max(leg["entry_ms"],peer["entry_ms"])>=min(leg["exit_ms"],peer["exit_ms"]):continue
                    rho=leg.get("correlations",{}).get(other)
                    if rho is not None:
                        measured+=1;correlated+=int(rho*leg["side"]*peer["side"]>=.7)
        result[policy]=dict(episodes=len(a),blocks=len(blocks),filled=taken,wins=int(sum(a>0)),positive_frequency=float(np.mean(a>0)),
            net_book_r=float(a.sum()/12),expectancy_per_opportunity=float(a.mean()),increment_book_r=float((a-b).sum()/12),
            pf=float(a[a>0].sum()/loss) if loss else None,dd_book_r=float(max(np.maximum.accumulate(curve)-curve)),
            new_wins=sum(int(not ref["filled"] and leg["net"]>0) for _,_,leg,ref in pairs),
            wins_without_technical=sum(int(leg.get("no_technical",False) and leg["net"]>0) for _,_,leg,ref in pairs),
            missed_profitable=sum(int(ref["net"]>0 and not leg["filled"]) for _,_,leg,ref in pairs),converted=int(sum((a>0)&(b<0))),
            amplified_book_r=float(np.maximum(a[b>0]-b[b>0],0).sum()/12),
            sacrificed_book_r=float(np.maximum(np.maximum(b,0)-np.maximum(a,0),0).sum()/12),
            introduced_loss_book_r=float(np.maximum(np.minimum(b,0)-np.minimum(a,0),0).sum()/12),
            max_crypto_same_side=max(shared.values(),default=0),overlap_pairs_with_rho=measured,correlated_pairs=correlated)
    return result

def clock_detail(c,start,stop,*,additional_baseline=False):
    if not c.execute("select 1 from sqlite_master where name='market_clock'").fetchone():return ([],{},{}) if additional_baseline else ([],{})
    rows=[];economy=[]
    for symbol,h,version,n,trained,blocks,correct,ev,actual in c.execute("""
        select symbol,h,json_extract(prediction,'$.historical_hash'),count(*),count(json_extract(prediction,'$.challenger_seal')),
        sum(state='mature' and available<? and bound%7200000=0),
        avg(case when state='mature' and available<? then ((json_extract(prediction,'$.frozen[0]')>=0.5)=json_extract(outcome,'$[0]')) end),
        avg(case when state='mature' and available<? then json_extract(prediction,'$.frozen[10]') end),
        avg(case when state='mature' and available<? then json_extract(outcome,'$[10]') end)
        from market_clock where seal<? group by 1,2,3""",(stop,stop,stop,stop,stop)):
        r=c.execute("""select count(*),max(json_extract(model,'$.sample_blocks')) from market_clock_reviews
            where symbol=? and h=? and seal<? and json_extract(model,'$.historical_hash')=?""",(symbol,h,stop,version)).fetchone()
        rows.append(dict(instrumento=symbol,min=h,version=version[:10],sellos=n,bloques=blocks,revisiones=r[0],
            inferencias_actualizadas=trained,faltan=max(0,(r[1]+30 if r[1] else 60)-blocks),
            acierto=correct,pronostico_compra_atr=ev,observado_compra_atr=actual))
    for b,s,v in c.execute("""select bound,symbol,json_extract(alternatives,'$.multi.policies') from market_clock
        where h=30 and bound%3600000=0 and available>=? and available<? and json_type(alternatives,'$.multi.policies')='object'""",(start,stop)):
        economy.append((b,s,json.loads(v)))
    by_key={(r["instrumento"],r["min"],r["version"]):r for r in rows}
    for sym,h,ver,x,p,y in c.execute("""select symbol,h,json_extract(prediction,'$.historical_hash'),inputs,prediction,outcome from market_clock
        where state='mature' and available>=? and available<? and json_type(prediction,'$.challenger')='array'""",(start,stop)):
        key=(sym,h,ver[:10]);p=json.loads(p);y=json.loads(y);x=json.loads(x)["x"]
        scores=[]
        for name in ("frozen","challenger"):
            side=clock_side(x,p[name])[0]
            scores.append(float(y[10 if side==1 else 11]) if side else 0.)
        item=by_key[key]
        item["predicciones_actualizadas_maduras"]=item.get("predicciones_actualizadas_maduras",0)+1
        item["incremento_consultivo_atr"]=item.get("incremento_consultivo_atr",0.)+scores[1]-scores[0]
    relative_technical=multi_metrics(economy)
    if additional_baseline:return rows,relative_technical,multi_metrics(economy,"A30")
    return rows,relative_technical

def multi_progress(c,start,stop):
    if not c.execute("select 1 from sqlite_master where name='market_clock'").fetchone():return []
    # Report the information actually available at the cutoff even for later-matured rows.
    rows=c.execute("""select json_extract(prediction,'$.multi.version'),count(*),count(distinct bound),
        sum(state='mature' and available<?),sum(available is null or available>=?),
        sum(state='mature' and available<? and bound%3600000=0),
        sum(json_type(prediction,'$.multi.technical')='object' and coalesce(json_extract(prediction,'$.multi.technical.side'),0)=0),
        count(json_extract(prediction,'$.multi.policies.D.side'))
        from market_clock where h=30 and seal>=? and seal<? and json_type(prediction,'$.multi')='object' group by 1""",
        (stop,stop,stop,start,stop))
    result=[dict(version=v[:12],sellos=n,instantes=t,maduros=ok,pendientes=p,excluidos=n-ok-p,
        maduros_ancla_horaria=a,sin_senal_tecnica=ns,referencia_tecnica_desconocida=n-covered) for v,n,t,ok,p,a,ns,covered in rows]
    # Audit the frozen raw outputs; retain even impossible predictions for scoring.
    def counters():return dict(lados=0,alcance_no_monotono=0,excursion_imposible=0,tiempo_fuera_del_horizonte=0)
    quality=defaultdict(counters);corrected=defaultdict(counters)
    for raw, in c.execute("""select json_extract(prediction,'$.multi') from market_clock
        where h=30 and seal>=? and seal<? and json_type(prediction,'$.multi.objectives')='object'""",(start,stop)):
        plan=json.loads(raw);version=plan["version"][:12]
        variants=[(quality[version],plan.get("objectives_raw",plan["objectives"]))]
        if "objectives_raw" in plan:variants.append((corrected[version],plan["objectives"]))
        for q,values in variants:
            for v in values.values():
                q["lados"]+=1
                q["alcance_no_monotono"]+=int(not 1>=v["p_half_before_sl"]>=v["p_one_before_sl"]>=v["p_one_half_before_sl"]>=0)
                q["excursion_imposible"]+=int(v["mfe_r"]<0 or v["mae_r"]>0)
                q["tiempo_fuera_del_horizonte"]+=int(any(not 0<=v[k]<=30 for k in ("restricted_minutes_to_one","minutes_conditional_on_hit") if k in v))
    for r in result:
        r["calidad_pronosticos_crudos"]=quality[r["version"]]
        r["calidad_pronosticos_coherentes"]=corrected[r["version"]]
    return result

def multi_objective_scores(c,start,stop):
    """One equally weighted score per clock block and objective; never infer labels for missing sides."""
    if not c.execute("select 1 from sqlite_master where name='market_clock'").fetchone():return []
    groups=defaultdict(lambda:defaultdict(list))
    for bound,plan,out in c.execute("""select bound,json_extract(prediction,'$.multi'),json_extract(alternatives,'$.multi.targets')
        from market_clock where h=30 and state='mature' and bound%3600000=0 and available>=? and available<?
        and json_type(alternatives,'$.multi.targets')='object'""",(start,stop)):
        plan=json.loads(plan)
        for side,labels in json.loads(out).items():
            pred=plan["objectives"].get(side)
            if labels is None or not pred:continue
            variants={"original":pred}
            if "objectives_raw" in plan:variants={"original pareado":plan["objectives_raw"][side],"coherente pareado":pred}
            for variant,forecast in variants.items():
                for j,k in enumerate(MULTI_TARGETS):
                    err=forecast[k]-labels[j]
                    groups[plan["version"],variant,k][bound].append([forecast[k],labels[j],err**2 if j<4 else abs(err)])
    values=[]
    for (version,variant,k),blocks in groups.items():
        estimate,observed,score=np.mean([np.mean(v,axis=0) for v in blocks.values()],axis=0)
        values.append(dict(version=version[:12],variante=variant,objetivo=k,bloques=len(blocks),pares=sum(map(len,blocks.values())),
            pronostico=float(estimate),observado=float(observed),metrica="Brier" if k in MULTI_TARGETS[:4] else "MAE",error=float(score)))
    return values

def clock_technical(c,s,bound,at):
    from evolution.demo_live import CRYPTO_PRIORITY
    if s in CRYPTOS:
        if not c.execute("select 1 from scans where symbol=? and bound=?",(s,bound)).fetchone():return
        found={a:json.loads(f) for a,f in c.execute("select arm,features from signals where symbol=? and ms=? and seal<=?",(s,bound,at))}
        for arm in CRYPTO_PRIORITY.get(s,()):
            if arm in found:return dict(side=int(found[arm]["side"]),arm=arm)
    else:
        from contextlib import closing
        from evolution22.status import ROOT,readonly
        if bound%(60*M)==0:
            with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as db:
                row=db.execute("select features from opportunities where id=? and decision_ms<=?",
                    (f"demo:evolution-b1-ne-v1:{s}:{bound}",at)).fetchone()
            if not row:return
            f=json.loads(row[0])
            if f.get("technical_reason")=="missing_closed_bar":return
            if f.get("gate") and f.get("side") in (-1,1) and f.get("regime")!="expansión":return dict(side=int(f["side"]),arm="B1-NE")
        specialist={"US Tech 100":("mean_reversion",30),"USDJPY":("volatility_expansion",15)}.get(s)
        if specialist and bound%(specialist[1]*M)==0:
            from evolution20.rules import session
            if s=="USDJPY" and session(pd.to_datetime([bound],unit="ms",utc=True))[0]!="Tokyo":return dict(side=0)
            with closing(readonly(ROOT/"specialist_lab/prospective/memory.sqlite3")) as db:
                row=db.execute("select technical,features from opportunities where symbol=? and strategy=? and minutes=? and signal_ms=? and sealed_ms<=? order by sealed_ms limit 1",
                    (s,*specialist,bound,at)).fetchone()
                if not row:
                    scan=db.execute("select scanned_ms from scans where symbol=? and minutes=? and signal_ms=? and scanned_ms<=? and state='scanned'",
                        (s,specialist[1],bound,at)).fetchone()
                    if scan:return dict(side=0,reason="completed_specialist_scan_no_candidate",scan_ms=scan[0])
                    return
            if row[0]=="ACCEPT":return dict(side=int(json.loads(row[1])["side"]),arm=specialist[0])
    return dict(side=0)

def clock_status(c,start,stop):
    if not c.execute("select 1 from sqlite_master where name='market_clock'").fetchone():return []
    result=[]
    for h in MARKET_HORIZONS:
        counts=dict(c.execute("""select state,count(*) from market_clock where h=? and seal>=? and seal<? group by state""",(h,start,stop)))
        versions=dict(c.execute("""select json_extract(prediction,'$.historical_hash'),count(*) from market_clock
            where h=? and seal>=? and seal<? group by 1 order by max(seal)""",(h,start,stop)))
        version=next(reversed(versions),None)
        blocks=defaultdict(list)
        for b,p,y in c.execute("""select bound,prediction,outcome from market_clock where h=? and state='mature'
            and seal>=? and available<? and bound%7200000=0 and json_extract(prediction,'$.historical_hash')=?
            order by bound,symbol""",(h,start,stop,version)):
            p=json.loads(p);y=json.loads(y)
            side=p["side"]
            blocks[b].append([(p["frozen"][0]-y[0])**2,y[10 if side==1 else 11] if side else 0.,
                              float(p["frozen"][0])-y[0]])
        values=np.array([np.mean(b,axis=0) for b in blocks.values()])
        shift=None
        if len(values)>=60:
            shift=float(values[-30:,0].mean()-values[-60:-30,0].mean())
        result.append(dict(horizonte_min=h,sellos=sum(counts.values()),estados=counts,bloques_evaluados=len(values),
            version_evaluada=version,sellos_por_version=versions,
            brier=float(values[:,0].mean()) if len(values) else None,
            sesgo_calibracion=float(values[:,2].mean()) if len(values) else None,
            neto_atr_por_bloque=float(values[:,1].mean()) if len(values) else None,
            cambio_brier_30_bloques=shift,revisiones_prospectivas=c.execute(
            "select count(*) from market_clock_reviews where h=? and seal>=? and seal<?",(h,start,stop)).fetchone()[0]))
    return result

def clock_review(c,at):
    # The predeclared 2h grid leaves at least 56 minutes after the longest label.
    for sym,h,n in c.execute("""select symbol,h,count(*) from market_clock where state='mature'
            and bound%7200000=0 and available<? group by symbol,h having count(*)>=60""",(at,)).fetchall():
        latest=c.execute("select json_extract(prediction,'$.historical_hash') from market_clock where symbol=? and h=? and seal<? order by bound desc limit 1",
                         (sym,h,at)).fetchone()
        ver=latest[0]
        prev=c.execute("""select max(coalesce(json_extract(model,'$.sample_blocks'),n)) from market_clock_reviews where symbol=? and h=?
            and json_extract(model,'$.historical_hash')=?""",(sym,h,ver)).fetchone()[0]
        rows=c.execute("""select inputs,prediction,outcome from market_clock where symbol=? and h=? and state='mature'
            and bound%7200000=0 and available<? and json_extract(prediction,'$.historical_hash')=? order by bound""",(sym,h,at,ver)).fetchall()
        data=[]
        for a,p,y in rows:
            p=json.loads(p);data.append((json.loads(a)["x"],p["frozen"],json.loads(y)))
        if len(data)<60 or prev and len(data)-prev<30:continue
        x,base,y=map(np.asarray,zip(*data));cut=3*len(y)//4
        model=clock_fit(x[:cut],y[:cut],base[:cut])
        forecast=clock_predict(model,x[cut:],base[cut:])
        model.update(historical_hash=ver,sample_blocks=len(data),holdout=len(y)-cut,train=cut,
            brier=float(np.mean((forecast[:,0]-y[cut:,0])**2)),
            frozen_brier=float(np.mean((base[cut:,0]-y[cut:,0])**2)),
            incremental_atr=float(np.mean([row[10 if a==1 else 11] if a else 0 for row,a in
                zip(y[cut:],[clock_side(u,v)[0] for u,v in zip(x[cut:],forecast)])])-
                np.mean([row[10 if a==1 else 11] if a else 0 for row,a in
                zip(y[cut:],[clock_side(u,v)[0] for u,v in zip(x[cut:],base[cut:])])])))
        c.execute("insert or ignore into market_clock_reviews values(?,?,?,?,?)",(sym,h,n,at,encode(model)))


def strategic_permissions():
    from contextlib import closing
    from evolution22.status import ROOT,readonly
    from evolution.demo_live import CRYPTO_PRIORITY,effective_epoch
    from evolution.bracket_pilot import flag_for
    with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as db:
        controls=dict(db.execute("select key,value from controls"))
        return {arm:(effective_epoch(db,s,arm),int(controls.get(flag_for(arm),0)))
                for s in CRYPTOS for arm in CRYPTO_PRIORITY[s]}


def strategic_plan(bound, markets, signals, permissions):
    """One shared research slot. No alternative gets a direction without a natural signal."""
    from evolution.demo_live import CRYPTO_PRIORITY
    from .pricing import bracket,session_ok
    menu=[]
    for f,vote in signals:
        s=f["symbol"];arm=f["arm"];side=int(f["side"]);m=markets[s]
        enabled,qualified=permissions.get(arm,(None,None))
        item=dict(arm=arm,symbol=s,side=side,phase=m["phase"],tf=int(f["minutes"]),family=f["strategy"])
        menu.append(item)
        # Require documented bracket qualification for the entire bracket-only experiment.
        if not enabled or bound<enabled or not qualified or bound<qualified:item["block"]="sin_calificacion_bracket";continue
        if not session_ok(bound):item["block"]="financiacion";continue
        spec=m["spec"];g=bracket(f,m["bid"],m["ask"],spec,1.)
        if not g:item["block"]="geometria";continue
        if m["occupied"]:item["block"]="exposicion_instrumento";continue
        spread=m["ask"]-m["bid"];cost=g["fee"]/spec["trade_contract_size"]+2*spec["point"]
        ref=m["ask"] if side==1 else m["bid"]
        risk=side*(ref-g["stop"])+cost
        if risk<=0 or risk*spec["trade_contract_size"]*spec["volume_min"]>10:
            item["block"]="lote_minimo";continue
        geo=dict(ref=ref,side=side,stop=g["stop"],target=g["target"],risk=risk,atr=f["atr"],
            point=spec["point"],better=ref-side*.15*f["atr"],level=f["close"])
        if side*(g["target"]-ref)<=cost:item["block"]="recorrido";continue
        key=str(side);x=m["x"]
        forecasts=[m["forecasts"][str(h)] for h in MARKET_HORIZONS]
        ev=np.array([p[10 if side==1 else 11] / math.sqrt(h/30) for h,p in zip(MARKET_HORIZONS,forecasts)])
        # All monetary scores use units of initial price risk.
        forecast=float(np.mean(ev))*m["atr"]/risk
        adj=vote.get("expected_r")
        uncertainty=vote.get("uncertainty")
        quality=(float(adj)/(1+max(0.,float(uncertainty or 0))) if adj is not None else 0.)
        friction=spread/risk
        corr=max([0.,*(side*np.sign(exp)*m["corr"].get(sym,0) for sym,exp in m["exposure"].items() if exp and sym!=s)])
        item.update(priority=(list(CRYPTO_PRIORITY).index(s),CRYPTO_PRIORITY[s].index(arm)),geo=geo,
            recover_level=(vote.get("shadow_confirmations") or {}).get("specialized",{}).get("retest_level"),
            uncertainty=uncertainty,source_ev=adj,score_c=quality-friction,
            score_d=forecast-friction,correlated=float(corr),persistence=side*x[8],momentum=side*x[0],
            score_e=None,doc_scope="bracket_qualified_virtual")
        structural=m["geometry"].get(key);obj=m["objectives"].get(key)
        if structural and obj:
            options=[(obj[name]*(1+rr)-1,rr) for name,rr in zip(MULTI_TARGETS[:3],(.5,1.,1.5))]
            proxy,rr=max(options)
            joint=structural.copy()
            joint["target"]=joint["ref"]+side*rr*abs(joint["ref"]-joint["stop"])
            if side*(joint["target"]-joint["ref"])>cost and joint["risk"]*spec["volume_min"]*spec["trade_contract_size"]<=10:
                item.update(joint=joint,target_r=rr,reach=obj,score_e=(proxy+quality+forecast)/3-friction-.10*corr,
                    timing="better_price" if obj["wait_increment_r"]>0 else "immediate")
    candidates=sorted((u for u in menu if "geo" in u),key=lambda u:u["priority"])
    def choose(items,key=None):
        return (max(items,key=lambda u:u[key]) if key else items[0]) if items else None
    return dict(protocol="strategic-entry-v1",candidates=menu,markets=markets,
        picks={p:u["arm"] if u else None for p,u in (
            ("A",choose(candidates)),("B",choose([u for u in candidates if u["family"]=="pullback"])),
            ("C",choose(candidates,"score_c")),("D",choose(candidates,"score_d")),
            ("E",choose([u for u in candidates if u["score_e"] is not None],"score_e")))})


def strategic_outcome(plan,tapes,bound,*,benchmarks=True):
    """Thirty-minute valuation with executable sides. Alternative books never send orders."""
    from .feed import FEE_RATE
    out={}
    for policy,arm in plan["picks"].items():
        if not arm:
            out[policy]=dict(net=0.,filled=False);continue
        u=next(v for v in plan["candidates"] if v["arm"]==arm)
        sym=u["symbol"];m=plan["markets"][sym];tape=tapes.get(sym)
        if tape is None:out[policy]=None;continue
        t,b,a=tape;side=u["side"];g=u["joint"] if policy=="E" else u["geo"]
        mode=u["timing"] if policy=="E" else "confirmed" if policy=="B" else "immediate"
        if policy=="C_price":
            # The anchor quote is observable before waiting. Require improvement
            # over both that executable side and the quote at the original seal.
            i=np.searchsorted(t,bound+3*M)
            price=a[i] if side==1 else b[i]
            better=side*min(side*g["better"],side*price-.15*g["atr"])
            g=dict(g,better=better);mode="better_price"
        if policy=="B":
            level=u["recover_level"];mark=b if side==1 else a;prices=a if side==1 else b
            leg=dict(filled=False);previous=False
            # Use archived chart bid for the technical level, account sides for fills.
            chart=b+m["markup"]
            for close in range(bound+5*M,bound+min(2*u["tf"]+1,30)*M+1,5*M):
                lo,hi=np.searchsorted(t,[close-5*M,close]);k=np.searchsorted(t,close,"right")
                if hi<=lo or k>=len(t):break
                intact=(side*(mark[:k+1]-g["stop"])>0)&(side*(g["target"]-mark[:k+1])>0)
                if not intact.all():break
                held=side*(chart[hi-1]-level)>0 if level is not None else False
                if previous and held and t[k]-close<=30000 and side*(prices[k]-g["stop"])>0 and side*(g["target"]-prices[k])>g["point"]*2:
                    last=np.searchsorted(t,bound+33*M);path=mark[k:last+1]
                    hit=np.flatnonzero((side*(path-g["stop"])<=0)|(side*(g["target"]-path)<=0))
                    j=k+hit[0] if len(hit) else last
                    leg=dict(filled=True,entry=float(prices[k]),exit=float(mark[j]),entry_ms=int(t[k]),exit_ms=int(t[j]));break
                previous=held and np.min(side*(chart[lo:hi]-level))<=0
        else:leg=multi_path(g,tape,bound)["legs"][mode]
        if not leg["filled"]:out[policy]=dict(net=0.,filled=False);continue
        start,end=leg["entry_ms"],leg["exit_ms"];price=leg["entry"];i,j=np.searchsorted(t,[start,end])
        spec=m["spec"];size=spec["trade_contract_size"];step=spec["volume_step"]
        fee=(a[i]+b[i])*.5*FEE_RATE+2*spec["point"]
        risk=max(g["risk"],side*(price-g["stop"])+fee)*size
        # Same ten-dollar cap and unleveraged cash limit for every virtual alternative.
        volume=math.floor(min(10/risk,8000/(size*price),spec["volume_max"])/step+1e-10)*step
        if volume<spec["volume_min"]:out[policy]=dict(net=0.,filled=False,reason="lote_o_capital");continue
        pnl=((b[i:j+1] if side==1 else a[i:j+1])-price)*side*volume*size-fee*volume*size
        net=(leg["exit"]-price)*side*volume*size-fee*volume*size
        peak=np.maximum.accumulate(np.r_[0.,pnl])
        out[policy]=dict(filled=True,net=net,arm=arm,phase=u["phase"],entry_ms=start,exit_ms=end,
            entry_price=price,exit_price=leg["exit"],
            family=u["family"],volume=volume,risk=risk*volume,peak=float(peak[-1]),low=float(min(0,pnl.min())),
            within_dd=float(np.max(peak-np.r_[0.,pnl])),direction_correct=bool(side*((a[j]+b[j])-(a[i]+b[i]))>0))
    if benchmarks and "c_entry_trial" in plan:
        out["c_entry_trial"]=c_entry_outcome(plan,tapes,bound)
    if benchmarks:
        profitable=set()
        for u in plan["candidates"]:
            if "geo" not in u:continue
            trial=dict(plan,picks={"A":u["arm"]})
            v=strategic_outcome(trial,tapes,bound,benchmarks=False)["A"]
            if v is None:
                out["available_winners"]=None
                return out
            if v["filled"] and v["net"]>0:profitable.add((u["symbol"],u["side"]))
        out["available_winners"]=sorted(profitable)
    return out


def c_entry_plan(plan):
    arm=plan["picks"]["C"]
    others=sorted((u for u in plan["candidates"] if "geo" in u and u["arm"]!=arm),
                  key=lambda u:(-u["score_c"],u["priority"]))
    return dict(version="c-entry-price-v1",immediate=arm,other=others[0]["arm"] if others else None)


def c_entry_outcome(plan,tapes,bound):
    cfg=plan["c_entry_trial"]
    trial=dict(plan,picks={"C":cfg["immediate"],"C_price":cfg["immediate"],"C_other":cfg["other"]})
    values=strategic_outcome(trial,tapes,bound,benchmarks=False)
    if cfg["other"] is None:values["C_other"]=dict(filled=False,net=0.,reason="sin_otro_especialista")
    return values


def strategic_clock(c,bound):
    if not c.execute("select 1 from strategic_entry_blocks where bound=?",(bound,)).fetchone() and bound<=now()<bound+170000:
        frame=c.execute("select data,seal from market_frames where bound=?",(bound,)).fetchone()
        markets={}
        for sym in CRYPTOS if frame else ():
            batch={h:(json.loads(x),json.loads(p)) for h,x,p in c.execute(
                "select h,inputs,prediction from market_clock where bound=? and symbol=?",(bound,sym))}
            if len(batch)!=4:break
            inputs,packet=batch[30];multi=packet.get("multi")
            if not multi or packet.get("technical_reference",{}).get("state") not in ("signal","no_signal"):break
            ctx=json.loads(frame[0]);spec=mt.symbol_info(sym)
            if spec is None:break
            q=multi["quote_ms"]
            ticks=mt.copy_ticks_range(sym,dt(q-5000),dt(q+1000),mt.COPY_TICKS_ALL)
            exact=ticks[(ticks["time_msc"]<=q)&(ticks["bid"]>0)&(ticks["ask"]>=ticks["bid"])] if ticks is not None else []
            if not len(exact):break
            spread=multi["ask"]-multi["bid"];arch=exact[-1]
            markets[sym]=dict(bid=multi["bid"],ask=multi["ask"],markup=(spread-(arch["ask"]-arch["bid"]))/2,
                spec={k:getattr(spec,k) for k in STRATEGIC_SPEC},phase=multi["phase"],atr=inputs["atr"],x=inputs["x"],
                geometry=multi["geometry"],objectives=multi["objectives"],forecasts={str(h):v[1]["frozen"] for h,v in batch.items()},
                corr=ctx["correlations"][sym],exposure=ctx["exposure"],occupied=bool(ctx["exposure"].get(sym)))
        if len(markets)==4:
            signals=[(json.loads(f),json.loads(v)) for f,v in c.execute("select features,vote from signals where market='crypto' and ms=? and seal<=? order by arm",(bound,now()))]
            plan=strategic_plan(bound,markets,signals,strategic_permissions())
            plan["c_entry_trial"]=c_entry_plan(plan)
            plan["review_inputs"]=strategic_inputs(plan)
            previous=c.execute("select seal,model from strategic_entry_reviews where seal<? order by n desc limit 1",(bound,)).fetchone()
            if previous:
                pred=clock_predict(json.loads(previous[1]),plan["review_inputs"],binary=())
                plan["review_prediction"]=dict(seal=previous[0],delta_usd=pred.tolist(),policy="ABCDE"[int(np.argmax(pred))])
            seal=now()
            if seal<bound+3*M:
                c.execute("insert or ignore into strategic_entry_blocks(bound,seal,plan) values(?,?,?)",(bound,seal,encode(plan)))
    for b,body in c.execute("select bound,plan from strategic_entry_blocks where available is null and bound+?<? order by bound limit 12",(33*M+15000,now())).fetchall():
        plan=json.loads(body);tapes={}
        for s in {u["symbol"] for u in plan["candidates"] if "geo" in u}:
            m=plan["markets"][s];raw=mt.copy_ticks_range(s,dt(b+3*M),dt(b+33*M+15000),mt.COPY_TICKS_ALL)
            if raw is not None:
                tape=(raw["time_msc"],raw["bid"]-m["markup"],raw["ask"]+m["markup"])
                if clock_labels(tape,b,30,m["atr"],m["spec"]["point"],1) is not None:tapes[s]=tape
        outcomes=strategic_outcome(plan,tapes,b)
        if None in outcomes.values() and now()<b+40*M:continue
        c.execute("update strategic_entry_blocks set available=?,result=? where bound=? and available is null",(now(),encode(outcomes),b))
    strategic_review(c,now())


STRATEGIC_SPEC=("volume_min","volume_step","volume_max","trade_tick_size","point","trade_stops_level","trade_contract_size")


def strategic_inputs(plan):
    menu=[u for u in plan["candidates"] if "geo" in u]
    return [len(menu),len({u["symbol"] for u in menu}),sum(u["family"]=="pullback" for u in menu),
            *[max((u[key] for u in menu if u.get(key) is not None),default=0.) for key in
              ("score_c","score_d","score_e","correlated","persistence","momentum")]]


def strategic_review(c,at):
    previous=c.execute("select coalesce(max(n),0) from strategic_entry_reviews").fetchone()[0]
    rows=c.execute("""select plan,result from strategic_entry_blocks where available<? and bound%7200000=0
        and json_type(plan,'$.review_inputs')='array' and json_type(plan,'$.picks.A')='text' order by bound""",(at,))
    sample=[]
    for plan,out in rows:
        o=json.loads(out)
        if any(o.get(k) is None for k in "ABCDE") or not any(o[k]["filled"] for k in "ABCDE"):continue
        sample.append((json.loads(plan)["review_inputs"],[o[k]["net"]-o["A"]["net"] for k in "ABCDE"]))
    n=len(sample)
    if n<60 or previous and n-previous<30:return
    x,y=map(np.asarray,zip(*sample));cut=3*n//4
    model=clock_fit(x[:cut],y[:cut]);pred=clock_predict(model,x[cut:],binary=())
    increments=y[cut:][np.arange(n-cut),np.argmax(pred,axis=1)]
    model.update(train=cut,holdout=n-cut,delta_holdout_usd=float(increments.sum()),authority="consultative")
    c.execute("insert or ignore into strategic_entry_reviews values(?,?,?)",(n,at,encode(model)))


def strategic_metrics(rows,*,event_grid=False):
    """A single non-overlapping, common 35-minute grid; no reuse of simultaneous exposures."""
    paired=[];next_free=0
    for b,p,o in sorted(rows,key=lambda r:r[0]):
        if event_grid:
            if b<next_free or not any(p["picks"].values()):continue
            next_free=b+35*M
        elif b%(35*M):continue
        if all(o.get(k) is not None for k in "ABCDE"):paired.append((b,p,o))
    result={}
    for k in "ABCDE":
        curve=peak=dd=floating=0.;wins=losses=filled=correct=new=converted=missed=0
        pos=neg=amplified=sacrificed=0.;by=defaultdict(lambda:[0,0.]);opportunities_missed=covered=0
        for _,p,o in paired:
            v=o[k];a=o["A"]["net"];net=v["net"]
            if v["filled"]:
                filled+=1;correct+=int(v["direction_correct"])
                key=v["family"]+"/"+v["phase"];by[key][0]+=1;by[key][1]+=net
                floating=max(floating,peak-(curve+v["low"]),v["within_dd"])
                peak=max(peak,curve+v["peak"])
            curve+=net;floating=max(floating,peak-curve)
            wins+=int(net>0);losses+=int(net<0);pos+=max(0,net);neg-=min(0,net)
            new+=int(net>0 and not o["A"]["filled"]);converted+=int(net>0 and a<0)
            missed+=int(a>0 and net<=0)
            if o.get("available_winners") is not None:
                covered+=1
                winners=set(map(tuple,o["available_winners"]))
                if net>0 and p:
                    u=next(u for u in p["candidates"] if u["arm"]==v["arm"])
                    winners.discard((u["symbol"],u["side"]))
                opportunities_missed+=len(winners)
            amplified+=max(0,net-a) if a>0 else 0
            sacrificed+=max(0,a-max(0,net)) if a>0 else 0
        closes=np.cumsum([0,*[o[k]["net"] for _,_,o in paired]])
        dd=float(np.max(np.maximum.accumulate(closes)-closes))
        result[k]=dict(blocks=len(paired),filled=filled,wins=wins,losses=losses,net_usd=curve,
            ev_block=curve/len(paired) if paired else None,ev_trade=curve/filled if filled else None,
            profitable_frequency=wins/len(paired) if paired else None,pf=pos/neg if neg else None,
            realized_dd=dd,floating_dd=floating,direction_accuracy=correct/filled if filled else None,
            new_wins=new,converted=converted,missed_original=missed,amplified=amplified,sacrificed=sacrificed,
            available_profitable_omitted=opportunities_missed,coverage_profitable_menu=covered,by_family_phase=dict(by))
    return result


def strategic_daily(c,start,stop):
    if not c.execute("select 1 from sqlite_master where name='strategic_entry_blocks'").fetchone():return []
    rows=[];event_rows=[];next_free=0
    for b,body,out,avail in c.execute("select bound,plan,result,available from strategic_entry_blocks where available<? order by bound",(stop,)):
        p=json.loads(body)
        event=b>=next_free and any(p["picks"].values())
        if event:next_free=b+35*M
        if avail<start or not event and b%(35*M):continue
        row=(b,p,json.loads(out))
        if b%(35*M)==0:rows.append(row)
        if event:event_rows.append(row)
    return [dict(policy=k+"/"+label,**v) for label,book,event in (("reloj",rows,False),("senal",event_rows,True))
            for k,v in strategic_metrics(book,event_grid=event).items()]


def c_entry_daily(c,start,stop):
    if not c.execute("select 1 from sqlite_master where name='strategic_entry_blocks'").fetchone():return []
    free=0;rows=[]
    for b,avail,body,result in c.execute("""select bound,available,json_extract(plan,'$.c_entry_trial'),
        json_extract(result,'$.c_entry_trial') from strategic_entry_blocks where seal<? and
        json_type(plan,'$.picks.C')='text' order by bound""",(stop,)):
        if b<free:continue
        free=b+35*M
        if avail is None or not start<=avail<stop or not body or not result:continue
        refs=json.loads(body);out=json.loads(result)
        if any(out.get(k) is None for k in ("C","C_price","C_other")):continue
        rows.append((refs,out))
    values=[]
    for k in ("C","C_price","C_other"):
        # A switch is measurable only when a different qualified arm existed.
        pairs=[(v[k],v["C"]) for p,v in rows if k!="C_other" or p["other"] is not None]
        values.append(dict(policy=k,pairs=len(pairs),filled=sum(v["filled"] for v,_ in pairs),
            wins=sum(v["net"]>0 for v,_ in pairs),new=sum(v["net"]>0>=a["net"] for v,a in pairs),
            missed=sum(a["net"]>0>=v["net"] for v,a in pairs),net=sum(v["net"] for v,_ in pairs),
            increment=sum(v["net"]-a["net"] for v,a in pairs)))
    return values

def clock_cycle(c,bundle,bound,at,collect):
    from .feed import TRAD
    retry=False
    if collect and at-bound<150000:
        raw={s:bars(s,mt.TIMEFRAME_M5,dt(bound-6*3600000),dt(bound-1)) for s in CRYPTOS+TRAD}
        corr=multi_corr(raw,bound) if bundle.get("multi") else None
        for s,b in raw.items():
            if b.empty or (s in CRYPTOS and any(raw[k].empty for k in ("BTCUSD","ETHUSD"))):continue
            if not any(s+"/"+str(h) in bundle["models"] for h in MARKET_HORIZONS):continue
            if c.execute("select count(*) from market_clock where symbol=? and bound=?",(s,bound)).fetchone()[0]==len(MARKET_HORIZONS):continue
            frame,_=clock_features(b,s,raw)
            if frame.empty or frame.index[-1]!=dt(bound):continue
            f=frame.iloc[-1];x=f.iloc[:-1].tolist();spec=mt.symbol_info(s)
            if spec is None:continue
            context=phase_metrics(b,bound);phase=context.get("phase");last=float(b.close.iloc[-1])
            forecasts={h:clock_predict(bundle["models"][s+"/"+str(h)],x) for h in MARKET_HORIZONS if s+"/"+str(h) in bundle["models"]}
            lookup=now()
            technical=clock_technical(c,s,bound,lookup) if bundle.get("multi") else None
            if bundle.get("multi") and technical is None and lookup-bound<90000:
                retry=True
                continue
            reference=dict(state="unknown" if technical is None else "signal" if technical["side"] else "no_signal",
                asof_ms=lookup,bound=bound,source="crypto_scan" if s in CRYPTOS else "traditional_schedule_and_decisions",
                decision=technical)
            for h in MARKET_HORIZONS:
                key=s+"/"+str(h);model=bundle["models"].get(key)
                if model is None:continue
                pred=forecasts[h];side,why=clock_side(x,pred)
                packet=dict(frozen=pred.tolist(),historical_hash=bundle["version"],side=side,thesis=why)
                packet.update(coherent_forecast=coherent_market(pred,x[2]),technical_reference=reference,
                    validation_version="coherent-reference-v1")
                packet["hypotheses"]=clock_hypotheses(x,pred)
                if technical is None:
                    packet.update(model_side=side,model_thesis=why,side=0,thesis="reference_unavailable",
                        market_hypotheses=packet["hypotheses"],hypotheses={})
                packet["break_level"]=float(last+(f.distance_high if side==1 else -f.distance_low)*f.atr) if why=="breakout" else None
                packet["obstacle"]=context.get("resistance" if side==1 else "support") if side else None
                if h==30 and bundle.get("multi") and len(forecasts)==4:
                    q=mt.symbol_info_tick(s);receipt=now()
                    if q and bound<=q.time_msc<=receipt and receipt-q.time_msc<15000 and q.ask>=q.bid>0:
                        structures={str(d):g for d in (1,-1) if (g:=multi_structure(f,last,q.ask-q.bid,spec.point,d,context,(q.bid,q.ask)))}
                        packet["multi"]=multi_plan(forecasts,x,structures,phase,technical,bundle["multi"]["models"].get(s,{}))
                        if technical is None:
                            packet["multi"]["policies"]={}
                            packet["multi"]["comparison_status"]="reference_unavailable"
                        packet["multi"].update(version=bundle["multi"]["version"],quote_ms=q.time_msc,bid=q.bid,ask=q.ask)
                        packet["multi"]["correlations"]=corr[s].dropna().to_dict() if s in corr else {}
                row=c.execute("select seal,model from market_clock_reviews where symbol=? and h=? and seal<? order by seal desc limit 1",(s,h,bound)).fetchone()
                if row:
                    update=json.loads(row[1])
                    if update["historical_hash"]==bundle["version"]:
                        packet["challenger"]=clock_predict(update,x,pred).tolist();packet["challenger_seal"]=row[0]
                        packet["coherent_challenger"]=coherent_market(packet["challenger"],x[2])
                seal=now()
                if not bound<=seal<bound+3*M:continue
                c.execute("insert or ignore into market_clock values(?,?,?,?,?,?,'pending',null,null,null)",(s,bound,h,seal,
                    encode(dict(x=x,atr=f.atr,point=spec.point,phase=phase)),encode(packet)))
    for s,b,h,seal,inputs,packet in c.execute("""select symbol,bound,h,seal,inputs,prediction from market_clock where state='pending'
        and bound+(3+h)*60000+15000<? order by bound,h limit 96""",(at,)).fetchall():
        f=json.loads(inputs);a=b+3*M;e=a+h*M
        raw=mt.copy_ticks_range(s,dt(a),dt(e+15000),mt.COPY_TICKS_ALL)
        if raw is None:continue
        y=clock_labels((raw["time_msc"],raw["bid"],raw["ask"]),b,h,f["atr"],f["point"],np.sign(f["x"][2]))
        if y is None and at<e+5*M:continue
        # Rollover charges cannot be inferred from a prospective market episode.
        rollover=a//3600000!=e//3600000 and dt(e).hour in (0,21,22,23)
        state="unpriced_rollover" if rollover else "mature" if y is not None else "coverage_gap"
        alternatives=clock_alternatives(json.loads(packet),(raw["time_msc"],raw["bid"],raw["ask"]),b,h,f) if state=="mature" else None
        if alternatives is not None:
            alternatives["by_direction"]={name:dict(reasons=item["reasons"],net_atr=y[10 if item["side"]==1 else 11])
                for name,item in json.loads(packet).get("hypotheses",{}).items()}
            plan=json.loads(packet).get("multi")
            if plan:
                tape=(raw["time_msc"],raw["bid"],raw["ask"])
                alternatives["multi"]=multi_settle(plan,{k:multi_path(g,tape,b) for k,g in plan["geometry"].items()})
        c.execute("update market_clock set state=?,available=?,outcome=?,alternatives=? where symbol=? and bound=? and h=? and state='pending'",
            (state,now(),encode(y) if state=="mature" else None,encode(alternatives) if alternatives is not None else None,s,b,h))
    if bundle.get("multi"):strategic_clock(c,bound)
    clock_review(c,at)
    return retry

