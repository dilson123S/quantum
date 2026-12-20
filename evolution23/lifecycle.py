"""Read-only crypto lifecycle lab. Policy v1 is frozen before prospective collection."""
from contextlib import closing
from functools import lru_cache
import hashlib
import json
import math
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd
from evolution22.status import ROOT, readonly
from evolution26.feed import mt, dt, now, FEE_RATE
from evolution.demo_live import LIVE_DB, authority
from .experience import DB
from evolution.bracket_pilot import POLICY,POLICIES

M=60000
PATH=ROOT/"evolution23/results/lifecycle.sqlite3"
VERSION="crypto-lifecycle-v1"
EXIT=("TIME60","EXTEND90","EXTEND120","EXTEND180","INVALIDATION","PROTECT","ATR_TRAIL","CONTINUATION")
ENTRY=("IMMEDIATE","CONFIRM","BETTER_PRICE","ONE_CORRELATED","HALF","ABSTAIN")
def dump(x):
    return json.dumps(x,allow_nan=False,sort_keys=True,default=lambda v:v.item())

def setup(db):
    db.executescript("""
    pragma journal_mode=WAL;
    create table if not exists cases(ticket integer primary key,signal text unique,arm text,state text,actual real,details text,complete integer);
    create table if not exists decisions(ticket integer,bar integer,origin text,sealed integer,payload text,digest text,primary key(ticket,bar,origin));
    create table if not exists alternatives(ticket integer,policy text,version text,exit_ms integer,net real,details text,primary key(ticket,policy,version));
    create table if not exists config(key text primary key,value integer);
    """)
    db.execute("create table if not exists policy_registry(version text primary key,registered_ms integer,code_sha256 text)")
    db.execute("create table if not exists advice_checks(ticket integer,bar integer,seal integer,mark_ms integer,score_ms integer,hold_minus_close_usd real,primary key(ticket,bar))")
    if "assessment" not in {r[1] for r in db.execute("pragma table_info(advice_checks)")}:
        db.execute("alter table advice_checks add column assessment text")
    db.execute("create table if not exists ticket_context(ticket integer primary key,source_id text unique,context_seal integer,entry_ms integer,votes text)")
    db.execute("create table if not exists advice_policy_close(ticket integer,bar integer,seal integer,exit_ms integer,delta_usd real,evidence text,primary key(ticket,bar))")
    db.execute("create table if not exists code_revisions(hash text primary key,first_seen_ms integer,version text)")
    with db:
        db.execute("insert or ignore into code_revisions values(?,?,?)",(hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),now(),VERSION))
        db.execute("insert or ignore into config values('start',?)",(now(),))
        db.execute("insert or ignore into policy_registry values(?,?,?)",
                   (VERSION,now(),hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))

def bars(sym,start,end):
    raw=mt.copy_rates_range(sym,mt.TIMEFRAME_M5,dt(start-32*5*M),dt(end))
    if raw is None or len(raw)<21:raise ValueError("insufficient_M5_"+sym)
    b=pd.DataFrame(raw).set_index("time")
    b.index=b.index*1000+5*M
    return b[~b.index.duplicated()].sort_index()

class MissingClosedContext(ValueError):
    def __init__(self,bar):
        super().__init__("missing_closed_context")
        self.bar=bar


def context(b,btc,at,side):
    # All windows end at a bar close, including BTC returns.
    w=b.loc[:at].tail(22);ref=btc.loc[:at]
    if len(w)<21 or at-w.index[-1]>=5*M:raise MissingClosedContext(at)
    c=w.close;last=w.iloc[-1];past=w.iloc[:-1]
    tr=pd.concat([w.high-w.low,(w.high-c.shift()).abs(),(w.low-c.shift()).abs()],axis=1).max(axis=1)
    atr=float(tr.tail(16).mean())
    if atr<=0:raise ValueError("zero_ATR")
    mom=side*(c.iloc[-1]-c.iloc[-4])/atr
    old=side*(c.iloc[-2]-c.iloc[-5])/atr
    support=float(past.low.tail(6).min());resistance=float(past.high.tail(6).max())
    intact=bool(last.close>=support if side==1 else last.close<=resistance)
    extreme=(last.high-last.close if side==1 else last.close-last.low)/atr
    corr=c.pct_change().corr(ref.close.pct_change().reindex(c.index))
    return dict(bar_ms=int(w.index[-1]),momentum_atr=float(mom),improving=bool(mom>old),
        intact=intact,exhaustion=bool(extreme>.65),reversal_risk=bool(not intact or mom<0),
        support=support,resistance=resistance,atr=atr,retracement_atr=float(extreme),
        btc_move_pct=float(100*(ref.close.iloc[-1]/ref.close.iloc[-4]-1)) if len(ref)>=4 and ref.index[-1]==w.index[-1] else None,
        btc_corr=float(corr) if math.isfinite(corr) else None,
        favorable=bool(intact and mom>0 and mom>=old and extreme<=.65))

def attribution(f,p):
    data=json.loads((ROOT/"evolution26/results/advisers.json").read_text())
    model=data["models"].get(f["arm"])
    if not model or p.get("version")!=data["version"]:return {}
    x=[1,f["eff"],min(4,f["vol"]),max(-4,min(4,f["z"]*f["side"])),int(f["weekend"]),f["side"]*f["context"]]
    terms=dict(zip(("intercept","efficiency","relative_volatility","directional_z","weekend","alignment"),
                   [float(a*b) for a,b in zip(x,model["coef"])]))
    return terms if abs(sum(terms.values())-p["expected_r"])<1e-6 else {}

def policy_exit(policy,q,entry,px,side,stop,target,volume,scale,ctx,limit):
    # Decisions from a completed bar apply only to the following tick.
    hard={"EXTEND90":90,"EXTEND120":120,"EXTEND180":180,"CONTINUATION":180}.get(policy,60)
    times=q["time_msc"];marks=q["bid" if side==1 else "ask"]
    i=int(np.searchsorted(times,entry,side="right"));initial_stop=stop;lastbar=None
    while i<len(q):
        t=int(times[i]);mark=float(marks[i])
        if side*(mark-stop)<=0:return i,"protected_stop"
        if side*(mark-target)>=0:return i,"target"
        if t>=entry+hard*M:return i,"time"
        bar=(t-1)//(5*M)*(5*M)
        if policy!="TIME60" and (bar!=lastbar or t>=entry+60*M):
            c=ctx(bar)
            if policy=="EXHAUSTION" and c.get("exhaustion") and not c["improving"]:return i,"exhaustion"
            if policy=="INVALIDATION" and not c["intact"]:return i,"structure"
            if t>=entry+60*M and not c["favorable"]:return i,"extension_denied"
            if policy=="CONTINUATION" and not c["favorable"]:return i,"momentum_structure"
            if bar!=lastbar and policy in ("ATR_TRAIL","PROTECT"):
                if side*(mark-px)>=abs(px-initial_stop)*.5:
                    proposed=mark-side*c["atr"] if policy=="ATR_TRAIL" else px
                    stop=side*max(side*stop,side*proposed)
        lastbar=bar;i+=1
    return None,None

def simulate(q,r,f,ctx,spec,concurrent,at):
    p=r["packet"];side=int(f["side"]);volume=r["volume"];scale=spec.trade_contract_size
    entry=r["entry_time_ms"];px=r["diagnostics"]["executed_price"];stop=p["stop_loss"];tp=p["take_profit"]
    ts=q["time_msc"];prices=q["ask" if side==1 else "bid"];marks=q["bid" if side==1 else "ask"]
    if len(ts)==0:return {}
    answer={}
    for name in EXIT+ENTRY:
        t=entry;price=px;lot=volume
        if name=="ABSTAIN" or name=="ONE_CORRELATED" and concurrent:
            answer[name]=(entry,0.,dict(reason="abstention",lot=0));continue
        if name=="HALF":
            step=spec.volume_step
            lot=round(math.floor(volume*.5/step+1e-9)*step,8)
            if lot<spec.volume_min:
                answer[name]=(entry,0.,dict(reason="below_contract_minimum",lot=0));continue
        if name in ("BETTER_PRICE","CONFIRM"):
            # Expire after five minutes. Structural stop and target stay anchored.
            window=(ts>entry)&(ts<=entry+5*M)
            if name=="CONFIRM":
                bar=(entry//(5*M)+1)*5*M
                if bar>at:continue
                try:confirmation=ctx(bar)
                except MissingClosedContext as gap:
                    answer[name]=(gap.bar,None,dict(unpriced_reason=str(gap)))
                    continue
                window &= (ts>bar)&confirmation["favorable"]
            else:window &= (price-prices)*side>=.15*abs(px-stop)
            indices=np.flatnonzero(window)
            if not len(indices):
                if at>=entry+5*M:answer[name]=(entry+5*M,0.,dict(reason="no_fill",lot=0))
                continue
            i=indices[0];price=float(prices[i]);t=int(ts[i])
            if min((price-stop)*side,(tp-price)*side)<=0:
                answer[name]=(t,0.,dict(reason="invalid_bracket",lot=0));continue
        try:i,reason=policy_exit(name if name in EXIT else "TIME60",q,t,price,side,stop,tp,lot,scale,ctx,at)
        except MissingClosedContext as gap:
            answer[name]=(gap.bar,None,dict(unpriced_reason=str(gap)))
            continue
        if i is None:continue
        end=int(ts[i]);exit_px=float(marks[i])
        gross=(exit_px-price)*side*lot*scale
        # Bid/ask already includes spread. Costs from a different exit cannot be treated as observed.
        est=price*lot*scale*FEE_RATE
        answer[name]=(end,round(gross,2),dict(reason=reason,entry_ms=t,exit_ms=end,entry=price,exit=exit_px,lot=lot,
             bid=float(q["bid"][i]),ask=float(q["ask"][i]),fee_stress_usd=est,net_with_fee_stress=round(gross-est,2),
             basis="MT5 bid/ask; zero additional fee/carry/slippage scenario, execution unconfirmed"))
    return answer

def score_advice(advice,observed,marks,end,until,exit_ms,hold_delta,side,scale,stop,entry):
    """Increment vs closing at first post-seal mark; retain actual protection."""
    if advice=="PROTECT":
        protected=side*max(side*stop,side*entry)
        before_exit=(observed<end) if end and end<=until else np.ones(len(observed),dtype=bool)
        hits=np.flatnonzero(((marks-protected)*side<=0)&before_exit)
        if len(hits):
            i=int(hits[0])
            return (float(marks[i])-float(marks[0]))*side*scale,int(observed[i])
        return hold_delta,exit_ms
    if advice=="HOLD":return hold_delta,exit_ms
    if advice=="CLOSE":return 0.,int(observed[0])
    return None,exit_ms

def capture_case(db,r,op,all_reports,epoch,at):
    ticket=r["entry_deals"][0];symbol=r["symbol"];e=r["entry_time_ms"];end=r["exit_time_ms"]
    f,pred=json.loads(op["features"]),json.loads(op["prediction"])
    side=int(f["side"]);p=r["packet"];d=r["diagnostics"];net=d["realized_net"]
    spec=mt.symbol_info(symbol)
    if not spec or spec.currency_profit!="USD":raise ValueError("unverified USD contract")
    limit=min(at,e+185*M+M)
    b=bars(symbol,f["ms"],limit);btc=bars("BTCUSD",f["ms"],limit)
    @lru_cache(maxsize=256)
    def ctx(bar):return context(b,btc,bar,side)
    raw=mt.copy_ticks_range(symbol,dt(e-5000),dt(limit),mt.COPY_TICKS_ALL)
    if raw is None:raise ValueError("tick_history_unavailable")
    raw=raw[(raw["bid"]>0)&(raw["ask"]>=raw["bid"])]
    q=raw[(raw["time_msc"]>=e)&(raw["time_msc"]<=limit)]
    if not len(q) or int(q["time_msc"][0])-e>30000:raise ValueError("missing_entry_ticks")
    first=ctx(f["ms"])
    prior=[x for x in all_reports if x["signal"]!=r["signal"] and x["entry_time_ms"]<op["decision_ms"]
           and (not x["exit_time_ms"] or x["exit_time_ms"]>=e)]
    def pair_corr(sym,bar):
        ref=btc if sym=="BTCUSD" else bars(sym,bar,bar)
        return context(b,ref,bar,side)["btc_corr"]
    peers={x["symbol"]:pair_corr(x["symbol"],f["ms"]) for x in prior}
    competing=any(x["packet"]["side"]==p["side"] and x["packet"]["bar_close_ms"]==f["ms"]
                  and (peers[x["symbol"]] or 0)>=.6 for x in prior)
    receipts=[]
    for deal in r["entry_deals"]+r["exit_deals"]:
        h=mt.history_deals_get(ticket=deal)
        if not h or len(h)!=1:raise ValueError("missing_demo_deal")
        v=h[0];receipts.append(dict(ticket=v.ticket,ms=v.time_msc,price=v.price,volume=v.volume,
            commission=v.commission,fee=v.fee,swap=v.swap,profit=v.profit,reason=v.reason))
    terms=attribution(f,pred)
    direction=p["side"];scale=spec.trade_contract_size*r["volume"]
    slip=(d["executed_price"]-p["requested_price"])*side*scale
    order=mt.history_orders_get(ticket=mt.history_deals_get(ticket=ticket)[0].order)
    broker_protection=(dict(sl=order[0].sl,tp=order[0].tp,ticket=order[0].ticket) if order else None)
    details=dict(exit_policy=p.get("exit_policy","TIME60"),manual=bool(set(r["exit_reasons"]) & {0,1,2}),broker_protection=broker_protection,original=direction,entry_ms=e,end_ms=end,technical=f,prior_vote=pred,entry_context=first,
        model_terms_r=terms,concurrent_correlations=peers,receipts=receipts,stop=p["stop_loss"],target=p["take_profit"],
        risk=p["risk"],estimated_cost_reserve=p["cost_per_lot"]*r["volume"],entry_spread_est=d["spread_cost_usd"],
        entry_slip_usd=slip,exit_slip_vs_stop_usd=(p["stop_loss"]-r["exit_price"])*side*scale if end and 4 in r["exit_reasons"] else None,
        protection_basis="MT5 request and reconciled deals",quality="causal attribution unestablished",
        max_tick_gap_seconds=float(np.diff(q["time_msc"]).max()/1000) if len(q)>1 else None)
    times=q["time_msc"];marks=q["bid" if side==1 else "ask"]
    boundary=e//(5*M)*(5*M)+5*M
    # Include the horizon even if it falls between two M5 boundaries.
    checkpoints=set(range(boundary,min(limit,e+180*M)+1,5*M))
    checkpoints.update(e+t*M for t in (55,60,90,120,180) if e+t*M<=limit)
    if end:checkpoints={bar for bar in checkpoints if bar<=end}
    for bar in sorted(checkpoints):
        j=np.searchsorted(times,bar,side="right")
        if not j:continue
        try:c=dict(ctx(bar))
        except MissingClosedContext:
            details.setdefault("unavailable_m5_checkpoints",[]).append(bar)
            continue
        last=int(times[j-1]);mark=float(marks[j-1])
        path=(marks[:j]-d["executed_price"])*side*scale
        active=[v for v in all_reports if v["entry_time_ms"]<=bar and (not v["exit_time_ms"] or v["exit_time_ms"]>bar)]
        gap=(bar-last)/1000
        # Retaining an intraday USD CFD position across a financing cutoff has
        # unknown carry here. Before that cutoff the scenario assumes zero carry.
        remain_start=bar%86400000
        crosses_funding=remain_start<22*60*M<=remain_start+5*M or remain_start+5*M>=86400000
        c.update(mark=mark,quote_ms=last,age_s=gap,pnl_usd=float(path[-1]),mfe_usd=max(0.,float(path.max())),
            mae_usd=min(0.,float(path.min())),stop_distance=(mark-p["stop_loss"])*side,target_distance=(p["take_profit"]-mark)*side,
            open_risk_usd=sum(v["packet"]["risk"] for v in active),open_symbols=[v["symbol"] for v in active],
            additional_funding_usd=None if crosses_funding else 0., funding_basis="intraday scenario, rollover unpriced",hold_increment_expected_usd=None,
            expectation_status="awaiting compatible out-of-sample labels",
            advice="DATA_GAP" if gap>30 else "CLOSE" if not c["intact"] else "PROTECT" if path[-1]>.5*p["risk"] else "HOLD" if c["favorable"] else "REASSESS",
            version=VERSION,authority="consultative",code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        # Matched prior positions only. One nearest elapsed checkpoint per ticket.
        # Realized exits with an operational overrun have a different target.
        prior_gains=[]
        for payload,realized in db.execute("""select d.payload,k.actual from cases k join decisions d
            on k.ticket=d.ticket where k.arm=? and k.ticket!=? and k.state='CLOSED'
            and coalesce(json_extract(k.details,'$.exit_policy'),'TIME60')=? and coalesce(json_extract(k.details,'$.manual'),0)=0
            and json_extract(k.details,'$.end_ms')<? and (json_extract(k.details,'$.exit_policy')=? or json_extract(k.details,'$.end_ms')<=json_extract(k.details,'$.entry_ms')+3600000)
            and d.bar=(select max(y.bar) from decisions y where y.ticket=k.ticket
            and y.bar<=json_extract(k.details,'$.entry_ms')+?)""",(r["candidate"],ticket,p.get("exit_policy","TIME60"),bar,p.get("exit_policy") or POLICY,bar-e)):
            other=json.loads(payload)
            if other["favorable"]==c["favorable"] and other.get("risk_usd",0)>0:
                prior_gains.append((realized-other["pnl_usd"])/other["risk_usd"])
        c["risk_usd"]=p["risk"];c["comparable_positions"]=len(prior_gains)
        if len(prior_gains)>=60:
            c["hold_increment_expected_usd"]=float(np.mean(prior_gains)*p["risk"])
            c["expectation_status"]="prior matched demo outcomes; advisory estimate"
        sealed=now()
        origin="live_advisory" if (bar>=epoch and 0<=sealed-bar<90000 and (not end or end>sealed) and gap<=30) else "reconstruction"
        encoded=dump(c);digest=hashlib.sha256(f"{ticket}|{bar}|{origin}|{sealed}|{encoded}".encode()).hexdigest()
        if not db.execute("select 1 from decisions where ticket=? and bar=?",(ticket,bar)).fetchone():
            db.execute("insert into decisions values(?,?,?,?,?,?)",(ticket,bar,origin,sealed,encoded,digest))
    for rec in db.execute("""select bar,sealed,payload from decisions where ticket=? and origin='live_advisory'
            and not exists(select 1 from advice_checks a where a.ticket=decisions.ticket and a.bar=decisions.bar and a.assessment is not null)""",(ticket,)):
        bar,sealed,rec_payload=rec
        first_index=int(np.searchsorted(times,sealed,side="right"))
        until=min(sealed+5*M,end) if end else sealed+5*M
        if until<=sealed or until>at or first_index>=len(times) or int(times[first_index])>=until:continue
        last_index=int(np.searchsorted(times,until))
        if last_index>=len(times):continue
        ending=r["exit_price"] if end and until==end else float(marks[last_index])
        observed=times[first_index:last_index+1]
        if np.diff(np.r_[sealed,observed]).max()>60000:continue
        start_price=float(marks[first_index])
        delta=(ending-start_price)*side*scale
        advice=json.loads(rec_payload)["advice"]
        exit_ms=end if until==end else int(times[last_index])
        assessed,exit_ms=score_advice(advice,observed,marks[first_index:last_index+1],end,until,
                                     exit_ms,delta,side,scale,p["stop_loss"],d["executed_price"])
        score=dict(advice=advice,origin="hypothetical_post_seal",action_minus_close_usd=assessed,
                   action_minus_hold_usd=None if assessed is None else assessed-delta,exit_ms=exit_ms,
                   horizon_mark_ms=int(times[last_index]) if until!=end else end,
                   protection="entry_price_or_tighter_existing_stop" if advice=="PROTECT" else None)
        db.execute("""insert into advice_checks(ticket,bar,seal,mark_ms,score_ms,hold_minus_close_usd,assessment)
            values(?,?,?,?,?,?,?) on conflict(ticket,bar) do update set assessment=excluded.assessment
            where advice_checks.assessment is null""",(ticket,bar,sealed,int(times[first_index]),until,delta,dump(score)))
    # Continue the sealed actionable advice to its own protective or time exit.
    for rec in db.execute("""select bar,sealed,payload from decisions d where ticket=? and origin='live_advisory'
            and not exists(select 1 from advice_policy_close a where a.ticket=d.ticket and a.bar=d.bar)""",(ticket,)):
        bar,sealed,payload=rec
        action=json.loads(payload)["advice"]
        if action not in ("HOLD","PROTECT","CLOSE"):continue
        first=int(np.searchsorted(times,sealed,side="right"))
        if first>=len(times):continue
        original_stop=p["stop_loss"]
        protection=side*max(side*original_stop,side*d["executed_price"]) if action=="PROTECT" else original_stop
        future=marks[first:]
        hits=np.flatnonzero(((future-protection)*side<=0)|((future-p["take_profit"])*side>=0)|(times[first:]>=e+60*M))
        if action=="CLOSE":last=first
        elif len(hits):last=first+int(hits[0])
        else:continue
        t=int(times[last]);px=float(marks[last])
        if end and not r.get("protection",{}).get("changed") and sealed<end<=t and set(r["exit_reasons"]) & {4,5}:
            t=end;px=r["exit_price"]
        if int(times[first])>t or np.diff(np.r_[sealed,times[first:last+1]]).max()>60000:continue
        db.execute("insert or ignore into advice_policy_close values(?,?,?,?,?,?)",
            (ticket,bar,sealed,t,(px-float(marks[first]))*side*scale,
             dump(dict(origin="hypothetical_post_seal",recommendation=action,policy="original_horizon_and_bracket",stop=protection,
                       reference_ms=int(times[first]),exit_price=px))))
    results=simulate(q,r,f,ctx,spec,competing,limit)
    if p.get("exit_policy") in POLICIES:
        baseline=results.get("TIME60")
        if baseline:
            try:i,why=policy_exit("EXHAUSTION",q,e,d["executed_price"],side,p["stop_loss"],p["take_profit"],r["volume"],scale,ctx,limit)
            except MissingClosedContext as gap:
                results["EXHAUSTION"]=(gap.bar,None,dict(unpriced_reason=str(gap)))
                i=None
            if i is not None:
                gross=(float(marks[i])-d["executed_price"])*side*scale
                results["EXHAUSTION"]=(int(times[i]),round(gross,2),dict(reason=why,lot=r["volume"],net_with_fee_stress=round(gross-d["executed_price"]*scale*FEE_RATE,2)))
            first_exit,base,meta=baseline
            half=round(math.floor(r["volume"]*.5/spec.volume_step)*spec.volume_step,8)
            hit=np.flatnonzero((times<first_exit)&((marks-d["executed_price"])*side>=abs(d["executed_price"]-p["stop_loss"])))
            if half>=spec.volume_min and r["volume"]-half>=spec.volume_min and len(hit):
                partial_net=base+(float(marks[hit[0]])-meta["exit"])*side*half*spec.trade_contract_size
                results["PARTIAL_1R"]=(first_exit,round(partial_net,2),dict(reason="partial_1R_then_TIME60",lot=r["volume"],partial=half,net_with_fee_stress=round(partial_net-d["executed_price"]*scale*FEE_RATE,2)))
    # Matching exposures retain the original protective order. Prefer the
    # confirmed protective fill over a later trigger in archived quote data.
    if end and not r.get("protection",{}).get("changed") and set(r["exit_reasons"]) and set(r["exit_reasons"]) <= {4,5}:
        for name,(t,value,meta) in list(results.items()):
            if meta.get("entry_ms")!=e or meta.get("entry")!=d["executed_price"] or t<end:continue
            lot=meta["lot"]
            same_volume=math.isclose(lot,r["volume"])
            revised=net if same_volume else round(net*lot/r["volume"],2)
            results[name]=(end,revised,dict(meta,reason="original_MT5_protection",exit_ms=end,exit=r["exit_price"],
                replay_trigger_ms=t,replay_net=value,net_with_fee_stress=round(revised-meta["fee_stress_usd"],2),
                basis="observed original protective deal" if same_volume else "scaled original protective deal"))
    baseline=results.get("TIME60")
    for name,(t,value,meta) in results.items():
        j=int(np.searchsorted(times,t,side="right"))
        maxgap=float(np.diff(np.r_[e,times[:j]]).max()/1000) if j else 0.
        meta["max_gap_s"]=maxgap
        meta["code_sha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        if maxgap>60 and meta.get("lot",0)>0:
            meta["unpriced_reason"]="tick gap over 60 seconds before exit"
            value=None
        meta["delta_vs_time60"]=round(value-baseline[1],2) if baseline and value is not None and details["max_tick_gap_seconds"] is not None and details["max_tick_gap_seconds"]<=60 else None
        meta.update(origin="prospective_fixed_policy" if e>=epoch else "retrospective_counterfactual",
            original_ticket=ticket,delta_vs_demo=None if net is None or value is None else round(value-net,2),version=VERSION,
            execution_quality="indicative tick replay; no fill guarantee")
        if meta.get("unpriced_reason")=="missing_closed_context":
            meta.update(reason="unpriced",missing_context_ms=t)
            t=None
        db.execute("insert into alternatives values(?,?,?,?,?,?) on conflict(ticket,policy,version) do update set details=excluded.details, net=excluded.net, exit_ms=excluded.exit_ms",
                   (ticket,name,VERSION,t,value,dump(meta)))
    completed=end is not None and all(name in results for name in EXIT+ENTRY)
    db.execute("insert or replace into cases values(?,?,?,?,?,?,?)",
        (ticket,r["signal"],r["candidate"],r["state"],net,dump(details),int(completed)))

def extended_path(db,r,at):
    """Independent hypothetical until the original bracket; checkpoint across restarts."""
    db.execute("""create table if not exists bracket_paths(ticket integer primary key,cursor integer,
        last_tick integer,gap integer,state text,payload text)""")
    db.execute("""create table if not exists bracket_reviews(ticket integer,bar integer,seal integer,
        origin text,payload text,primary key(ticket,bar))""")
    e=r["entry_time_ms"];ticket=r["entry_deals"][0];p=r["packet"];s=r["symbol"]
    side=1 if p["side"]=="BUY" else -1
    previous=db.execute("select cursor,last_tick,gap,state,payload from bracket_paths where ticket=?",(ticket,)).fetchone()
    if r["state"]=="OPEN" and r["packet"].get("exit_policy") in POLICIES and at>=e+60*M:
        bar=at//(5*M)*(5*M)
        if not db.execute("select 1 from bracket_reviews where ticket=? and bar=?",(ticket,bar)).fetchone():
            try:c=context(bars(s,bar,bar),bars("BTCUSD",bar,bar),bar,side)
            except MissingClosedContext:
                c=dict(advice="DATA_GAP",reason="missing_closed_context")
            else:c.update(favorable_continuation=c["favorable"],advice="HOLD" if c["favorable"] else "REASSESS")
            c.update(policy=r["packet"]["exit_policy"],hour_due=e+60*M,minutes_elapsed=(at-e)/M,
                     expected_continuation_usd=None,authority="consultative")
            db.execute("insert into bracket_reviews values(?,?,?,?,?)",(ticket,bar,now(),"observed_while_open",dump(c)))
    if previous and previous[3]!="OPEN":
        payload=json.loads(previous[4])
        if payload.get("demo_net")!=r["diagnostics"]["realized_net"] or bool(set(r["exit_reasons"]) & {0,1,2})!=payload.get("manual"):
            payload.update(demo_net=r["diagnostics"]["realized_net"],manual=bool(set(r["exit_reasons"]) & {0,1,2}))
            if payload.get("modeled_net") is not None and payload["demo_net"] is not None:
                payload["delta_vs_demo"]=round(payload["modeled_net"]-payload["demo_net"],2)
            db.execute("update bracket_paths set payload=? where ticket=?",(dump(payload),ticket))
        return
    cursor,last,gap=(previous[:3] if previous else (e,e,0))
    to=min(at-2000,cursor+6*60*M)
    if to<=cursor:return
    q=mt.copy_ticks_range(s,dt(cursor-1000),dt(to+1000),mt.COPY_TICKS_ALL)
    if q is None:raise ValueError("bracket_tick_history_unavailable")
    q=q[(q["time_msc"]>cursor)&(q["time_msc"]<=to)&(q["bid"]>0)&(q["ask"]>=q["bid"])]
    q=q[np.argsort(q["time_msc"],kind="stable")]
    marks=q["bid" if side==1 else "ask"];hits=np.flatnonzero(((marks-p["stop_loss"])*side<=0)|((marks-p["take_profit"])*side>=0))
    h=int(hits[0]) if len(hits) else len(q)-1
    payload=dict(policy="original_SL_TP",origin="hypotetica",manual=bool(set(r["exit_reasons"]) & {0,1,2}),
                 demo_net=r["diagnostics"]["realized_net"],management=r["packet"].get("exit_policy","TIME60"))
    if len(q):
        gap=max(gap,int(np.diff(np.r_[last,q["time_msc"][:h+1]]).max()))
        last=int(q["time_msc"][h])
    state="OPEN"
    if len(hits):
        spec=mt.symbol_info(s)
        if spec is None or spec.currency_profit!="USD":raise ValueError("bracket_contract_unknown")
        gross=(float(marks[h])-r["diagnostics"]["executed_price"])*side*r["volume"]*spec.trade_contract_size
        # Across a possible rollover, an alternative financing charge is unobserved.
        carry_unknown=(last+2*3600000)//86400000!=(e+2*3600000)//86400000
        net=round(gross-r["diagnostics"]["executed_price"]*r["volume"]*spec.trade_contract_size*FEE_RATE,2) if gap<=60000 and not carry_unknown else None
        state=("SL" if (marks[h]-p["stop_loss"])*side<=0 else "TP") if gap<=60000 else "INDETERMINATE_GAP"
        payload.update(exit_ms=last,gross_usd=round(gross,2),modeled_net=net,carry_unknown=carry_unknown,
                       delta_vs_demo=round(net-payload["demo_net"],2) if net is not None and payload["demo_net"] is not None else None)
    gap=max(gap,(to-last) if not len(hits) else 0)
    db.execute("insert or replace into bracket_paths values(?,?,?,?,?,?)",(ticket,to,last,gap,state,dump(payload)))

def run():
    if not mt.initialize(timeout=5000):raise RuntimeError("MT5 unavailable for lifecycle")
    try:
        with closing(readonly(LIVE_DB)) as ledger,closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem,closing(sqlite3.connect(PATH,timeout=15)) as db:
            authority(ledger,mt,execution=False);setup(db)
            epoch=db.execute("select value from config where key='start'").fetchone()[0]
            reports=[json.loads(x[0]) for x in ledger.execute("select report from intents where signal like 'demo:crypto:%' and json_array_length(report,'$.entry_deals')>0")]
            errors=[]
            with closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as shadow,db:
                errors.extend(profit_cycle(db,ledger,shadow,mem))
                if shadow.execute("select 1 from sqlite_master where name='context_votes'").fetchone():
                    for r in reports:
                        op=mem.execute("select ticket,decision_ms from opportunities where id=?",(r["signal"],)).fetchone()
                        if not op:continue
                        source=json.loads(op["ticket"]).get("source_id")
                        v=shadow.execute("select seal,votes from context_votes where id=? and seal<=?",(source,op["decision_ms"])).fetchone()
                        if v and v[0]<r["entry_time_ms"]:
                            db.execute("insert or ignore into ticket_context values(?,?,?,?,?)",
                                       (r["entry_deals"][0],source,v[0],r["entry_time_ms"],v[1]))
            for r in reports:
                try:
                    with db:extended_path(db,r,now())
                except (ValueError,RuntimeError,sqlite3.Error) as exc:errors.append((r["signal"],str(exc)))
                if db.execute("select 1 from cases where ticket=? and complete=1",(r["entry_deals"][0],)).fetchone():continue
                op=mem.execute("select * from opportunities where id=?",(r["signal"],)).fetchone()
                try:
                    with db:capture_case(db,r,op,reports,epoch,now())
                except (ValueError,RuntimeError,sqlite3.Error) as exc:errors.append((r["signal"],str(exc)))
            with db:shared_review(db)
            if errors:raise ValueError(str(errors))
    finally:mt.shutdown()


def _shared_episodes(rows):
    """Closed intervals that touch or overlap share one chronological block."""
    blocks = []
    last_end = -1
    for row in sorted(rows, key=lambda x: (x["seal"], x["ticket"])):
        if row["seal"] > last_end:
            blocks.append([])
        blocks[-1].append(row)
        last_end = max(last_end, row["end"])
    return blocks


def _shared_fit(blocks, arm, level, scope):
    # Count an interval once in each estimate. Peers exclude the specialist.
    own, peers, differences = [], [], []
    for block in blocks:
        a = [r["r"] - r["forecast"] for r in block if r["arm"] == arm and r[level] == scope]
        b = [r["r"] - r["forecast"] for r in block if r["arm"] != arm and r[level] == scope]
        if a:
            own.append(np.mean(a))
        if b:
            peers.append(np.mean(b))
        differences.append((np.mean(a) if a else None, np.mean(b) if b else None))
    if len(own) < 8 or len(peers) < 25:
        return None
    local, external = float(np.mean(own)), float(np.mean(peers))
    # Influence of each independent time block on the between-group difference.
    influence = [(0 if a is None else (a-local)/len(own)) -
                 (0 if b is None else (b-external)/len(peers)) for a,b in differences]
    se = math.sqrt(sum(x*x for x in influence)*len(blocks)/(len(blocks)-1))
    if abs(local-external) + 2.4*se > .25:
        return None
    # Fixed prior strength of eight comparable episodes, capped by peer support.
    return local, (len(own)*local + 8*external)/(len(own)+8)


def _shared_score(blocks, arm, level, scope, offsets):
    errors, gains, path = [], [], []
    net_usd=0.
    avoided = sacrificed = additional = 0.
    for block in blocks:
        sample = [r for r in block if r["arm"] == arm and r[level] == scope]
        if not sample:
            continue
        local, pooled = offsets
        error, delta = [], []
        for row in sample:
            y, p = row["r"], row["forecast"]
            base, candidate = int(p+local > 0), int(p+pooled > 0)
            net_usd+=candidate*row["net_usd"]
            error.append(abs(y-p-local)-abs(y-p-pooled))
            delta.append((candidate-base)*y)
            avoided += max(-y,0)*(base > candidate)
            sacrificed += max(y,0)*(base > candidate)
            additional += max(y,0)*(candidate > base)
        # Equal weighting of correlated episodes for statistical comparisons.
        errors.append(np.mean(error))
        gains.append(np.mean(delta))
        path.extend((r["end"],r["ticket"],r["r"]) for r in sample if r["forecast"]+pooled > 0)
    def lower(values):
        return float(np.mean(values)-2.1*np.std(values,ddof=1)/math.sqrt(len(values))) if len(values)>=10 else None
    ordered=[y for _,_,y in sorted(path)]
    wins=sum(max(0,y) for y in ordered)
    loss=sum(max(0,-y) for y in ordered)
    equity=peak=drawdown=0.
    for y in ordered:
        equity+=y
        peak=max(peak,equity)
        drawdown=max(drawdown,peak-equity)
    return dict(blocks=len(gains),lower_mae_improvement_r=lower(errors),
                lower_increment_r=lower(gains),additional_gain_r=additional,
                avoided_loss_r=avoided,forgone_gain_r=sacrificed,entries=len(path),
                net_usd=net_usd,net_r=sum(ordered),expectancy_r=sum(ordered)/len(ordered) if ordered else None,
                profit_factor=wins/loss if loss else None,realized_drawdown_r=drawdown,
                benchmark="specialist_offset_positive_expectancy")


def _economic_labels(db,broker,net,risk):
    ticket=min(broker["entry_deals"])
    labels={"expectancy_net_r":net/risk}
    reasons=set(broker.get("exit_reasons",[]))
    if reasons:
        labels["target_hit"]=float(reasons=={5})
    for name,field in (("sampled_mfe_r","sampled_mfe_usd"),("sampled_mae_r","sampled_mae_usd")):
        if broker.get(field) is not None:
            labels[name]=broker[field]/risk
    packet=broker.get("packet",{})
    slip=broker.get("diagnostics",{}).get("adverse_slippage_price")
    if slip is not None and packet.get("capital_scale") and broker.get("volume"):
        labels["entry_adverse_slippage_r"]=slip*packet["capital_scale"]*broker["volume"]/risk
    virtual={}
    end=broker.get("exit_time_ms") or 0
    if db.execute("select 1 from sqlite_master where name='profit_tracks'").fetchone():
        track=db.execute("select body from profit_tracks where ticket=? and state='MATURE'",(ticket,)).fetchone()
        if track:
            tr=json.loads(track[0])
            if tr.get("eligible") and not tr.get("awaiting_broker") and tr.get("actual_end"):
                end=max(end,tr.get("mature") or 0,tr["actual_end"])
                for key,leg in tr["policies"].items():
                    if key=="A" or leg.get("increment") is None:continue
                    virtual[key+"/increment_r"]=leg["increment"]/risk
                    early=min(leg.get("partial_ms") or leg["end"],leg["end"])<tr["policies"]["A"]["end"]
                    virtual[key+"/premature_loss"]=float(early and leg["increment"]<0)
                    if key=="thesis_exit":
                        virtual["thesis_exit_before_bracket"]=float(leg["end"]<tr["policies"]["A"]["end"])
    return labels,virtual,end


def economic_objectives(blocks):
    """Episode-weighted labels. Validate shrinkage per target against the local estimate."""
    names=sorted({key for block in blocks for r in block for key in r["labels"]})
    result={}
    for name in names:
        episodes=[[dict(r,r=r["labels"][name],forecast=0.) for r in block if name in r["labels"]] for block in blocks]
        means=[float(np.mean([r["r"] for r in block])) for block in episodes if block]
        result[name]=dict(blocks=len(means),tickets=sum(map(len,episodes)),descriptive_mean=float(np.mean(means)))
    return result


def validate_objectives(train,select,test):
    """Each estimate uses only eligible labels known by its chronological boundary."""
    validated=[]
    for name in economic_objectives(train):
        def samples(blocks):
            return [[dict(r,r=r["labels"][name],forecast=0.) for r in block if name in r["labels"]] for block in blocks]
        a,b,c=map(samples,(train,select,test))
        for arm in sorted({r["arm"] for block in a for r in block}):
            best=None
            for level in ("global_scope","market","family","symbol","tf","regime"):
                for scope in {r[level] for block in a for r in block if r["arm"]==arm}:
                    offsets=_shared_fit(a,arm,level,scope)
                    if not offsets:continue
                    def improvement(blocks):
                        values=[]
                        for block in blocks:
                            y=[r["r"] for r in block if r["arm"]==arm and r[level]==scope]
                            if y:values.append(np.mean([(x-offsets[0])**2-(x-offsets[1])**2 for x in y]))
                        if len(values)<10:return None
                        return float(np.mean(values)-2.4*np.std(values,ddof=1)/math.sqrt(len(values)))
                    score=improvement(b)
                    if score is not None and score>0 and (best is None or score>best[0]):
                        best=(score,level,scope,offsets)
            if best:
                _,level,scope,offsets=best
                final=improvement(c)
                validated.append(dict(target=name,arm=arm,level=level,scope=scope,
                    candidate_mean=offsets[1],test_lower_mse_gain=final,
                    supported=final is not None and final>0,authority="consultative"))
    return validated


def shared_review(db):
    """Economic targets and frozen forecast versions form separate advisory cohorts."""
    from collections import Counter, defaultdict
    with closing(readonly(DB)) as memory:
        rows = list(memory.execute("""select strategy,symbol,sealed_ms,end_ms,features,prediction,outcome
            from experiences where source='evolution' and origin='mt5_demo_fill' and state='CLOSED'
            and eligible=1 and reason in ('eligible_crypto_demo_calibration','eligible_crypto_bracket_calibration')
            order by sealed_ms,id"""))
        rejected=list(memory.execute("""select id,strategy,symbol,sealed_ms,end_ms,features,prediction,outcome
            from experiences where source='rejection_reference' and origin='prospective_hypothetical'
            and eligible=1 and state='MATURE' order by sealed_ms,id"""))
    db.execute("create table if not exists shared_reviews(arm text,n integer,payload text,primary key(arm,n))")
    groups, seen = defaultdict(list), set()
    for raw in rows:
        f,p,out = (json.loads(raw[k]) for k in ("features","prediction","outcome"))
        broker = out["broker_report"]
        deals = set(broker["entry_deals"])
        if not deals or seen.intersection(deals):
            continue
        seen.update(deals)
        policy = out["crypto_calibration"]["policy"]
        labels,virtual,label_end=_economic_labels(db,broker,out["net"],out["risk"])
        labels.update({"virtual/"+k:v for k,v in virtual.items()})
        row = dict(ticket=min(deals),seal=raw["sealed_ms"],end=raw["end_ms"],arm=raw["strategy"],
                   symbol=raw["symbol"],market=f["market"],family=f["strategy"],tf=f["minutes"],
                   regime="trend" if f["eff"]>.42 else "range",global_scope="demo",
                   r=out["net"]/out["risk"],net_usd=out["net"],forecast=p["expected_r"])
        row.update(labels=labels,end=max(label_end,raw["end_ms"]))
        groups["demo",policy,p["version"]].append(row)
    for raw in rejected:
        f,p,out=(json.loads(raw[k]) for k in ("features","prediction","outcome"))
        r=out["net"]/out["risk"]
        labels=dict(expectancy_net_r=r,target_hit=float(out["exit_reason"]=="TP"))
        for k in ("mfe","mae"):
            if out[k] is not None:labels[k+"_r"]=out[k]/out["risk"]
        origin="virtual_rejection_per_lot"
        groups[origin,out["target"],p["version"]].append(dict(ticket=raw["id"],seal=raw["sealed_ms"],
            end=raw["end_ms"],arm=raw["strategy"],symbol=raw["symbol"],market=f["market"],
            family=f["strategy"],tf=f["minutes"],global_scope=origin,regime="trend" if f["eff"]>.42 else "range",
            labels=labels,r=r,net_usd=out["net"],forecast=p["expected_r"]))
    for (origin,policy,version),sample in groups.items():
        levels = ("global_scope","market","family","symbol","tf","regime","arm")
        blocks = _shared_episodes(sample)
        coverage = {key:dict(Counter(str(r[key]) for r in sample)) for key in levels}
        name = origin+"/"+policy+"/"+version
        # Legacy reviews could be written with an empty selection set. Preserve their
        # audit trail without advancing the 30-new-experiences gate.
        last = db.execute("""select max(n) from shared_reviews where arm=?
            and json_extract(payload,'$.train_blocks')>=25 and json_extract(payload,'$.selection_blocks')>=10
            and json_extract(payload,'$.test_blocks')>=10""",(name,)).fetchone()[0]
        cut, boundary = len(blocks)*3//5, len(blocks)*4//5
        feasible=cut>=25 and boundary-cut>=10 and len(blocks)-boundary>=10
        snapshot = dict(unique_trades=len(sample),non_overlapping_intervals=len(blocks),coverage=coverage,
                        origin=origin,target=policy,forecast_version=version,authority="advisory_only",
                        measured_objectives=economic_objectives(blocks),
                        next_review=last+30 if last else 60,train_blocks=cut,selection_blocks=boundary-cut,
                        test_blocks=len(blocks)-boundary,independent_split_feasible=feasible)
        db.execute("delete from shared_reviews where arm=? and n<>?",(name+"/coverage",len(sample)))
        db.execute("insert or replace into shared_reviews values(?,?,?)",(name+"/coverage",len(sample),dump(snapshot)))
        if not feasible or len(sample)<60 or last is not None and len(sample)-last<30:
            continue
        train, select, holdout = blocks[:cut],blocks[cut:boundary],blocks[boundary:]
        comparisons = []
        for arm in sorted(coverage["arm"]):
            candidates = []
            for level in levels[:-1]:
                scopes = {r[level] for b in train for r in b if r["arm"]==arm}
                for scope in sorted(scopes):
                    offsets = _shared_fit(train,arm,level,scope)
                    if offsets is None:
                        continue
                    metrics = _shared_score(select,arm,level,scope,offsets)
                    if (metrics["lower_mae_improvement_r"] or 0)>0 and (metrics["lower_increment_r"] or 0)>0:
                        candidates.append((metrics["lower_increment_r"],level,scope,offsets))
            if candidates:
                _,level,scope,offsets = max(candidates,key=lambda c:c[0])
                final = _shared_score(holdout,arm,level,scope,offsets)
                supported = (final["lower_mae_improvement_r"] or 0)>0 and (final["lower_increment_r"] or 0)>0
                comparisons.append(dict(arm=arm,level=level,scope=scope,offsets=offsets,holdout=final,
                                        status="consultative_evidence" if supported else "insufficient_evidence"))
        snapshot.update(reviewed_ms=now(),objective_comparisons=validate_objectives(train,select,holdout),
                        comparisons=comparisons,train_blocks=cut,selection_blocks=boundary-cut,
                        test_blocks=len(holdout),first_test_ms=holdout[0][0]["seal"])
        db.execute("""insert into shared_reviews values(?,?,?) on conflict(arm,n) do update set payload=excluded.payload
            where coalesce(json_extract(shared_reviews.payload,'$.train_blocks'),0)<25
               or coalesce(json_extract(shared_reviews.payload,'$.selection_blocks'),0)<10
               or coalesce(json_extract(shared_reviews.payload,'$.test_blocks'),0)<10""",(name,len(sample),dump(snapshot)))


# Prospective profit management. No order transport.
def profit_setup(db):
    db.executescript("""
    create table if not exists config(key text primary key,value integer);
    create table if not exists profit_votes(ticket integer, seal integer, bar integer, body text, digest text, primary key(ticket,seal));
    create table if not exists profit_tracks(ticket integer primary key, start integer, cursor integer, state text, body text);
    create table if not exists profit_reviews(scope text,n integer,seal integer,fit text,primary key(scope,n));
    create table if not exists profit_feed(symbol text primary key,at integer,body text);
    """)
    db.execute("insert or ignore into config values('profit_epoch',?)",(now(),))
    db.execute("insert or ignore into config values('thesis_epoch',?)",(now(),))
    db.execute("insert or ignore into config values('speed_epoch',?)",(now(),))
    db.commit()

def quote_evidence(symbol,at):
    q=mt.copy_ticks_range(symbol,dt(at-60000),dt(at),mt.COPY_TICKS_ALL)
    if q is None or not len(q):
        last=mt.symbol_info_tick(symbol);spec=mt.symbol_info(symbol)
        return dict(status="no_ticks_in_window",last_ms=last.time_msc if last else None,
                    contract_depth=spec.ticks_bookdepth if spec else None,observed_at=at)
    q=q[(q["time_msc"]<=at)&(q["ask"]>=q["bid"])&(q["bid"]>0)]
    if not len(q):return dict(status="no_valid_ticks")
    delta=np.diff((q["bid"]+q["ask"])/2)
    active=delta[delta!=0]
    real=q["volume_real"];flags=q["flags"]
    buy=(flags&mt.TICK_FLAG_BUY)!=0;sell=(flags&mt.TICK_FLAG_SELL)!=0
    signed=bool(np.any(real>0) and np.all((buy^sell)[real>0]))
    depth=None
    if mt.symbol_info(symbol).ticks_bookdepth and mt.market_book_add(symbol):
        try:
            book=mt.market_book_get(symbol)
            if book:
                bid=sum(x.volume_dbl for x in book if x.type==mt.BOOK_TYPE_BUY)
                ask=sum(x.volume_dbl for x in book if x.type==mt.BOOK_TYPE_SELL)
                if min(bid,ask)>0:depth=dict(levels=len(book),imbalance=(bid-ask)/(bid+ask))
        finally:mt.market_book_release(symbol)
    return dict(status="observed",window_s=60,ticks=len(q),age_ms=at-int(q[-1]["time_msc"]),
        spread=float(q[-1]["ask"]-q[-1]["bid"]),real_volume=float(real.sum()) if real.sum()>0 else None,
        signed_volume_delta=float(real[buy].sum()-real[sell].sum()) if signed else None,
        depth_snapshot=depth,absorption=None,CVD=float(real[buy].sum()-real[sell].sum()) if signed else None,
        cvd_basis="60s signed reported volume, reset at window start" if signed else None,
        pressure_basis="sign of changes in quote midpoint",spread_source="archived tick",
        pressure_proxy=float(np.sign(active).mean()) if len(active) else None,
        tick_rate_change_hz=float((2*np.count_nonzero(q["time_msc"]>at-30000)-len(q))/30))

def profit_structure(b,side,level,family):
    c=b.close;hi=b.high;lo=b.low
    tr=pd.concat([hi-lo,(hi-c.shift()).abs(),(lo-c.shift()).abs()],axis=1).max(axis=1)
    a=float(tr.tail(16).mean())
    if not a>0:raise ValueError("invalid native ATR")
    edge=lo if side==1 else hi
    pivot=edge[edge==(edge.rolling(5,center=True).min() if side==1 else edge.rolling(5,center=True).max())]
    pivot=float(pivot.iloc[-1]) if len(pivot) else None
    old=edge.iloc[-10:-2]
    ref=float(old.min() if side==1 else old.max())
    invalid=bool(((c.tail(2)-level)*side<0).all())
    broken=bool(((c.tail(2)-ref)*side<0).all())
    failed=bool((edge.iloc[-1]-ref)*side<0 and (c.iloc[-1]-ref)*side>0)
    mom=float(side*(c.iloc[-1]-c.iloc[-4])/a);prev=float(side*(c.iloc[-4]-c.iloc[-7])/a)
    down=bool((side*c.diff().tail(2)<0).all())
    expanding=bool(tr.iloc[-1]>1.35*a and mom<0)
    ceiling=float(hi.iloc[-14:-4].max() if side==1 else lo.iloc[-14:-4].min())
    retest=bool(((c.iloc[-4:-1]-ceiling)*side>0).any() and (edge.iloc[-1]-ceiling)*side<=0 and (c.iloc[-1]-ceiling)*side>0)
    intact=not (broken or invalid)
    reversal=broken and mom<0 and down and not failed
    exhaustion=bool(prev>1 and mom<prev and tr.iloc[-1]>a and side*(c.iloc[-1]-b.open.iloc[-1])<0)
    flags=dict(A=mom>0 and intact,B=mom<0 and intact and not down,C=retest,D=abs(mom)<.5,
        E=failed,F=abs(c.iloc[-1]-c.iloc[-13])>3*a,G=exhaustion,H=down and intact,
        I=reversal,J=invalid and mom<0 and not failed)
    flags["K"]=not any(flags.values())
    return dict(flags=[k for k,v in flags.items() if v],atr=a,local_support=float(lo.iloc[-10:-2].min()),
        local_resistance=float(hi.iloc[-10:-2].max()),level=level,pivot=pivot,retest=ceiling if retest else None,
        momentum=mom,acceleration=mom-prev,adverse_expansion=expanding,failed_recovery=broken and not failed,
        reversal=reversal,invalid=flags["J"],intact=intact,exhaustion=exhaustion,family=family,
        tick_volume=int(b.tick_volume.iloc[-1]),real_volume=float(b.real_volume.iloc[-1]) or None)

def profit_actions(st,terms,mark,sl,profit,volume,model):
    side=terms["side"];unit=terms["size"];tick=terms["tick"]
    cushion=max(terms["spread"],st["atr"]*terms["vol_ratio"]**.5)
    be=terms["entry"]+side*(terms["fee"]/unit+2*terms["point"])
    candidates={}
    for name,x in (("pivot",st["pivot"]),("retest",st["retest"]),("swing",st["local_support"] if side==1 else st["local_resistance"])):
        if x is None:continue
        px=(math.floor if side==1 else math.ceil)((x-side*cushion)/tick)*tick
        if (px-sl)*side>0 and (mark-px)*side>terms["guard"] and (px-be)*side>0:candidates[name]=px
    stop=max(candidates.values(),key=lambda x:side*x,default=None)
    partial=math.floor(volume/(2*terms["step"])+1e-9)*terms["step"]
    if min(partial,volume-partial)+1e-10<terms["minimum"]:partial=0.
    confirmed=st["reversal"] and st["invalid"]
    alert=bool(set(st["flags"])&set("EFGHIJK"))
    monitor="MONITOR" if alert else "HOLD"
    actions=dict(A="HOLD",B="PROTECT" if stop else monitor,C="EXIT" if confirmed else monitor,D=monitor,E=monitor)
    if model and model["validated"]:
        valid=["HOLD"]
        if stop:valid.append("PROTECT")
        if confirmed:valid.append("EXIT")
        actions["D"]=max(valid,key=lambda k:model["ev"][k] if model["ev"].get(k) is not None else -math.inf)
    if confirmed:actions["E"]="EXIT"
    elif partial and profit>0 and st["exhaustion"] and st["acceleration"]<0 and "H" in st["flags"]:actions["E"]="PARTIAL"
    elif stop:actions["E"]="PROTECT"
    return dict(actions=actions,structural_stops=candidates,stop=stop,break_even=be,partial=partial,
        cushion=cushion,reason=st["flags"],uncertainty="holdout_estimate" if model and model["validated"] else "insufficient_evidence")

def profit_step(track,t,mark,decision=None,safety=False):
    u=track["terms"];side=u["side"]
    def realize(p,qty,reason):
        slip=u["point"]*(2 if reason=="SL" else 0 if reason=="TP" else 1)
        p["cash"]+=qty*((side*(mark-u["entry"])-slip)*u["size"]-u["fee"])
        p["cost"]+=qty*(slip*u["size"]+u["fee"]+0.5*u["spread"]*u["size"])
        if track.get("thesis"):
            p.setdefault("first_reduction_mark",mark)
            p.setdefault("first_reduction_ms",t)
        p["qty"]=max(0.,p["qty"]-qty)
        if p["qty"]<1e-8:p.update(end=t,reason=reason,net=p["cash"],qty=0.)
        else:p.update(partial_ms=t)
    for k,p in track["policies"].items():
        if not p["qty"]:continue
        if (mark-p["sl"])*side<=0:realize(p,p["qty"],"SL")
        elif (mark-u["tp"])*side>=0:realize(p,p["qty"],"TP")
        elif safety and not track.get("thesis"):realize(p,p["qty"],"safety")
        elif k.startswith("speed_"):
            if p.get("exit_seal") and t>p["exit_seal"]:
                p["first_post_seal_tick"]=t
                realize(p,p["qty"],"EXIT")
        elif decision and t>decision["seal"]:
            act=decision["actions"][k]
            if act=="EXIT":realize(p,p["qty"],act)
            elif act=="PARTIAL" and not p.get("partial_ms") and decision["partial"] and p["qty"]-decision["partial"]>=u["minimum"]-1e-9:
                realize(p,decision["partial"],act)
            elif act=="PROTECT" and decision["stop"] is not None:
                px=decision["stop"]
                if side*(px-p["sl"])>0 and side*(mark-px)>u["guard"]:p["sl"]=px
        value=p["cash"]+p["qty"]*((side*(mark-u["entry"])-u["point"])*u["size"]-u["fee"])
        p["mfe"]=max(p["mfe"],value);p["mae"]=min(p["mae"],value)
        p["dd"]=max(p["dd"],p["mfe"]-value)
        p["giveback"]=p["mfe"]-value
    a=track["policies"]["A"]
    for k,p in track["policies"].items():
        reduced=p.get("partial_ms") or p.get("end")
        if track.get("thesis") and reduced and reduced<t:
            if (mark-p.get("first_reduction_mark",mark))*side>0:p["direction_recovered"]=True
            if (mark-u["entry"])*side>0:p["regained_entry_after_reduction"]=True
        if "end" in p and p["end"]<t:
            if track.get("thesis") and (mark-u["entry"])*side>0:p["regained_entry_after_exit"]=True
            p["recovery"]=max(p.get("recovery",0.),a["mfe"]-a["giveback"]-p["net"])
    if "end" in a:
        for p in track["policies"].values():
            if "end" not in p:continue
            delta=p["net"]-a["net"]
            if track.get("thesis"):
                early=p["end"]<a["end"] or p.get("partial_ms",t)<a["end"]
                p.update(original_exit=a["reason"],later_tp=bool(early and a["reason"]=="TP"),
                    loss_reduced=bool(early and a["net"]<0 and delta>0),
                    gain_sacrificed=bool(early and a["net"]>0 and delta<0),
                    loss_saved_usd=max(0.,min(max(0.,-a["net"]),delta)),
                    gain_forgone_usd=max(0.,min(max(0.,a["net"]),-delta)))
            p.update(increment=delta,protected=max(0,delta),sacrificed=max(0,-delta),
                capture=p["net"]/p["mfe"] if p["mfe"]>0 else None,extra_cost=p["cost"]-a["cost"],
                premature=max(0,-delta) if p["end"]<a["end"] else None,
                late=max(0,delta) if p["end"]<a["end"] else None)
        return True
    return False

def profit_groups(u):
    return ["shared",u["symbol"],u["family"],"M"+str(u["tf"]),"regime/"+u["regime"],"phase/"+u["phase"]]

def profit_review(db,at):
    groups={}
    for start,body in db.execute("select start,body from profit_tracks where state='MATURE' order by start"):
        tr=json.loads(body);u=tr["terms"];p=tr["policies"]
        if not tr.get("eligible") or tr.get("awaiting_broker") or tr["mature"]>=at:continue
        scopes=profit_groups(u)
        if tr.get("thesis") and all(k in p for k in THESIS_LEGS.values()):
            scopes.append("thesis/"+u["arm"])
        for scope in scopes:
            opened=u.get("entry_ms",start) if scope.startswith("thesis/") else start
            groups.setdefault(scope,[]).append((opened,tr["mature"],{k:v["net"]/u["risk"] for k,v in p.items()},
                p["A"]["reason"]=="TP",tr["first_exit"]/u["risk"],tr.get("recovered"),tr.get("alarm"),tr.get("next_evaluation")/u["risk"] if tr.get("next_evaluation") is not None else None,
                p.get("thesis_exit",{}).get("regained_entry_after_exit",False) if p.get("thesis_exit",{}).get("reason")=="EXIT" else None))
    for scope,rows in groups.items():
        n=len(rows);old=db.execute("select max(n) from profit_reviews where scope=?",(scope,)).fetchone()[0]
        if n<60 or old and n-old<30:continue
        rows.sort(key=lambda row:row[0])
        cut=rows[3*n//4][0];train=[x for x in rows if x[1]<cut];test=[x for x in rows if x[0]>=cut]
        if len(train)<25 or len(test)<10:continue
        # Equal weight per overlapping market episode.
        def episodes(batch):
            end=-1;out=[]
            for row in batch:
                if row[0]>end:out.append([])
                out[-1].append(row);end=max(end,row[1])
            return out
        blocks=episodes(train);future=episodes(test)
        if len(blocks)<10 or len(future)<3:continue
        def mean(fn):return float(np.mean([np.mean([fn(r) for r in block]) for block in blocks]))
        if scope.startswith("thesis/"):
            # Select a whole path on training episodes; assess its paired net R only on later episodes.
            scores={k:mean(lambda r:r[2][THESIS_LEGS[k]]) for k in "ABCDE"}
            choice=max(scores,key=scores.get)
            deltas=[float(np.mean([row[2][THESIS_LEGS[choice]]-row[2]["A"] for row in block])) for block in future]
            def recovery_rates(batch):
                return [float(np.mean([x[8] for x in block if x[8] is not None]))
                        for block in batch if any(x[8] is not None for x in block)]
            train_rec=recovery_rates(blocks);test_rec=recovery_rates(future)
            prob=float(np.mean(train_rec)) if len(train_rec)>=25 and len(test_rec)>=10 else None
            # Absolute calibration and counts are reported even if the probability is withheld.
            error=abs(float(np.mean(test_rec))-prob) if prob is not None else None
            fit=dict(n=n,scope=scope,choice=choice,training_net_R=scores,cut=cut,holdout=len(future),
                incremental_R=float(np.mean(deltas)),validated=bool(np.mean(deltas)>0 and np.median(deltas)>0),
                recovery_training_blocks=len(train_rec),recovery_holdout_blocks=len(test_rec),
                recovery_calibration_error=error,recovery_probability=prob if error is not None and error<=.10 else None,
                recovery_event="regained entry after specific exit before bracket ended",authority="consultative")
            db.execute("insert or ignore into profit_reviews values(?,?,?,?)",(scope,n,at,dump(fit)))
            continue
        ev={a:mean(lambda r:r[2][k]) for a,k in zip(["HOLD","PROTECT","CONTEXT","DYNAMIC","PARTIAL"],"ABCDE")}
        ev["EXIT"]=mean(lambda r:r[4])
        next_values=[r[7] for r in train if r[7] is not None]
        ev["NEXT"]=float(np.mean(next_values)) if len(next_values)>=25 else None
        chosen=max(("HOLD","PROTECT","EXIT"),key=ev.get)
        delta=[float(np.mean([(r[4] if chosen=="EXIT" else r[2]["B" if chosen=="PROTECT" else "A"])-r[2]["A"] for r in block])) for block in future]
        alarms=[r[6] for r in test if r[6] and "false_vs_hold" in r[6]]
        false_alarms=sum(r["false_vs_hold"] for r in alarms)
        equity=np.cumsum([0.]+delta)
        dd=float(max(np.maximum.accumulate(equity)-equity))
        tp=mean(lambda r:r[3]);rec=[r[5] for r in train if r[5] is not None]
        fit=dict(ev=ev,scope=scope,n=n,cut=cut,episodes=len(blocks),holdout=len(future),
            probability_tp=tp,probability_sl=1-tp,recovery=float(np.mean(rec)) if len(rec)>=25 else None,
            brier=float(np.mean([(tp-r[3])**2 for r in test])),quantiles_R=np.quantile([r[2]["A"] for r in train],[.1,.5,.9]).tolist(),
            alarm_count=len(alarms),false_alarms=false_alarms,incremental_drawdown_R=dd,
            promotion_stage="eligible_for_human_review" if len(alarms)>=10 and false_alarms<len(alarms)/2 and min(delta)>0 else "collect",
            incremental_R=float(np.mean(delta)),validated=bool(np.mean(delta)>0 and np.median(delta)>0),
            authority="consultative",promotion="explicit_approval_required")
        db.execute("insert or ignore into profit_reviews values(?,?,?,?)",(scope,n,at,dump(fit)))

# These keys coexist with the earlier management experiment in the same ledger.
THESIS_LEGS={"A":"A","B":"B","C":"thesis_exit","D":"confirmed_exit","E":"scale_out","F":"economic"}

def sealed_thesis(mem,r,epoch,attempt):
    """Read the opportunity that was committed before transport. Never backfill old trades."""
    e=r["entry_time_ms"];p=r["packet"]
    if not mem or attempt is None or p["bar_close_ms"]<epoch:return None
    op=mem.execute("select decision_ms,features,prediction,version,symbol from opportunities where id=? and origin='demo'",(r["signal"],)).fetchone()
    if not op:return None
    seal,features,pred,version,symbol=op
    if not p["bar_close_ms"]<=seal<=attempt or not seal<e or symbol!=r["symbol"] or version!=r["candidate"]:return None
    f=json.loads(features);prediction=json.loads(pred or "{}")
    th=prediction.get("entry_thesis")
    if version=="evolution-b1-ne-v1":
        # The H1 crossover strategy seals its launch close and direction in the original memory.
        m3=f.get("momentum_3_closed_bars");m12=f.get("momentum_12_closed_bars")
        price=f.get("close");side=f.get("side")
        mom=acc=None
        if price and side and m3 is not None and m3>-1:
            prior=price/(1+m3)
            mom=side*(price-prior)
            if m12 is not None and m12>-1:acc=mom-side*(prior-price/(1+m12))/3
        th=dict(version="entry-thesis-v1",arm=version,family="momentum",side=f.get("side"),
            bar=f.get("time"),level=f.get("close"),anchor="H1 crossover launch close",
            reason="EMA12/36 cross, slow slope, efficiency and H4 direction aligned",
            continuation="sustain directional drift from crossover close",phase=f.get("regime"),
            momentum_price=mom,acceleration_price=acc,acceleration_basis="3h vs preceding 9h per 3h")
    if not th or th.get("version")!="entry-thesis-v1" or th.get("bar")!=p["bar_close_ms"]:return None
    if th.get("side")!=(1 if p["side"]=="BUY" else -1) or not th.get("level"):return None
    return dict(th,opportunity=r["signal"],specialist=version,decision_seal=seal,attempt=attempt,
        original_sl=p["stop_loss"],original_tp=p["take_profit"],expected_usd=p.get("expected_net"),
        authority="consultative")

def thesis_decision(th,b,st,market,feed,terms,mark,bar,offset,base,fit):
    side=terms["side"];level=th["level"];s=th["family"]
    # Native OHLC is bid. Express the trigger in the same executable basis as the original SL.
    mapped=None if offset is None else level+offset+(terms["spread"] if side<0 else 0.)
    ahead=mapped is not None and (mapped-th["original_sl"])*side>terms["point"]
    anchor=th.get("anchor")
    # The preceding close is the origin of the resumption, sealed with the
    # original swing. Only use it when losing the swing cannot precede the SL.
    fallback=th.get("resumption_origin")
    if not ahead and mapped is not None and s=="pullback" and fallback is not None and terms.get("entry") is not None:
        candidate=fallback+mapped-level
        if (candidate-th["original_sl"])*side>terms["point"] and (terms["entry"]-candidate)*side>terms["point"]:
            level,mapped,ahead,anchor=fallback,candidate,True,"resumption_origin"
    general=st.get("level")
    general_px=general+mapped-level if general is not None and mapped is not None else None
    general_feasible=None if general_px is None else (general_px-th["original_sl"])*side>terms["point"]
    gap=(float(b.close.iloc[-1])-level)*side
    prior=(float(b.close.iloc[-2])-level)*side
    after=bar>terms["entry_ms"]
    twice=prior<0 and bar-terms["tf"]*M>terms["entry_ms"]
    mom=st["momentum"];acc=st["acceleration"];adverse=mom<0 and acc<0
    rel=(market.get("relative_btc") or {}).get("15")
    breadth=market.get("breadth");pressure=(feed or {}).get("pressure_proxy")
    weak=rel is not None and side*rel<0
    peers=breadth is not None and side*breadth<0
    press=pressure is not None and side*pressure<0
    lower_close=side*(b.close.iloc[-1]-b.close.iloc[-2])<0
    persistent=bool((side*b.close.diff().tail(2)<0).all())
    dynamic={
        "expansion":adverse and lower_close,
        "breakout":adverse and (twice or st["failed_recovery"]),
        "pullback":adverse and persistent,
        "momentum":mom<0 and persistent and (acc<0 or twice),
        "weekend_momentum":mom<0 and persistent and (peers or twice),
        "relative_strength":market.get("relative_native_12") is not None and side*market["relative_native_12"]<0
            and mom<0 and (persistent or twice),
        "mean_reversion":adverse and (persistent or st["adverse_expansion"]),
        "reversal":adverse and persistent and st["failed_recovery"],
    }
    live=(mark-th["original_sl"])*side>terms["point"]
    remains_beyond=mapped is not None and (mark-mapped)*side<0
    lost=bool(after and ahead and live and gap<0 and remains_beyond)
    invalid=lost and bool(dynamic.get(s,False))
    deteriorating=invalid or (lost and persistent and adverse and (peers or press or st["adverse_expansion"]))
    material=gap<0 and -gap>=min(terms["spread"],st["atr"])
    confirmed=bool(invalid and twice and persistent and
        (st["failed_recovery"] or (material and (peers or weak or press))))
    label=("awaiting_post_entry_bar" if not after else "unknown_quote_basis" if mapped is None else
        "ineffective_before_stop" if not ahead else "stop_already_reached" if not live else
        "confirmed_invalidation" if confirmed else "thesis_invalid" if invalid else
        "unconfirmed_retest" if gap<=0 or prior<0 else "intact")
    actions=dict(A="HOLD",B=base["actions"]["B"],C="EXIT" if invalid else "HOLD",
        D="EXIT" if confirmed else "HOLD",
        E=("PARTIAL" if base["partial"] else "PROTECT" if base["stop"] is not None else "HOLD") if deteriorating else "HOLD")
    choice=fit["choice"] if fit and fit.get("validated") else "A"
    actions["F"]=actions[choice]
    return dict(state=label,level=level,anchor=anchor,original_level=th["level"],executable_level=mapped,pre_stop_feasible=ahead if mapped is not None else None,
        general_level=general,general_feasible_before_sl=general_feasible,material_depth=material,
        remains_beyond=remains_beyond,deteriorating=deteriorating,margin_to_stop=None if mapped is None else (mapped-th["original_sl"])*side,
        adverse_depth_atr=max(0,-gap)/st["atr"],two_closes_beyond=bool(twice and gap<0),
        persistence=persistent,momentum_atr=mom,acceleration_atr=acc,relative_btc_15=rel,breadth=breadth,
        relative_native_12=market.get("relative_native_12"),
        quote_midpoint_pressure=pressure,volatility_atr=st["atr"],immediate_structure_break=st["failed_recovery"],
        recovery_probability=fit.get("recovery_probability") if fit and invalid else None,
        selected=choice,review_n=fit.get("n") if fit else None,actions=actions)

SPEED_LEGS={"A":"thesis_exit","B":"speed_B","C":"speed_C","D":"speed_D"}

def speed_events(tr,frames,until):
    # The event writer commits before the watchdog advances the archived quote cursor.
    speed=tr["reaction"]
    for seal,body in frames.execute("""select seal,body from reaction_events
        where ticket=? and seal>? and seal<=? order by seal,event_id""",
        (speed["position"],speed["cursor"],until)):
        event=json.loads(body)
        if event["entry_ms"]!=tr["terms"]["entry_ms"]:continue
        speed["observations"]+=1
        if "coverage_gap" in event["flags"]:speed["gap"]=True
        if event["type"]=="closed_bar" and not event["initial"]:speed["closed_bars"]+=1
        for k,action in event["decisions"].items():
            leg=tr["policies"][SPEED_LEGS[k]]
            stat=speed["samples"][k]
            stat["n"]+=1
            stat["cpu_ms"]+=event["timing"]["cpu_ms"]
            stat["ms"]+=event["timing"]["processing_ms"]
            if action=="EXIT" and leg["qty"] and "exit_seal" not in leg:
                leg.update(exit_seal=seal,event_ms=event["event"],evidence=event["thesis"]["state"])
                if seal<tr["last"]:speed["gap"]=True
        speed["cursor"]=seal

def speed_result(tr):
    speed=tr["reaction"];policies=tr["policies"]
    legs={k:policies[name] for k,name in SPEED_LEGS.items()}
    ref=policies["A"]
    speed["paired"]=bool(tr.get("eligible") and not tr.get("awaiting_broker") and not speed.get("gap")
        and speed["observations"] and all("end" in p for p in legs.values()))
    result={}
    for k,p in legs.items():
        if "end" not in p:continue
        delta=p["net"]-ref["net"];exited=p["reason"]=="EXIT"
        delayed=legs["C"]["end"]<p["end"] and legs["C"]["net"]>p["net"] and legs["C"]["reason"]=="EXIT"
        if not speed["paired"]:grade="insufficient_evidence"
        elif exited and delta<0:grade="premature" if ref["reason"]=="TP" else "incorrect"
        elif delayed and exited and delta>0:grade="correct_late"
        elif delayed and p.get("exit_seal") and p["exit_seal"]>legs["C"]["exit_seal"]:grade="missed_by_delay"
        elif delayed:grade="unconfirmed_timing_difference"
        elif exited and delta>0:grade="correct_timely"
        elif not exited and ref["reason"]=="TP":grade="correct_hold"
        else:grade="insufficient_evidence"
        result[k]=dict(net=p["net"],vs_periodic=p["net"]-legs["A"]["net"],vs_bracket=delta,
            end=p["end"],decision_seal=p.get("exit_seal"),quality=grade,
            protected=p.get("loss_saved_usd"),sacrificed=p.get("gain_forgone_usd"),
            false_alarm=exited and delta<0,premature=exited and p["end"]<ref["end"] and delta<0,
            reduced_loss=bool(p.get("loss_reduced")),latency_ms=p["end"]-p["event_ms"] if exited and p.get("event_ms") else None)
    speed["outcomes"]=result

def profit_track(db,r,at,frames,feed,mem=None,attempt=None):
    ticket=r["entry_deals"][0];s=r["symbol"];p=r["packet"];e=r["entry_time_ms"]
    prior=db.execute("select start,cursor,state,body from profit_tracks where ticket=?",(ticket,)).fetchone()
    if not prior and r["state"]!="OPEN":
        epoch=db.execute("select value from config where key='thesis_epoch'").fetchone()[0]
        if not r.get("exit_time_ms") or p["bar_close_ms"]<epoch:return
        th=sealed_thesis(mem,r,epoch,attempt)
        missing=dict(terms=dict(arm=r["candidate"],signal=r["signal"],risk=p["risk"],side=1 if p["side"]=="BUY" else -1,
            phase=th.get("phase") if th else None),thesis=th,policies={},eligible=False,partial_history=True,
            exclusion="no_live_management_checkpoint",actual_net=r["diagnostics"]["realized_net"],actual_end=r["exit_time_ms"])
        db.execute("insert or ignore into profit_tracks values(?,?,?,'UNOBSERVED',?)",(ticket,e,e,dump(missing)))
        return
    if prior and prior[2]!="OPEN" and json.loads(prior[3]).get("actual_net") is not None:return
    spec=mt.symbol_info(s)
    if not spec:raise ValueError("missing contract "+s)
    side=1 if p["side"]=="BUY" else -1
    entry=r["diagnostics"]["executed_price"];arm=r["candidate"];tf=int(arm.rsplit("/M",1)[1]) if "/M" in arm and arm.rsplit("/M",1)[1].isdigit() else (15 if "volatility" in arm.lower() else 30 if "reversion" in arm.lower() else 60)
    family=arm.split("/")[1] if "/M" in arm and arm.count("/")>=2 else arm.split("/")[0];bar=at//(tf*M)*(tf*M)
    def market(t,limit):
        rec=frames.execute("select data,bound,seal from market_frames where bound<=? and seal<=? and bound>=? order by bound desc limit 1",(t,limit,t-5*M)).fetchone()
        if not rec:return {}
        x=json.loads(rec[0]);v=x["instruments"].get(s,{})
        return dict(v,breadth=x["breadth"],leader=x.get("leader"),correlations=x["correlations"].get(s),frame_bar=rec[1],frame_seal=rec[2])
    pos=None
    if r["state"]=="OPEN" and len(r["positions"])==1:
        pos=next(iter(mt.positions_get(ticket=r["positions"][0]) or []),None)
    q=mt.symbol_info_tick(s)
    if not prior:
        if not pos or not q or not 0<=now()-q.time_msc<30000:return
        initial=market(p["bar_close_ms"],e)
        epoch=db.execute("select value from config where key='profit_epoch'").fetchone()[0]
        u=dict(symbol=s,entry=entry,entry_ms=e,side=side,tf=tf,family=family,arm=r["candidate"],
            size=spec.trade_contract_size if spec.currency_profit=="USD" else spec.trade_tick_value_loss/spec.trade_tick_size,point=spec.point,tick=spec.trade_tick_size,minimum=spec.volume_min,step=spec.volume_step,
            guard=max(spec.trade_stops_level,spec.trade_freeze_level,1)*spec.point,fee=entry*spec.trade_contract_size*FEE_RATE,
            tp=p["take_profit"],risk=p["risk"],volume=r["volume"],regime=initial.get("regime","unknown"),
            phase=initial.get("phase_metrics",{}).get("phase","unknown"),initial=initial,signal=r["signal"])
        start=cursor=now()
        tr=dict(terms=u,eligible=spec.currency_profit=="USD" and e>=epoch and start-e<=90000 and p.get("exit_policy") in POLICIES,
            partial_history=e<epoch or start-e>90000,last=start,policies={k:dict(qty=r["volume"],sl=p["stop_loss"],cash=0.,cost=0.,mfe=0.,mae=0.,dd=0.) for k in "ABCDE"})
        thesis_epoch=db.execute("select value from config where key='thesis_epoch'").fetchone()[0]
        th=sealed_thesis(mem,r,thesis_epoch,attempt)
        if th:
            tr["thesis"]=th
            for key in list(THESIS_LEGS.values())[2:]:
                tr["policies"][key]=tr["policies"]["A"].copy()
            speed_epoch=db.execute("select value from config where key='speed_epoch'").fetchone()[0]
            if e>=speed_epoch and frames.execute("select 1 from sqlite_master where name='reaction_events'").fetchone():
                tr["reaction"]=dict(position=pos.ticket,cursor=e,observations=0,closed_bars=0,
                    samples={k:dict(n=0,ms=0.,cpu_ms=0.) for k in "ABCD"})
                for k in "BCD":tr["policies"][SPEED_LEGS[k]]=tr["policies"]["A"].copy()
        state="OPEN"
    else:
        start,cursor,state,body=prior;tr=json.loads(body);u=tr["terms"]
    reason=r.get("close_basis")
    manual=bool(set(r["exit_reasons"])&{0,1,2})
    safety=reason in ("emergency","protection_mismatch","funding_unverified","funding_budget")
    if r["exit_time_ms"]:
        tr.update(actual_net=r["diagnostics"]["realized_net"],actual_end=r["exit_time_ms"],
            exit_type="manual" if manual else "safety" if safety else "server" if set(r["exit_reasons"])<={4,5} else "operational",basis=reason)
    verified_server_close=(reason=="broker_SL" and set(r["exit_reasons"])=={4} or
                           reason=="broker_TP" and set(r["exit_reasons"])=={5})
    if manual or safety or (reason and not verified_server_close) or r.get("protection",{}).get("changed"):
        tr["eligible"]=False
    if r.get("protection",{}).get("changed") and prior:tr["manual_protection"]=r["protection"]
    if state=="OPEN" and cursor<at-2000:
        until=min(at-2000,cursor+6*3600000)
        ticks=mt.copy_ticks_range(s,dt(cursor-1000),dt(until+1000),mt.COPY_TICKS_ALL)
        if ticks is None:raise ValueError("profit tick gap")
        ticks=ticks[(ticks["time_msc"]>cursor)&(ticks["time_msc"]<=until)&(ticks["ask"]>=ticks["bid"])&(ticks["bid"]>0)]
        if "reaction" in tr:speed_events(tr,frames,until)
        for row in ticks[np.argsort(ticks["time_msc"],kind="stable")]:
            t=int(row["time_msc"])
            if t-tr["last"]>60000 or (t+7200000)//86400000!=(e+7200000)//86400000:
                state="GAP" if t-tr["last"]>60000 else "FUNDING_UNKNOWN";tr["eligible"]=False;break
            tr["last"]=t
            d=tr.get("pending")
            if d and t>d["seal"]:tr.pop("pending")
            else:d=None
            anchor=tr.get("anchor")
            if anchor and t>=anchor["ms"]:tr["offset"]=anchor["delta"]
            if tr.get("offset") is None:
                tr["eligible"]=False;state="UNKNOWN_QUOTE_BASIS";break
            mark=float(row["bid" if side==1 else "ask"])+tr["offset"]
            floating=((mark-entry)*side-u["point"])*u["size"]*u["volume"]-u["fee"]*u["volume"]
            tr.setdefault("first_exit",floating)
            if tr.get("next_seal") and t>tr["next_seal"]:
                tr["next_evaluation"]=floating;tr.pop("next_seal")
            if tr.get("pullback") and floating>tr["pullback"]["peak"]:tr["recovered"]=True
            if profit_step(tr,t,mark,d,bool(safety and r["exit_time_ms"] and t>=r["exit_time_ms"])):
                state="MATURE";tr["mature"]=now();break
        cursor=until

    if pos and q and 0<=now()-q.time_msc<30000 and q.ask>=q.bid>0 and pos.sl and pos.tp:
        import time
        periodic_started=time.perf_counter_ns()
        periodic_cpu=time.process_time_ns()
        raw=mt.copy_rates_range(s,getattr(mt,"TIMEFRAME_H1" if tf==60 else "TIMEFRAME_M"+str(tf)),dt(bar-40*tf*M),dt(bar-1))
        if raw is None or len(raw)<22 or int(raw[-1]["time"])*1000+tf*M!=bar:raise ValueError("native bar unavailable "+s)
        b=pd.DataFrame(raw)
        if "level" not in tr:
            before=b[b.time*1000+tf*M<=p["bar_close_ms"]].tail(6)
            tr["level"]=float(before.low.min() if side>0 else before.high.max()) if len(before)==6 else p["stop_loss"]
        native_complete=bool(np.all(np.diff(b.time.to_numpy()[-17:])==tf*60))
        if not native_complete:tr["eligible"]=False
        st=profit_structure(b,side,tr["level"],family)
        market_now=market(at,at);mark=q.bid if side==1 else q.ask
        if tr.get("thesis",{}).get("family")=="relative_strength":
            btc=mt.copy_rates_range("BTCUSD",getattr(mt,"TIMEFRAME_H1" if tf==60 else "TIMEFRAME_M"+str(tf)),
                dt(bar-13*tf*M),dt(bar-1))
            if btc is not None and len(btc)==13 and np.array_equal(btc["time"],b.time.to_numpy()[-13:]):
                market_now["relative_native_12"]=float(b.close.iloc[-1]/b.close.iloc[-13]-btc["close"][-1]/btc["close"][0])
        if tr.get("checkpoint_volume") and not math.isclose(pos.volume,tr["checkpoint_volume"]):
            tr["eligible"]=False;tr["exclusion"]="broker_volume_changed"
        tr["checkpoint_volume"]=pos.volume
        u.update(spread=q.ask-q.bid,vol_ratio=market_now.get("vol_ratio") or 1.)
        profit=pos.profit+pos.swap-u["fee"]*pos.volume-u["point"]*u["size"]*pos.volume
        floor=((pos.sl-entry)*side-2*u["point"])*u["size"]*pos.volume+pos.swap-u["fee"]*pos.volume
        peak=max(0.,profit,tr.get("peak",0.))
        tr.update(peak=peak,trough=min(0.,profit,tr.get("trough",0.)))
        model=None
        for scope in reversed(profit_groups(u)):
            fit=db.execute("select fit from profit_reviews where scope=? and seal<? order by n desc limit 1",(scope,e)).fetchone()
            if fit:model=json.loads(fit[0]);break
        vote=profit_actions(st,u,mark,pos.sl,profit,pos.volume,model)
        if "B" in st["flags"] and not tr.get("pullback"):
            tr.update(pullback=dict(peak=peak),recovered=False)
        if st["reversal"]:tr.setdefault("alarm",dict(at=at,net=profit))
        archive=mt.copy_ticks_range(s,dt(q.time_msc-1000),dt(q.time_msc+1000),mt.COPY_TICKS_ALL)
        matches=archive[archive["time_msc"]==q.time_msc] if archive is not None else []
        if len(matches):
            tr["anchor"]=dict(ms=now(),delta=mark-float(matches[-1]["bid" if side==1 else "ask"]))
            if not prior:
                start=cursor=tr["last"]=tr["anchor"]["ms"]
                tr["offset"]=tr["anchor"]["delta"]
        else:tr["eligible"]=False
        if tr.get("thesis"):
            th=tr["thesis"]
            review=db.execute("select fit from profit_reviews where scope=? and seal<? order by n desc limit 1",
                ("thesis/"+arm,e)).fetchone()
            fit=json.loads(review[0]) if review else None
            d=thesis_decision(th,b,st,market_now,feed.get(s),u,mark,bar,
                q.bid-float(matches[-1]["bid"]) if len(matches) else None,vote,fit)
            vote["thesis"]=d
            vote["actions"].update({THESIS_LEGS[k]:d["actions"][k] for k in "CDEF"})
        still_open=mt.positions_get(ticket=pos.ticket)
        seal=now()
        if not still_open or not 0<=seal-q.time_msc<30000:
            if prior:db.execute("update profit_tracks set cursor=?,state=?,body=? where ticket=?",(cursor,state,dump(tr),ticket))
            return
        if "reaction" in tr:
            sample=tr["reaction"]["samples"]["A"]
            sample["n"]+=1
            sample["ms"]+=(time.perf_counter_ns()-periodic_started)/1e6
            sample["cpu_ms"]+=(time.process_time_ns()-periodic_cpu)/1e6
        vote["structural_actions"]=vote["actions"].copy()
        if not native_complete or state!="OPEN" or tr.get("last_bar")==bar or "pending" in tr:
            vote["actions"]={k:"MONITOR" for k in vote["actions"]}
            if "thesis" in vote:vote["thesis"]["actions"]={k:"MONITOR" for k in THESIS_LEGS}
        else:
            tr["last_bar"]=bar
            tr["pending"]=dict(vote,seal=seal)
            if "reaction" in tr and vote["actions"]["thesis_exit"]=="EXIT":
                tr["policies"]["thesis_exit"].setdefault("exit_seal",seal)
                tr["policies"]["thesis_exit"].setdefault("event_ms",bar)
        vote.update(seal=seal,native_bar=bar,closed=st,context=market_now,intrabar=feed.get(s),position=pos.ticket,
            quote_ms=q.time_msc,bid=q.bid,ask=q.ask,sl=pos.sl,tp=pos.tp,swap=pos.swap,volume=pos.volume,
            mark_net=profit,peak=peak,mae=tr["trough"],giveback=peak-profit,protected_estimate=max(0.,floor),
            residual=max(0.,profit-floor),sl_distance=(mark-pos.sl)*side,tp_distance=(pos.tp-mark)*side,
            multimarco_reversion=bool(st["reversal"] and (market_now.get("breadth") or 0)*side<0 and
                any(v>.6 for k,v in (market_now.get("correlations") or {}).items() if k!=s)),
            regime_changed=bool(u.get("regime")!="unknown" and market_now.get("regime")!=u["regime"]),
            model=model,authority="consultative",basis="sampled MT5 plus estimated exit friction")
        if "next_evaluation" not in tr and prior and tr.get("first_vote_bar",bar)<bar:tr.setdefault("next_seal",seal)
        tr.setdefault("first_vote_bar",bar)
        tr.setdefault("checkpoints",[]).append(dict(at=seal,values={k:dict(qty=v["qty"],net=v["cash"]+v["qty"]*((mark-entry)*side*u["size"]-u["fee"]-u["point"]*u["size"])) for k,v in tr["policies"].items()}))
        body=dump(vote);digest=hashlib.sha256(f"{ticket}|{seal}|{body}".encode()).hexdigest()
        db.execute("insert or ignore into profit_votes values(?,?,?,?,?)",(ticket,seal,bar,body,digest))
    if state=="MATURE":
        if r["exit_time_ms"] is None:tr["awaiting_broker"]=True
        if tr["policies"]["A"]["reason"] not in ("TP","SL"):tr["eligible"]=False
        a=tr["policies"]["A"]
        if tr.get("actual_net") is not None:
            tr["awaiting_broker"]=False
            tr["actual_minus_A"]=tr["actual_net"]-a["net"]
            if tr.get("exit_type")=="server":
                expected=4 if a["reason"]=="SL" else 5
                if expected not in r["exit_reasons"] or abs(tr["actual_end"]-a["end"])>60000:
                    tr["eligible"]=False;tr["exclusion"]="broker_reference_disagrees"
        if tr.get("actual_end") and tr["actual_end"]<a["end"] and tr.get("actual_net") is not None:
            tr["early_exit_audit"]=dict(source=tr["exit_type"],demo_usd=tr["actual_net"],bracket_usd=a["net"],
                protected=max(0.,tr["actual_net"]-a["net"]),sacrificed=max(0.,a["net"]-tr["actual_net"]),
                eventual_hit=a["reason"],exit_ms=tr["actual_end"],benchmark_end=a["end"])
        if "reaction" in tr:speed_result(tr)
        if tr.get("alarm"):tr["alarm"]["false_vs_hold"]=a["net"]>tr["alarm"]["net"]
    db.execute("insert or replace into profit_tracks values(?,?,?,?,?)",(ticket,start,cursor,state,dump(tr)))

def profit_cycle(db,ledger,frames,mem=None):
    from evolution26.feed import CRYPTOS,TRAD
    profit_setup(db)
    at=now();feed={};errors=[]
    for sym in (*CRYPTOS,*TRAD):
        try:
            feed[sym]=quote_evidence(sym,at)
            db.execute("insert or replace into profit_feed values(?,?,?)",(sym,at,dump(feed[sym])))
        except Exception as exc:errors.append((sym,str(exc)))
    db.commit()
    for body,attempt in ledger.execute("select report,attempted_ms from intents where json_array_length(report,'$.entry_deals')>0"):
        r=json.loads(body)
        try:
            with db:profit_track(db,r,at,frames,feed,mem,attempt)
        except Exception as exc:errors.append((r["signal"],str(exc)))
    with db:profit_review(db,now())
    from .experience import profit_memory
    profit_memory(db)
    return errors

if __name__=="__main__":run()
