"""Prospective entry comparisons in the existing multi-market shadow observer."""
import json
import math
import time
from contextlib import closing
from collections import defaultdict
import numpy as np
import pandas as pd
from .feed import mt,now,dt,bars,FEE_RATE,CRYPTOS
from .market_intelligence import encode,phase_metrics
from .router import resample
from .confirmations import structure
from .pricing import bracket,settlement

M=60000
POLICIES="ABCDEFGH"

def setup(db):
    db.executescript("""
    create table if not exists entry_trials(id text primary key,symbol text,bound integer,seal integer,plan text,body text,state text);
    create index if not exists entry_trial_state on entry_trials(state);
    create table if not exists entry_reviews(scope text,n int,seal int,fit text,primary key(scope,n));
    create table if not exists reaction_events(ticket integer, event_id text, seal integer, body text,
        first_quote integer, primary key(ticket,event_id));
    create index if not exists reaction_seals on reaction_events(ticket,seal);
    create table if not exists reaction_state(ticket integer primary key, body text);
    create table if not exists financing_trials(id text primary key,seal integer,state text,body text);
    create index if not exists financing_active on financing_trials(state,seal);
    create table if not exists position_sampling(ticket integer,ts integer,body text,primary key(ticket,ts));
    create table if not exists entry_checks(id text,at integer,stage text,quote_ms integer,body text,
        primary key(id,stage,at));
    create table if not exists rejection_links(source text,key text,reason text,episode text,signal_id text,
        market text,bound integer,seal integer,primary key(source,key,reason));
    create table if not exists rejection_epochs(name text primary key,at integer);
    """)
    db.execute("insert or ignore into rejection_epochs values('coverage',?)",(now(),))

def register(db,bound,plan):
    orig=next(u for u in plan["candidates"] if u["id"]==plan["original"])
    source=db.execute("select features,vote from signals where id=?",(orig["id"],)).fetchone()
    f,v=map(json.loads,source)
    others=[u for u in plan["candidates"] if u["arm"].split("/")[1]!=f["strategy"] and u["viable"]]
    alt=max(others,key=lambda u:(u["precision_rank"],u["r"]),default=None)
    stamp=now()
    probe=v.get("shadow_confirmations",{})
    if stamp>=bound+180000 or not probe.get("structure"):
        reason="expired" if stamp>=bound+180000 else "missing_sealed_structure"
        db.execute("insert or ignore into entry_checks values(?,?,?,null,?)",(orig["id"],stamp,"registration",encode({"reason":reason})))
        return
    scope=f["arm"]+"/"+plan["context"]["regime"]
    previous=db.execute("select fit from entry_reviews where scope=? and seal<? order by n desc limit 1",(scope,bound)).fetchone()
    native=int(f["minutes"])*M
    rules=dict(original=orig["id"],scope=scope,f=f,probe=probe,frame=plan["context"],other=alt,
        spread_at_seal=((v.get("execution_quotes") or {}).get("seal") or {}).get("spread"),
        timing_policy="postseal-v1",quote_windows_ms=[15000,30000,60000,120000],minimum_net_room_r=1.,
        version=3,forecast_version=v.get("version"),expected_r=v.get("expected_r"),expires=bound+2*native+M,horizon=bound+3*native+5*M,
        trained=json.loads(previous[0]) if previous else None,authority="shadow")
    if f["symbol"] in CRYPTOS:
        rules["capture"]=capture_plan(db,plan,rules,bound)
        level=broken_level(v.get("adaptive") or {},f["side"])
        if level is not None:
            rules["level_test"]=dict(level=level,version=1,quote_window_ms=30000)
        stamp=now()
        if stamp>=bound+180000:
            db.execute("insert or ignore into entry_checks values(?,?,?,null,?)",
                (orig["id"],stamp,"registration",encode({"reason":"expired_during_sealing"})))
            return
    db.execute("insert or ignore into entry_trials values(?,?,?,?,?,?,'active')",(orig["id"],f["symbol"],bound,stamp,
        encode(rules),encode(dict(legs={k:dict(status="waiting") for k in POLICIES},events=[],last=stamp))))

def broken_level(scenario,side):
    level=scenario.get("resistance" if side==1 else "support")
    extreme=scenario.get("high" if side==1 else "low")
    if level is not None and extreme is not None and side*(extreme-level)>0:
        return level

def level_observation(side,level,bar,had_acceptance):
    beyond=side*(bar["close"]-level)>0
    touched=side*(bar["low" if side==1 else "high"]-level)<=0
    return dict(accept=beyond,retest=bool(had_acceptance and touched and beyond))

def level_tick(plan,body,q,s,at):
    rule=plan["level_test"];f=plan["f"];side=f["side"];bound=f["ms"]
    base=body["legs"]["A"]
    if base["status"]!="filled":return
    book=body.setdefault("level_test",dict(last_bar=bound,signals=[],legs={}))
    bar=at//(5*M)*(5*M)
    if book.get("ended"):return
    mark=q.bid if side==1 else q.ask
    ref=base["plan"]
    if min(side*(mark-ref["stop"]),side*(ref["target"]-mark))<=0:
        book["ended"]="original_bracket_hit";return
    if bar<=bound:return
    if bar>book["last_bar"]:
        if bar-book["last_bar"]!=5*M or at-bar>30000:
            book["gap"]=True;return
        raw=bars(f["symbol"],mt.TIMEFRAME_M5,dt(bar-5*M),dt(bar-1))
        if raw is None or raw.empty or raw.index[-1]!=dt(bar-5*M):return
        seal=now()
        if seal-bar>30000 or seal>=plan["expires"]:return
        obs=level_observation(side,rule["level"],raw.iloc[-1],book.get("accepted",False))
        book["signals"].append(dict(bar=bar,seal=seal,**obs))
        book.update(last_bar=bar,accepted=obs["accept"])
    if book.get("gap") or not book["signals"]:return
    obs=book["signals"][-1]
    if not obs["seal"]<q.time_msc<=at<=min(bar+rule["quote_window_ms"],plan["expires"]) or at-q.time_msc>5000:return
    price=(q.ask if side==1 else q.bid)+side*s["point"]
    if side*(price-ref["entry"])>1e-10:return
    for name in ("accept","retest"):
        if obs[name] and name not in book["legs"]:
            leg={}
            if fill_leg(leg,q,s,side,ref["stop"],ref["target"],obs["seal"],name):
                book["legs"][name]=leg

def assess(raw,f,bound,frame,*,native_reader=bars):
    if raw is None or raw.empty:return
    n=int(f["minutes"]);side=int(f["side"])
    b=resample(raw,n).loc[:pd.Timestamp(bound,unit="ms",tz="UTC")]
    native_closes=[]
    # Phase still requires actual contiguous M5 observations. A broker-native
    # closed M15/M30/H1 can supply its own OHLC for an older missing aggregate.
    if native_reader is not None and n in (15,30,60):
        expected=pd.date_range(end=dt(bound),periods=17,freq=f"{n}min")
        missing=expected.difference(b.index)
        if len(missing):
            duration=pd.Timedelta(minutes=n)
            tf={15:mt.TIMEFRAME_M15,30:mt.TIMEFRAME_M30,60:mt.TIMEFRAME_H1}[n]
            native=native_reader(f["symbol"],tf,missing[0]-duration,dt(bound-1))
            if native is not None and not native.empty:
                native=native.copy()
                native.index=native.index+duration
                supplement=native.loc[native.index.isin(missing),b.columns].dropna()
                supplement=supplement.loc[~supplement.index.duplicated()]
                native_closes=[int(stamp.timestamp()*1000) for stamp in supplement.index]
                b=pd.concat([b,supplement]).sort_index()
    if len(b)<25 or int(b.index[-1].timestamp()*1000)!=bound or b.index[-1]-b.index[-17]!=pd.Timedelta(minutes=16*n):return
    st=structure(b,side);p=phase_metrics(raw,bound)
    if not p.get("atr"):return
    changes=b.close.diff()
    atr=float((pd.concat([b.high-b.low,(b.high-b.close.shift()).abs(),(b.low-b.close.shift()).abs()],axis=1).max(axis=1)).tail(16).mean())
    if not atr>0:return
    rel=(frame.get("relative_btc") or {}).get("15")
    persistence=float((changes.tail(4)*side>0).mean())
    recovered=side*(b.close.iloc[-1]-b.close.iloc[-2])>0
    broken=st["break_side"]==side
    level=st["pivot_high" if side==1 else "pivot_low"] if broken else st["previous_close"]
    invalid=st["pivot_low" if side==1 else "pivot_high"]
    obstacle=p["resistance" if side==1 else "support"]
    confirms=bool(recovered and (broken or st["trend"]==side or persistence>=.75) and
        st["immediate_momentum"]>0 and st["acceleration"]>0 and not st["failed_break"] and
        "sobreextension" not in p["flags"] and not (rel is not None and rel*side<0 and persistence<.75))
    return dict(bar=bound,native_mt5_recovered_closes=native_closes,atr=atr,structure=st,phase=p["phase"],confirmed=confirms,persistence=persistence,
        level=level,invalidation=invalid,obstacle=obstacle,relative=rel,m5_acceleration=p["acceleration_atr"],
        opposing_wick=(b.high.iloc[-1]-b.close.iloc[-1] if side==1 else b.close.iloc[-1]-b.low.iloc[-1])/atr,
        volatility=p["volatility_atr"])

def fill_leg(leg,q,s,side,sl,tp,stamp,kind):
    if q.time_msc<=stamp:return False
    price=(q.ask if side==1 else q.bid)+side*s["point"]
    mark=q.bid if side==1 else q.ask
    guard=max(s["trade_tick_size"],s["trade_stops_level"]*s["point"])
    if min((mark-sl)*side,(tp-mark)*side,(price-sl)*side)<guard:return False
    fee=price*s["trade_contract_size"]*FEE_RATE
    leg.update(status="filled",ms=q.time_msc,seal=stamp,reason=kind,bid=q.bid,ask=q.ask,
        plan=dict(entry=price,mid=(q.bid+q.ask)/2,side=side,stop=sl,target=tp,fee=fee,
            unit=(abs(price-sl)+2*s["point"])*s["trade_contract_size"]+fee))
    return True

def value(leg,q,s,end,*,allow_reference_rollover=False):
    p=leg["plan"];start=leg["ms"]
    anchor=q[q["time_msc"]==start]
    after=q[(q["time_msc"]>start)&(q["time_msc"]<=end+M)&(q["bid"]>0)&(q["ask"]>=q["bid"])]
    if not len(anchor) or not len(after):return
    t=after["time_msc"]
    b=after["bid"]+leg["bid"]-anchor[-1]["bid"];a=after["ask"]+leg["ask"]-anchor[-1]["ask"]
    if not np.all(a>=b):return
    result=settlement(p,t,b,a,end,s,1)
    if not result:return
    gaps=np.diff(np.r_[start,t[t<=result["end"]]])
    if not len(gaps) or gaps.max()>M or gaps.min()<0:return
    if not allow_reference_rollover and (start+7200000)//86400000!=(result["end"]+7200000)//86400000:return
    return dict(net_r=result["net"]/p["unit"],cost_r=result["cost"]/p["unit"],mfe_r=result["favorable"]/p["unit"],
        mae_r=result["adverse"]/p["unit"],end=result["end"],reason=result["reason"])

WINDOWS=("original","15s","30s","60s","adaptive")

def capture_plan(db,group,rules,bound):
    """Freeze routing before the first executable quote. Forecasts retain their own horizon."""
    f=rules["f"];phase=rules["frame"].get("phase_metrics") or {}
    facts=rules["probe"]["confirmations"];m=rules["probe"]["measurements"]
    side=f["side"];room=m.get("target_room_r");spread=m.get("spread_stop")
    speed=side*phase.get("momentum_atr",0);acc=side*phase.get("acceleration_atr",0)
    persistence=phase.get("persistence",0);depth=phase.get("depth_atr",0)
    clean=facts.get("no_failed_break") and facts.get("aligned_BTC") and facts.get("positive_momentum")
    route="adaptive_window"
    if room is not None and spread is not None and room<=spread:route="switch"
    elif clean and speed>0 and acc>0 and persistence>=.5:route="immediate"
    elif phase.get("phase") in ("retroceso","consolidacion"):route="retest"
    elif facts.get("aligned_H4") and speed>0:route="context_price"
    if group.get("selection")==group.get("original") and clean:route="immediate"
    target=(group.get("phase_trial") or {}).get("D") or {}
    source=next((u for u in group["candidates"] if u["id"]==target.get("id")),None)
    from evolution.demo_live import CRYPTO_PRIORITY
    if source and source["arm"] not in CRYPTO_PRIORITY[f["symbol"]]:source=None
    row=db.execute("select json_extract(data,'$.equity') from market_frames where bound=?",(bound,)).fetchone()
    depth_fraction=depth*(phase.get("atr") or f["atr"])/f["dist"]
    fraction=max(.05,min(.35,depth_fraction/(1+max(0,speed))+max(0,spread or 0)/2))
    ttl=min(300000,max(15000,int(300000/(1+max(0,speed)*persistence+max(0,phase.get("volatility_atr",0))))))
    scope="/".join(("capture",rules["scope"],str(phase.get("phase")),str(rules.get("version")),str(rules.get("forecast_version"))))
    fit=db.execute("select fit from entry_reviews where scope=? and seal<? order by n desc limit 1",
                   (scope,bound)).fetchone()
    forecast=json.loads(fit[0]) if fit else None
    if route=="context_price" and forecast:
        fit=forecast["estimate"]
        if fit.get("context_fill_probability")==0 or (
                fit.get("context_wait_increment",0)<0 and clean and persistence>=.5):
            route="immediate" if clean else "adaptive_window"
    joint=route if source and source["id"]==group["original"] else "joint_specialist" if source else "switch"
    return dict(route=route,joint=joint,source=source,rr=float(target["target"]) if source else 1.6,
        scope=scope,phase=phase.get("phase"),fraction=fraction,ttl_ms=ttl,forecast=forecast,
        budget=(row[0]*.0005 if row and row[0] else None),budget_basis="existing_shadow_crypto_rate",
        inputs=dict(speed=speed,acceleration=acc,persistence=persistence,depth=depth,spread_stop=spread,
                    volatility=phase.get("volatility_atr"),room=room,aligned_btc=facts.get("aligned_BTC")),
        label="capped_bracket_"+str(int(f["minutes"])*3+5)+"m",authority="consultative")

def capture_lots(leg,s,budget):
    if not budget:return 0.
    step=s["volume_step"]
    qty=min(s["volume_max"],math.floor(budget/leg["plan"]["unit"]/step+1e-10)*step)
    return round(qty,8) if qty>=s["volume_min"]-1e-9 else 0.

def capture_tick(db,ident,plan,body,s,q,at):
    cfg=plan["capture"];legs=body["legs"];a=legs["A"];ref=a["plan"];side=ref["side"]
    book=body.setdefault("capture",dict(legs={},votes=[]));tracked=book["legs"]
    fresh=bool(q and q.ask>=q.bid>0 and 0<=at-q.time_msc<=5000)
    if at<=plan["expires"]:
        native=body.get("native") or {}; inv=native.get("invalidation")
        if "bid_offset" not in book and fresh:
            anchor_ticks=mt.copy_ticks_range(plan["f"]["symbol"],dt(q.time_msc-1000),dt(q.time_msc+1),mt.COPY_TICKS_ALL)
            anchors=anchor_ticks[anchor_ticks["time_msc"]==q.time_msc] if anchor_ticks is not None else []
            if len(anchors):book.update(bid_offset=q.bid-float(anchors[-1]["bid"]),basis_ms=q.time_msc)
        basis=book.get("bid_offset")
        shift=basis+(q.ask-q.bid if side<0 else 0) if basis is not None and fresh else None
        current=native.get("bar")==at//(plan["f"]["minutes"]*M)*(plan["f"]["minutes"]*M)
        if current and fresh and native.get("seal",at)<q.time_msc and native["structure"]["failed_break"]:
            book.setdefault("failed_thesis_ms",native["seal"])
        invalid=bool(body.get("invalidated") or book.get("failed_thesis_ms"))
        reasons={}
        for name,fraction,ttl in (("fixed_price",.15,5*M),("context_price",cfg["fraction"],cfg["ttl_ms"])):
            leg=tracked.setdefault(name,dict(status="waiting"));deadline=a["ms"]+ttl
            if leg["status"]!="waiting":continue
            if invalid or body.get("gap") or at>deadline:
                why="invalidated" if invalid else "coverage_gap" if body.get("gap") else "deadline"
                leg.update(status="expired",reason=why,at=at);reasons[name]=[why];continue
            px=((q.ask if side==1 else q.bid)+side*s["point"]) if fresh else None
            checks=dict(fresh=fresh,current_native=current,post_seal=bool(fresh and q.time_msc>max(a["ms"],native.get("seal",at))),
                thesis_live=bool(fresh and current and not native["structure"]["failed_break"] and shift is not None and
                    (inv is None or ((q.bid if side==1 else q.ask)-inv-shift)*side>0)),
                price=px is not None and (ref["entry"]-px)*side>=fraction*abs(ref["entry"]-ref["stop"]))
            if name=="context_price":
                obstacle=native.get("obstacle")
                checks["remaining_reward"]=px is not None and obstacle is not None and shift is not None and (obstacle+shift-px)*side>q.ask-q.bid+px*FEE_RATE
            reasons[name]=[k for k,v in checks.items() if not v]
            if not reasons[name] and not fill_leg(leg,q,s,side,ref["stop"],ref["target"],native["seal"],name):
                reasons[name]=["contract_geometry"]
        # A change of family needs its own natural signal, thesis and post-seal quote.
        switch=book.get("switch_signal")
        if switch and at>=switch["expiry"] and "switch" not in tracked:book.pop("switch_signal")
        if fresh and "switch" not in tracked and ("switch" in (cfg["route"],cfg["joint"]) or invalid):
            from evolution.demo_live import CRYPTO_PRIORITY
            reasons["switch"]=["no_eligible_natural_specialist"]
            if not book.get("switch_signal"):
                for arm,ms,stamp,features,vote in db.execute("""select arm,ms,seal,features,vote from signals
                    where symbol=? and ms>=? and ms>? and ms<=? and seal<=? and reason='natural'
                    order by ms,seal,arm""",(plan["f"]["symbol"],plan["f"]["ms"],at-180000,at,at)):
                    alt=json.loads(features);checks=json.loads(vote).get("shadow_confirmations",{})
                    flags=checks.get("confirmations",{})
                    if arm not in CRYPTO_PRIORITY[alt["symbol"]] or alt["strategy"]==plan["f"]["strategy"]:continue
                    lacking=[k for k in ("no_failed_break","positive_momentum","room_to_prior_extreme") if not flags.get(k)]
                    if lacking:
                        reasons[arm+"/"+str(ms)]=lacking;continue
                    quoted=(json.loads(vote).get("execution_quotes") or {}).get("seal") or {}
                    reference=quoted.get("ask" if alt["side"]==1 else "bid")
                    if not reference:
                        reasons[arm+"/"+str(ms)]=["missing_sealed_quote"];continue
                    book["switch_signal"]=dict(id=arm+"/"+str(ms),arm=arm,side=alt["side"],dist=alt["dist"],reference=reference,
                        expiry=ms+180000,source_seal=stamp,seal=now());break
            switch=book.get("switch_signal")
            if switch:reasons["switch"]=["post_specialist_seal"]
            if switch and q.time_msc>switch["seal"]:
                pp=bracket(switch,q.bid,q.ask,s,1);leg={}
                px=q.ask if switch["side"]==1 else q.bid
                reasons["switch"]=["contract_geometry"] if not pp else ["price_chase"]
                if pp and (px-switch["reference"])*switch["side"]<=0 and fill_leg(leg,q,s,switch["side"],pp["stop"],pp["target"],switch["seal"],"authorized:"+switch["arm"]):
                    tracked["switch"]=leg;reasons["switch"]=[]
        routes={"immediate":a,"confirm":legs["B"],"retest":legs["D"],
            "adaptive_window":body.get("timing",{}).get("legs",{}).get("adaptive",{}),**tracked}
        if cfg["joint"]=="joint_specialist" and "joint_specialist" not in tracked and fresh:
            u=cfg["source"]
            if q.time_msc>body["legs"]["A"]["seal"] and at<plan["f"]["ms"]+180000:
                bracket_plan=bracket(u,q.bid,q.ask,s,1);leg={}
                px=q.ask if u["side"]==1 else q.bid
                if bracket_plan and u.get("quote") and (px-u["quote"])*u["side"]<=0 and fill_leg(leg,q,s,u["side"],bracket_plan["stop"],bracket_plan["target"],a["seal"],u["arm"]):
                    tracked["joint_specialist"]=routes["joint_specialist"]=leg
        for label,route in (("D",cfg["route"]),("E",cfg["joint"])):
            if invalid and route not in ("joint_specialist","switch"):
                route="switch"
            src=routes.get(route,{})
            if label in tracked:continue
            if src.get("status")!="filled":
                reasons[label]=[route,src.get("last_blocker") or src.get("reason") or "awaiting_sealed_trigger"];continue
            import copy
            leg=copy.deepcopy(src)
            leg["route"]=route
            if label=="E" and route!="switch" and cfg["rr"]!=1.6:
                p=leg["plan"];tick=s["trade_tick_size"];sg=p["side"]
                price=p["entry"]+sg*cfg["rr"]*abs(p["entry"]-p["stop"])
                p["target"]=(math.ceil if sg>0 else math.floor)(price/tick)*tick
            tracked[label]=leg
        db.execute("insert or ignore into entry_checks values(?,?,?,?,?)",(ident,at,"profit_capture",q.time_msc if q else None,encode(reasons)))
    leg=tracked.get("E")
    if not leg or not fresh or at>plan["horizon"] or not cfg["budget"]:return
    selected=cfg["source"] if cfg["joint"]=="joint_specialist" else None
    arm=(selected or plan["f"])["arm"]
    if leg.get("route")=="switch":arm=leg["reason"].removeprefix("authorized:")
    tf=int(arm.split("/")[-1][1:]);bar=at//(tf*M)*(tf*M)
    if bar<=leg["ms"] or bar==book.get("management_bar") or at-bar>90000:return
    from evolution23.lifecycle import profit_structure,profit_actions,thesis_decision
    raw=bars(plan["f"]["symbol"],mt.TIMEFRAME_M5,dt(bar-45*tf*M),dt(bar-1))
    if raw.empty:return
    w=resample(raw,tf)
    if len(w)<25 or w.index[-1]!=pd.Timestamp(bar,unit="ms",tz="UTC"):return
    p=leg["plan"];sg=p["side"];mark=q.bid if sg==1 else q.ask
    probe=plan["probe"]
    management_vol=plan["f"]["vol"]
    if arm!=plan["f"]["arm"]:
        source_id=(selected or book.get("switch_signal") or body.get("later_specialist") or plan.get("other") or {}).get("id")
        if not source_id and body.get("later_specialist"):source_id=arm+"/"+str(body["later_specialist"]["ms"])
        row=db.execute("select vote,features from signals where id=? and seal<?",(source_id,leg["ms"])).fetchone()
        probe=json.loads(row[0]).get("shadow_confirmations",{}) if row else {}
        if row:management_vol=json.loads(row[1])["vol"]
    level=probe.get("specialized",{}).get("retest_level")
    if level is None:level=probe.get("structure",{}).get("previous_close")
    if level is None:book["management_error"]="missing_entry_thesis";return
    st=profit_structure(w.assign(real_volume=0),sg,level,arm.split("/")[1]);qty=capture_lots(leg,s,cfg["budget"])
    u=dict(side=sg,size=s["trade_contract_size"],entry=p["entry"],fee=p["fee"],point=s["point"],tf=tf,entry_ms=leg["ms"],
        spread=q.ask-q.bid,vol_ratio=management_vol,tick=s["trade_tick_size"],step=s["volume_step"],
        minimum=s["volume_min"],guard=max(s["trade_tick_size"],s["trade_stops_level"]*s["point"]))
    vote=profit_actions(st,u,mark,p["stop"],qty*((mark-p["entry"])*sg*u["size"]-p["fee"]),qty,None)
    archived=mt.copy_ticks_range(plan["f"]["symbol"],dt(q.time_msc-1000),dt(q.time_msc+1),mt.COPY_TICKS_ALL)
    anchor=archived[archived["time_msc"]==q.time_msc] if archived is not None else []
    frame=db.execute("select data from market_frames where bound=? and seal<=?",(bar,at)).fetchone()
    snapshot=json.loads(frame[0]) if frame else {}
    market=dict(snapshot.get("instruments",{}).get(plan["f"]["symbol"],{}),breadth=snapshot.get("breadth"))
    th=thesis_decision(dict(level=level,family=arm.split("/")[1],original_sl=p["stop"]),w,st,market,{},u,mark,bar,
                       q.bid-float(anchor[-1]["bid"]) if len(anchor) else None,vote,None)
    action="EXIT" if th["actions"]["D"]=="EXIT" else vote["actions"]["E"]
    if action in ("MONITOR","HOLD") and th["deteriorating"]:action=th["actions"]["E"]
    book["votes"].append(dict(bar=bar,seal=now(),mark=mark,level=level,arm=arm,flags=st["flags"],
        thesis_state=("invalidated" if st["invalid"] and st["reversal"] else "failed_break" if "E" in st["flags"]
            else "exhaustion" if st["exhaustion"] else "structural_retest" if st["retest"] is not None
            else "persistent_pressure" if "H" in st["flags"] else "deceleration" if st["acceleration"]<0
            else "healthy_pullback" if "B" in st["flags"] else "intact"),
        action=action,base_action=vote["actions"]["E"],thesis=th,stop=vote["stop"],partial=vote["partial"],invalid=st["invalid"],
        reversal=st["reversal"],atr=st["atr"]))
    book["management_bar"]=bar

def managed_capture(leg,s,book,cfg,ticks,end,tf):
    """Replay only actions already sealed by the observer, using the E fill and its risk."""
    from evolution23.lifecycle import profit_step
    p=leg["plan"];qty=capture_lots(leg,s,cfg["budget"]);start=leg["ms"]
    anchor=ticks[ticks["time_msc"]==start]
    if not len(anchor) or not qty:return
    track=dict(terms=dict(side=p["side"],entry=p["entry"],size=s["trade_contract_size"],point=s["point"],
        tp=p["target"],fee=p["fee"],spread=leg["ask"]-leg["bid"],minimum=s["volume_min"],
        guard=max(s["trade_tick_size"],s["trade_stops_level"]*s["point"])),policies={})
    for key in ("A","protect","partial","trail","invalid","joint"):
        track["policies"][key]=dict(qty=qty,sl=p["stop"],cash=0.,cost=0.,mfe=0.,mae=0.,dd=0.)
    idx=0;decision=None;votes=book["votes"];side=p["side"]
    last=start;anchor_field="bid" if side==1 else "ask";offset=leg[anchor_field]-anchor[-1][anchor_field]
    for tick in ticks[ticks["time_msc"]>start]:
        t=int(tick["time_msc"]);mark=float(tick[anchor_field]+offset)
        if t-last>M or t<last or tick["ask"]<tick["bid"] or tick["bid"]<=0:return
        last=t
        while idx<len(votes) and votes[idx]["seal"]<t:
            v=votes[idx];idx+=1
            acts=dict(A="HOLD",protect="PROTECT" if v["stop"] is not None else "HOLD",
                partial="PARTIAL" if v.get("base_action",v["action"])=="PARTIAL" else "HOLD",
                trail="PROTECT" if v["stop"] is not None else "HOLD",
                invalid=v.get("thesis",{}).get("actions",{}).get("C","EXIT" if v["invalid"] and v["reversal"] else "HOLD"),joint=v["action"])
            decision=dict(seal=v["seal"],actions=acts,partial=v["partial"],stop=v["stop"])
            # Trail the closed-bar mark by one ATR, never moving the stop outward.
            tr=track["policies"]["trail"];candidate=v["mark"]-side*v["atr"]
            grid=s["trade_tick_size"];candidate=(math.floor if side==1 else math.ceil)(candidate/grid)*grid
            if (mark-tr["sl"])*side>0 and (candidate-p["entry"])*side>0 and (candidate-tr["sl"])*side>0 and (mark-candidate)*side>track["terms"]["guard"]:
                tr["sl"]=candidate
            acts["trail"]="HOLD"
        if profit_step(track,t,mark,decision,safety=t>=end):break
    if "end" not in track["policies"]["A"]:return
    finish=track["policies"]["A"]["end"]
    due=set(range((start//(tf*M)+1)*tf*M,finish-90000,tf*M))
    if due-{v["bar"] for v in votes} or book.get("management_error"):return
    return {name:dict(net_r=v["net"]/cfg["budget"],reason=v["reason"],end=v["end"],entered=True)
            for name,v in track["policies"].items() if "end" in v}

def capture_outcome(plan,body,s,ticks):
    cfg=plan["capture"];book=body.get("capture",{});tracked=book.get("legs",{})
    if not cfg["budget"] or not book:return
    base=body["legs"]["A"];pairs={}
    for name,leg in dict(A=base,B=tracked.get("fixed_price"),C=body["legs"]["B"],
                         D=tracked.get("D"),E=tracked.get("E"),context_price=tracked.get("context_price")).items():
        if leg is None or leg.get("status")!="filled":
            pairs[name]=dict(entered=False,net_r=0.,reason=(leg or {}).get("reason","no_admissible_entry"));continue
        lots=capture_lots(leg,s,cfg["budget"])
        if not lots:
            pairs[name]=dict(entered=False,net_r=0.,reason="minimum_volume");continue
        y=value(leg,ticks,s,plan["horizon"])
        if not y:book["ineligible"]="missing_quote_path_or_funding";return
        factor=lots*leg["plan"]["unit"]/cfg["budget"]
        pairs[name]=dict(entered=True,net_r=y["net_r"]*factor,cost_r=y["cost_r"]*factor,reason=y["reason"],end=y["end"],
            volume=lots,fill_ms=leg["ms"],entry=leg["plan"]["entry"],mfe_r=y["mfe_r"]*factor,mae_r=y["mae_r"]*factor)
    book["context_price_result"]=pairs.pop("context_price")
    if pairs["E"]["entered"]:
        arm=cfg["source"]["arm"] if cfg["joint"]=="joint_specialist" else plan["f"]["arm"]
        if tracked["E"].get("route")=="switch":arm=tracked["E"]["reason"].removeprefix("authorized:")
        management=managed_capture(tracked["E"],s,book,cfg,ticks,plan["horizon"],int(arm.split("/")[-1][1:]))
        if not management or abs(management["A"]["net_r"]-pairs["E"]["net_r"])>1e-7:
            book["ineligible"]="management_coverage_or_baseline_mismatch"
            book["entry_results"]=pairs;return
        book["management"]=management;pairs["F"]=management["joint"]
    else:pairs["F"]=dict(pairs["E"])
    for result in pairs.values():result["net_usd"]=result["net_r"]*cfg["budget"]
    book["results"]=pairs
    book["diagnosis"]=dict(route=cfg["route"],phase=cfg["phase"],target=cfg["label"],
        direction_basis="oriented_midpoint_at_common_endpoint",direction=None,
        price_increment_r=pairs["B"]["net_r"]-pairs["A"]["net_r"],
        wait_missed_gain=not pairs["B"]["entered"] and pairs["A"]["net_r"]>0,
        target_hit=pairs["A"]["reason"]=="TP",management_increment_r=pairs["F"]["net_r"]-pairs["E"]["net_r"],
        original_entry_window_invalidated=bool(body.get("invalidated")),
        observed_joint_thesis_invalidation=any(v.get("thesis_state")=="invalidated" for v in book["votes"]),
        causal_attribution="unestablished")
    endpoint=ticks[(ticks["time_msc"]>=plan["horizon"])&(ticks["time_msc"]<=plan["horizon"]+M)]
    anchor=ticks[ticks["time_msc"]==base["ms"]]
    if len(endpoint) and len(anchor):
        move=(endpoint[0]["bid"]+endpoint[0]["ask"]-anchor[-1]["bid"]-anchor[-1]["ask"])*base["plan"]["side"]
        book["diagnosis"]["direction"]=int(np.sign(move))
        diag=book["diagnosis"];diag["timing_evidence"]=(
            "delayed_price_converted_loss" if pairs["A"]["net_r"]<0<pairs["B"]["net_r"]
            else "waiting_missed_winner" if diag["wait_missed_gain"] else "no_paired_attribution")
        diag["direction_evidence"]="favorable_at_horizon" if move>0 else "adverse_at_horizon" if move<0 else "flat_at_horizon"
        diag["geometry_evidence"]="favorable_endpoint_after_stop" if move>0 and pairs["A"]["reason"]=="SL" else "unresolved"
        diag["wait_cost_r"]=pairs["A"]["net_r"]-pairs["B"]["net_r"]

def capture_summary(rows):
    results=[b["capture"]["results"] for b in rows if b.get("capture",{}).get("results")]
    out=[]
    for k in "ABCDEF":
        values=[r[k]["net_r"] for r in results];refs=[r["A"]["net_r"] for r in results]
        curve=np.cumsum([0.]+values);loss=-sum(min(v,0.) for v in values)
        entries=sum(r[k]["entered"] for r in results)
        out.append(dict(policy=k,episodes=len(results),entries=entries,fill_rate=entries/len(results) if results else None,
            net_usd=sum(r[k]["net_usd"] for r in results) if results else None,
            net_r=sum(values),expectancy_r=sum(values)/len(values) if values else None,
            pf=sum(max(0.,v) for v in values)/loss if loss else None,
            dd_signal_r=float(max(np.maximum.accumulate(curve)-curve)),increment_r=sum(values)-sum(refs),
            new_gains_r=sum(v for v,a in zip(values,refs) if a<=0<v),
            converted=sum(a<0<v for v,a in zip(values,refs)),
            amplified_r=sum(max(0.,v-a) for v,a in zip(values,refs) if a>0),
            sacrificed_r=sum(max(0.,max(0.,a)-max(0.,v)) for v,a in zip(values,refs))))
    return out

def timing_check(db,ident,body,plan,s,q,at):
    """Live confirmation and subsequent executable quotes use separate clocks."""
    first=body["legs"]["A"]
    ref=first["plan"]
    side=ref["side"]
    bar=(first["ms"]//(5*M)+1)*5*M
    if not bar<at<=min(bar+150000,plan["expires"]):
        return
    exp=body.setdefault("timing",dict(legs={k:dict(status="waiting") for k in WINDOWS}))
    signal_expiry=first["ms"]+5*M
    if "observation" not in exp:
        if (at>signal_expiry and "legacy" not in body) or body.get("invalidated"):
            exp["blocked"]="confirmation_unavailable_before_expiry"
            return
        obs=body.get("legacy")
        if obs is None:
            from evolution23.lifecycle import bars as closed_bars,context
            try:
                obs=dict(context(closed_bars(plan["f"]["symbol"],bar,bar),closed_bars("BTCUSD",bar,bar),bar,side),seal=now())
            except (ValueError,IndexError) as exc:
                exp["data_error"]=str(exc)
                return
        exp["observation"]=obs
        exp["signal_expiry"]=signal_expiry
    obs=exp["observation"]
    seal=obs["seal"]
    confirmed=bool(obs.get("bar_ms",bar)==bar and bar<=seal<=exp["signal_expiry"] and obs["intact"] and obs["favorable"])
    fresh=bool(q and seal<q.time_msc<=at and at-q.time_msc<=5000 and q.ask>=q.bid>0)
    native=body.get("native") or {}
    closed_context=bool(native and q and native["seal"]<q.time_msc and native["bar"]==at//(plan["f"]["minutes"]*M)*(plan["f"]["minutes"]*M))
    checks=dict(confirmed=confirmed,postseal_fresh_quote=fresh,current_native=closed_context,
                original_bracket_live=not bool(body.get("invalidated")),continuous=not bool(body.get("gap")))
    if fresh and confirmed:
        exp.setdefault("first_quote_ms",q.time_msc)
    measurements={}
    if fresh and closed_context:
        px=(q.ask if side==1 else q.bid)+side*s["point"]
        mark=q.bid if side==1 else q.ask
        inv=native.get("invalidation")
        obstacle=native.get("obstacle")
        spread=q.ask-q.bid
        risk=(px-ref["stop"])*side
        fee=px*FEE_RATE
        executable_obstacle=obstacle+(spread if side==-1 else 0.) if obstacle is not None else None
        room=min((executable_obstacle-px)*side,(ref["target"]-px)*side) if executable_obstacle is not None else None
        anchor_risk=(ref["entry"]-ref["stop"])*side
        checks.update(valid_structure=inv is not None and (mark-inv)*side>0 and not native["structure"]["failed_break"],
                      no_chase=(px-ref["entry"])*side<=0, positive_risk=risk>0,
                      sufficient_net_room=room is not None and room-fee-s["point"]>=plan.get("minimum_net_room_r",1.)*(risk+fee+2*s["point"]),
                      intact_confirmation_level=(mark-obs.get("support" if side==1 else "resistance",mark))*side>=0)
        if (inv is not None and not checks["valid_structure"]) or not checks["intact_confirmation_level"]:
            exp["invalidated"]=True
        measurements=dict(price=px,spread=spread,stop=ref["stop"],target=ref["target"],room=room,
                          spread_stop=spread/risk if risk>0 else None,original_risk=anchor_risk,
                          forecast_r=plan.get("expected_r"),spread_room=spread/room if room and room>0 else None,
                          entry_improvement_r=(ref["entry"]-px)*side*s["trade_contract_size"]/ref["unit"],
                          projected_exit_obstacle=executable_obstacle)
    admissible=fresh and closed_context and all(checks.values()) and not exp.get("invalidated")
    thesis_persists=closed_context and native["persistence"]>=.5 and native["structure"]["trend"]==side
    for k,window in zip(WINDOWS,[None,*plan.get("quote_windows_ms",[15000,30000,60000,120000])]):
        leg=exp["legs"][k]
        deadline=first["ms"]+5*M if window is None else min(seal+window,plan["expires"])
        leg["deadline"]=deadline
        if leg["status"]!="waiting":continue
        if k=="adaptive" and confirmed and fresh and closed_context and not thesis_persists:
            leg.update(status="thesis_expired",confirmed=True,reason="thesis_expired")
        elif at>deadline:
            leg.update(status="expired",confirmed=confirmed,reason=leg.get("last_blocker","window_expired"))
        elif admissible and (k!="adaptive" or thesis_persists):
            if fill_leg(leg,q,s,side,ref["stop"],ref["target"],seal,"prospective_confirmation"):
                leg.update(latency_ms=q.time_msc-seal,observed_ms=at)
            else:leg["last_blocker"]="contract_geometry"
        else:
            leg["last_blocker"]=next((key for key,valid in checks.items() if not valid),"thesis_invalidated")
        if leg["status"] in ("expired","thesis_expired"):
            f=plan["f"]
            episode=encode([f["symbol"],f["ms"] if "ms" in f else bar-5*M,side,f["minutes"]])
            db.execute("insert or ignore into rejection_links values(?,?,?,?,?,?,?,?)",
                ("window/"+k,ident,leg["reason"],episode,ident,f.get("market","crypto"),f.get("ms",bar-5*M),at))
    db.execute("insert or ignore into entry_checks values(?,?,?,?,?)",
               (ident,at,"timing",q.time_msc if q else None,encode(dict(checks=checks,measurements=measurements,
                invalidated=bool(exp.get("invalidated")),adaptive_persistence=bool(thesis_persists),
                states={k:v["status"] for k,v in exp["legs"].items()}))))

def poll_windows(db,specs,at):
    rows=db.execute("""select id,symbol,plan,body from entry_trials where state='active'
        and json_extract(plan,'$.version')>=2 and json_extract(body,'$.legs.A.ms') is not null
        and ? between (cast(json_extract(body,'$.legs.A.ms')/300000 as integer)+1)*300000
        and (cast(json_extract(body,'$.legs.A.ms')/300000 as integer)+1)*300000+150000""",(at,)).fetchall()
    active=False
    for ident,symbol,raw,stored in rows:
        if symbol not in specs:continue
        plan,body=json.loads(raw),json.loads(stored)
        timing=body.get("timing",{})
        if timing.get("blocked") or timing.get("legs") and all(v["status"]!="waiting" for v in timing["legs"].values()):continue
        active=True
        q=mt.symbol_info_tick(symbol)
        if q and 0<=at-q.time_msc<5000 and q.ask>=q.bid>0:
            ref=body["legs"]["A"]["plan"];side=ref["side"];mark=q.bid if side==1 else q.ask
            if min((mark-ref["stop"])*side,(ref["target"]-mark)*side)<=0:body["invalidated"]=True
        timing_check(db,ident,body,plan,specs[symbol],q,at)
        db.execute("update entry_trials set body=? where id=?",(encode(body),ident))
    return active

def advance(db,specs,at):
    for ident,sym,bound,seal,plan,body,_ in db.execute("select * from entry_trials where state='active'").fetchall():
        plan=json.loads(plan);body=json.loads(body);legs=body["legs"];s=specs.get(sym)
        if not s:continue
        f=plan["f"];side=int(f["side"]);tf=int(f["minutes"])*M
        q=mt.symbol_info_tick(sym)
        if at-body["last"]>M and body["last"]<plan["expires"]:body["gap"]=True
        body["last"]=at
        if at<=plan["expires"]:
            fresh=q and 0<=at-q.time_msc<30000 and q.ask>=q.bid>0
            if at-body.get("last_quote",seal)>M:body["gap"]=True
            if fresh:body["last_quote"]=q.time_msc
        if plan.get("version",1)>=2 and at<=plan["expires"]:
            db.execute("insert or ignore into entry_checks values(?,?,?,?,?)",(ident,at,"admission",
                q.time_msc if q else None,encode(dict(fresh=bool(fresh),original=legs["A"]["status"],
                invalidated=bool(body.get("invalidated")),native_seal=(body.get("native") or {}).get("seal"),
                gap=bool(body.get("gap")),post_native_quote=bool(q and body.get("native") and q.time_msc>body["native"]["seal"])))))
        if at<=plan["expires"] and q and 0<=at-q.time_msc<30000 and q.ask>=q.bid>0:
            if legs["A"]["status"]=="waiting":
                if at>bound+180000:body["gap"]=True
                elif q.time_msc>seal:
                    original=bracket(f,q.bid,q.ask,s,1)
                    if original:fill_leg(legs["A"],q,s,side,original["stop"],original["target"],seal,"original")
            if legs["A"]["status"]=="filled":
                ref=legs["A"]["plan"];px=q.ask if side==1 else q.bid;mark=q.bid if side==1 else q.ask
                if plan.get("level_test"):
                    level_tick(plan,body,q,s,at)
                if min((mark-ref["stop"])*side,(ref["target"]-mark)*side)<=0:body["invalidated"]=True
                context=body.get("native")
                close=at//tf*tf
                if close>=bound and at-close<90000 and (not context or context["bar"]<close):
                    raw=bars(sym,mt.TIMEFRAME_M5,dt(close-45*tf),dt(close-1))
                    row=db.execute("select data from market_frames where bound=? and seal<=?",(close,at)).fetchone()
                    frame=json.loads(row[0]).get("instruments",{}).get(sym,{}) if row else {}
                    obs=assess(raw,f,close,frame)
                    if obs and now()>=min(close+90000,plan["expires"]+1):
                        obs=None
                    if not obs:
                        old=body.get("missing_native_bar")
                        if old and old!=close:body["unrecovered_native_bar"]=old
                        body["missing_native_bar"]=close
                        if str(close) not in body.setdefault("native_diagnostics",{}):
                            expected=pd.date_range(end=dt(close-5*M),periods=17*int(f["minutes"])//5,freq="5min")
                            missing=expected if raw is None or raw.empty else expected.difference(raw.index)
                            stamps=[int(x.timestamp()*1000) for x in missing]
                            body["native_diagnostics"][str(close)]=dict(at=at,missing_m5=stamps,
                                reason=("current_native_incomplete" if any(ms>=close-tf for ms in stamps)
                                        else "lookback_discontinuous" if stamps else "insufficient_indicator_context"))
                    if obs:
                        if body.get("missing_native_bar")==close:body.pop("missing_native_bar")
                        # Freeze G geometry at the observation, before any hypothetical fill.
                        inv=obs["invalidation"];tick=s["trade_tick_size"]
                        if inv is not None:
                            sl=(math.floor if side==1 else math.ceil)((inv-side*(q.ask-q.bid))/tick)*tick
                            distance=side*(px-sl)
                            tp=(math.ceil if side==1 else math.floor)((px+side*1.6*distance)/tick)*tick
                            obs["geometry"]=[sl,tp] if distance>0 and obs["obstacle"] is not None and (obs["obstacle"]-tp)*side>=q.ask-q.bid else None
                        context=dict(obs,seal=now());body["native"]=context;body["events"].append(context)
                        if close>bound and obs["confirmed"] and obs["level"] is not None:
                            body.setdefault("retest",dict(level=obs["level"],seal=context["seal"]))
                if plan.get("version",1)>=2:
                    wait=body.setdefault("spread_wait",dict(status="waiting"))
                    initial=legs["A"]
                    cap=plan.get("spread_at_seal")
                    if wait["status"]=="waiting":
                        if cap is None:wait["status"]="unpriced"
                        elif initial["ask"]-initial["bid"]<=cap and initial["seal"]==seal:
                            body["spread_wait"]=dict(initial,reason="spread_within_sealed_reference")
                        elif body.get("invalidated") or at>initial["ms"]+30000:wait["status"]="expired"
                        elif context and q.time_msc>max(context["seal"],initial["ms"]) and q.ask-q.bid<=cap:
                            inv=context.get("invalidation");obstacle=context.get("obstacle")
                            room=(obstacle-px)*side if obstacle is not None else None
                            if (inv is not None and side*(mark-inv)>0 and not context["structure"]["failed_break"]
                                and side*(px+side*s["point"]-ref["entry"])<=0 and room is not None
                                and room>(px*FEE_RATE+2*s["point"]+q.ask-q.bid)):
                                fill_leg(wait,q,s,side,ref["stop"],ref["target"],max(context["seal"],initial["ms"]),"spread_normalized")
                alt=plan["other"]
                if alt is None and legs["F"]["status"]=="waiting":
                    other=body.get("later_specialist")
                    if other is None:
                        from evolution.demo_live import CRYPTO_PRIORITY
                        for arm,ms,features,vote,source_seal in db.execute("select arm,ms,features,vote,seal from signals where symbol=? and ms>? and ms<=? and seal<=? and reason='natural' order by ms desc,arm",(sym,bound,at,at)):
                            cand=json.loads(features);v=json.loads(vote)
                            if cand["strategy"]!=f["strategy"] and arm in CRYPTO_PRIORITY[sym] and at-ms<180000 and (v.get("expected_r") or 0)>0:
                                body["later_specialist"]=dict(arm=arm,ms=ms,side=cand["side"],dist=cand["dist"],seal=now(),source_seal=source_seal)
                                break
                    if other and at<other["ms"]+180000:
                        alt=other
                if alt and legs["F"]["status"]=="waiting" and at<alt.get("ms",bound)+180000:
                    p=bracket(alt,q.bid,q.ask,s,1)
                    if p:fill_leg(legs["F"],q,s,alt["side"],p["stop"],p["target"],alt.get("seal",seal),"authorized:"+alt["arm"])
                if not body.get("invalidated") and context and context["bar"]==close and q.time_msc>context["seal"]:
                    conf=context["confirmed"];later=context["bar"]>bound
                    if context["invalidation"] is not None and (mark-context["invalidation"])*side<=0:body["invalidated"]=True
                    if not body.get("invalidated"):
                        retest=body.get("retest",{})
                        touch=bool(retest and q.time_msc>retest["seal"] and abs(px-retest["level"])<=.1*context["atr"] and side*(px-retest["level"])>=0)
                        room=(context["obstacle"]-px)*side if context["obstacle"] is not None else None
                        target_space=room is not None and room>=abs(px-ref["stop"])*1.6+q.ask-q.bid
                        zone=plan["probe"]["specialized"].get("retest_level")
                        limit_touch=(zone is not None and abs(px-zone)<=.1*context["atr"] and side*(px-ref["entry"])<0 and
                            context["structure"]["trend"]==side and context["persistence"]>=.5 and not context["structure"]["failed_break"])
                        candidates=dict(D=touch and conf,E=target_space and (limit_touch or conf and (later or context["structure"]["break_side"]==side)),
                            G=later and conf and context["invalidation"] is not None and room is not None)
                        if plan.get("version",1)>=2:
                            db.execute("insert or ignore into entry_checks values(?,?,?,?,?)",(ident,at,"D_E_G",q.time_msc,
                                encode(dict(retest=retest,post_retest=bool(retest and q.time_msc>retest["seal"]),
                                    retest_distance=abs(px-retest["level"]) if retest else None,
                                    retest_correct_side=bool(retest and side*(px-retest["level"])>=0),
                                    tolerance=.1*context["atr"],touch=touch,confirmed=conf,later=later,room=room,target_space=target_space,
                                    structural_zone=zone,zone_near=zone is not None and abs(px-zone)<=.1*context["atr"],
                                    better_price=side*(px-ref["entry"])<0,trend=context["structure"]["trend"],
                                    persistence=context["persistence"],failed_break=context["structure"]["failed_break"],
                                    limit_touch=limit_touch,break_side=context["structure"]["break_side"],
                                    geometry=context.get("geometry"),bid=q.bid,ask=q.ask,original_stop=ref["stop"],
                                    native_seal=context["seal"],candidates=candidates))))
                        for k,permitted in candidates.items():
                            if not permitted or legs[k]["status"]!="waiting":continue
                            sl,tp=ref["stop"],ref["target"]
                            if k=="G":
                                if not context.get("geometry"):continue
                                sl,tp=context["geometry"]
                                dist=(px-sl)*side
                                if dist<=0 or dist>abs(ref["entry"]-ref["stop"]) or (tp-px)*side<=q.ask-q.bid:continue
                            fill_leg(legs[k],q,s,side,sl,tp,context["seal"],"structural_limit_zone" if k=="E" and limit_touch else k)
        if legs["A"]["status"]=="filled":
            first=legs["A"]["ms"];bar=(first//(5*M)+1)*5*M
            if bar<at<=first+5*M and not body.get("invalidated") and q and 0<=at-q.time_msc<30000 and q.ask>=q.bid>0:
                from evolution23.lifecycle import bars as closed_bars,context
                if "legacy" not in body:
                    try:
                        hist=closed_bars(sym,bar,bar);btc=closed_bars("BTCUSD",bar,bar)
                        body["legacy"]=dict(context(hist,btc,bar,side),seal=now())
                    except ValueError as exc:
                        body["confirmation_error"]=dict(at=at,bar=bar,reason=str(exc))
                obs=body.get("legacy",{});ref=legs["A"]["plan"];px=q.ask if side==1 else q.bid
                for k in "BC":
                    if legs[k]["status"]!="waiting" or not obs.get("intact"):continue
                    allow=obs["favorable"] if k=="B" else (obs["improving"] and obs["momentum_atr"]>0 and
                        side*(px-plan["probe"]["structure"]["previous_close"])>=0 and side*(px-ref["entry"])<=0)
                    if allow:fill_leg(legs[k],q,s,side,ref["stop"],ref["target"],obs["seal"],"confirmed_M5_"+k)
            if plan.get("version",1)>=2:
                timing_check(db,ident,body,plan,s,q,at)
            if plan.get("capture"):
                capture_tick(db,ident,plan,body,s,q,at)
        if plan.get("version",1)>=2 and at>plan["expires"] and not body.get("rejections_sealed"):
            for k in "BCDEFG":
                if legs[k]["status"]!="waiting":continue
                reason=("coverage_gap" if body.get("gap") or body.get("missing_native_bar") else
                        "invalidation" if body.get("invalidated") else
                        "confirmation_window" if k in "BC" else "retest_unfilled" if k=="D" else
                        "price_or_structure" if k=="E" else "no_alternative_fill" if k=="F" else "structural_geometry")
                db.execute("insert or ignore into rejection_links values(?,?,?,?,?,?,?,?)",
                    ("entry/"+k,ident,reason,encode([sym,bound,side,int(f["minutes"])]),ident,f.get("market","crypto"),bound,at))
            body["rejections_sealed"]=at
        state="active"
        if at>plan["horizon"]+M:
            state="excluded" if body.get("gap") or body.get("missing_native_bar") or body.get("unrecovered_native_bar") or legs["A"]["status"]!="filled" else "mature"
            level_book=body.get("level_test") or {}
            level_covered=(bool(level_book) and not body.get("gap") and not level_book.get("gap")
                and (level_book.get("ended") or level_book["last_bar"]>=plan["expires"]//(5*M)*(5*M)))
            if state=="mature" or level_covered:
                ticks=mt.copy_ticks_range(sym,dt(bound-1000),dt(plan["horizon"]+M),mt.COPY_TICKS_ALL)
                if ticks is None:continue
            if state=="mature":
                for leg in legs.values():
                    if leg["status"]=="filled":
                        y=value(leg,ticks,s,plan["horizon"])
                        if not y:state="excluded";leg["reason"]="quote_coverage_or_funding";break
                        leg["result"]=y
                    else:leg.update(status="no_entry",result=dict(net_r=0.,cost_r=0.))
                for leg in body.get("timing",{}).get("legs",{}).values():
                    if leg["status"]=="filled":
                        outcome=value(leg,ticks,s,plan["horizon"])
                        if outcome:
                            scale=leg["plan"]["unit"]/legs["A"]["plan"]["unit"]
                            volume=s.get("volume_min")
                            leg["result"]=dict(outcome,common_r=outcome["net_r"]*scale,
                                cost_usd_min=outcome["cost_r"]*leg["plan"]["unit"]*volume if volume else None,
                                cost_common_r=outcome["cost_r"]*scale)
                        else:leg["status"]="unpriced"
                    elif body["timing"].get("observation"):
                        leg.update(result=dict(common_r=0.,cost_common_r=0.,cost_usd_min=0.))
                        if leg["status"]=="waiting":leg["status"]="expired"
                if state=="mature" and plan.get("version",1)>=2:
                    price_legs=dict(immediate=legs["A"],retest=legs["D"],zone=legs["E"],
                        specialist=legs["F"],abstain=legs["H"],spread_wait=body.get("spread_wait",{}))
                    base=legs["A"]["plan"]["unit"];volume=s.get("volume_min")
                    result={}
                    for name,leg in price_legs.items():
                        y=leg.get("result")
                        if name=="spread_wait" and leg.get("status")=="filled":
                            y=value(leg,ticks,s,plan["horizon"])
                        if leg.get("status") in ("no_entry","expired"):y=dict(cost_r=0.,net_r=0.)
                        if y is None:continue
                        unit=leg.get("plan",{}).get("unit",base)
                        result[name]=dict(net_r=y["net_r"]*unit/base,cost_r=y["cost_r"]*unit/base,
                            equal_risk_r=y["net_r"],equal_risk_cost_r=y["cost_r"],
                            cost_usd_min=y["cost_r"]*unit*volume if volume else None,entered=leg["status"]=="filled")
                    body["price_results"]=result
                if state=="mature" and plan.get("capture"):
                    capture_outcome(plan,body,s,ticks)
            if level_covered:
                original=value(legs["A"],ticks,s,plan["horizon"])
                if original:
                    results={}
                    for name,leg in dict(immediate=legs["A"],**level_book["legs"]).items():
                        if leg["ms"]>=original["end"]:continue
                        result=original if name=="immediate" else value(leg,ticks,s,plan["horizon"])
                        if result is None:break
                        qty=capture_lots(leg,s,plan["capture"]["budget"])
                        results[name]=dict(lots=qty,net_usd=qty*leg["plan"]["unit"]*result["net_r"])
                    else:
                        for name in ("accept","retest"):
                            results.setdefault(name,dict(lots=0,net_usd=0.))
                        level_book["results"]=results
            body["mature_ms"]=at
            body["bound"]=bound
            if state=="mature":
                for k,leg in legs.items():
                    leg.setdefault("entry_reason",leg.get("reason","abstention" if k=="H" else
                        "invalidation" if body.get("invalidated") else "no_authorized_alternative" if k=="F" else "window_expired"))
                model=plan.get("trained")
                body["advisory_selection"]=model["policy"] if model and model["stage"]=="manual_review_only" else "A"
                body["advisory_net_r"]=legs[body["advisory_selection"]]["result"]["net_r"]
        db.execute("update entry_trials set body=?,state=? where id=?",(encode(body),state,ident))


def summary(rows):
    metrics=[]
    days=len({row["bound"]//86400000 for row in rows if "bound" in row})
    for k in POLICIES:
        values=[row["legs"][k]["result"]["net_r"] for row in rows]
        base=[row["legs"]["A"]["result"]["net_r"] for row in rows]
        costs=[row["legs"][k]["result"]["cost_r"] for row in rows]
        entries=sum(row["legs"][k]["status"]=="filled" for row in rows)
        curve=np.cumsum([0.]+values);loss=sum(-x for x in values if x<0)
        metrics.append(dict(policy=k,episodes=len(rows),entries=entries,coverage=entries/len(rows) if rows else None,
            entries_per_active_utc_day=entries/days if days else None,net_r=sum(values),increment_r=sum(values)-sum(base),cost_r=sum(costs),
            expectancy_per_episode=np.mean(values).item() if values else None,
            expectancy_per_entry=sum(values)/entries if entries else None,
            pf=sum(max(0,v) for v in values)/loss if loss else None,drawdown_r=float(max(np.maximum.accumulate(curve)-curve)),
            avoided_loss_r=sum(max(0,min(0,y)-min(0,x)) for x,y in zip(base,values)),
            forgone_gain_r=sum(max(0,max(0,x)-max(0,y)) for x,y in zip(base,values)),
            converted=sum(x<0<y for x,y in zip(base,values))))
    return metrics

def review(db,at):
    cohorts=defaultdict(list)
    for t,plan,body in db.execute("select bound,plan,body from entry_trials where state='mature' order by bound"):
        p=json.loads(plan);b=json.loads(body)
        if b["mature_ms"]<at:cohorts[p["scope"]].append((t,b))
    for scope,rows in cohorts.items():
        n=len(rows);old=db.execute("select max(n) from entry_reviews where scope=?",(scope,)).fetchone()[0]
        if n<60 or old and n-old<30:continue
        cut=rows[3*n//4][0]
        train=[b for t,b in rows if b["mature_ms"]<cut];test=[b for t,b in rows if t>=cut]
        if len(train)<25 or len(test)<10:continue
        score=summary(train)
        k=max((x for x in score if x["entries"]>=10),key=lambda x:x["net_r"],default=score[0])["policy"]
        held=next(x for x in summary(test) if x["policy"]==k)
        fit=dict(policy=k,cut=cut,train=len(train),holdout=held,
            stage="manual_review_only" if held["increment_r"]>0 and held["net_r"]>0 and held["entries"]>=5 else "collect",
            authorize_orders=False)
        db.execute("insert or ignore into entry_reviews values(?,?,?,?)",(scope,n,at,encode(fit)))
    capture_review(db,at)

def capture_samples(db,at):
    groups=defaultdict(list)
    for ident,seal,stored,data in db.execute("""select id,seal,plan,body from entry_trials where state='mature'
        and json_extract(body,'$.capture.results') is not null and json_extract(body,'$.mature_ms')<?""",(at,)):
        p=json.loads(stored);b=json.loads(data);cfg=p["capture"];r=b["capture"]["results"]
        base=r["A"];wait=r["B"];adaptive=b["capture"].get("context_price_result")
        group=(cfg["label"],p["f"]["strategy"],cfg["phase"],p["frame"]["regime"],p.get("version"),p.get("forecast_version"))
        groups[group].append(dict(seal=seal,end=b["mature_ms"],ticket=ident,scope=cfg["scope"],
            arm=p["f"]["arm"],group=group,forecast=0.,fill_probability=int(wait["entered"]),
            tp_by_horizon=int(base["reason"]=="TP") if base["entered"] else None,
            tp_among_resolved=int(base["reason"]=="TP") if base["reason"] in ("TP","SL") else None,
            context_fill_probability=int(adaptive["entered"]) if adaptive else None,
            context_wait_increment=adaptive["net_r"]-base["net_r"] if adaptive else None,
            missed_probability=int(not wait["entered"] and base["net_r"]>0),
            wait_increment=wait["net_r"]-base["net_r"],net=base["net_r"],
            outcomes=r,**{"increment_"+k:r[k]["net_r"]-base["net_r"] for k in "BCDEF"}))
    return groups

def capture_review(db,at):
    from evolution23.lifecycle import _shared_episodes,_shared_fit
    groups=capture_samples(db,at)
    for group,items in groups.items():
        blocks=_shared_episodes(items)
        for arm,scope in {(r["arm"],r["scope"]) for r in items}:
            own=[block for block in blocks if any(r["arm"]==arm for r in block)]
            n=len(own);old=db.execute("select max(n) from entry_reviews where scope=?",(scope,)).fetchone()[0]
            if n<60 or old and n-old<30:continue
            cut=own[n*3//4][0]["seal"];train=[b for b in blocks if max(r["end"] for r in b)<cut]
            held=[b for b in own if min(r["seal"] for r in b)>=cut]
            estimates={};validation={}
            for key in ("net","fill_probability","missed_probability","tp_by_horizon","tp_among_resolved",
                        "context_fill_probability","context_wait_increment","wait_increment",
                        *("increment_"+k for k in "BCDEF")):
                samples=[[dict(r,r=r[key]) for r in block if r[key] is not None] for block in train]
                local=[np.mean([r["r"] for r in block if r["arm"]==arm]) for block in samples if any(r["arm"]==arm for r in block)]
                obs=[np.mean([r[key] for r in block if r["arm"]==arm and r[key] is not None]) for block in held
                     if any(r["arm"]==arm and r[key] is not None for r in block)]
                if len(local)<25 or len(obs)<10:continue
                fit=_shared_fit(samples,arm,"group",group)
                estimate=float(np.mean(local));pooled=fit[1] if fit else None
                # Choose pooling on the tail of the training window, before the final evaluation.
                tuning_cut=own[n//2][0]["seal"]
                earlier=[block for block in samples if block and max(r["end"] for r in block)<tuning_cut]
                tuning=[np.mean([r["r"] for r in block if r["arm"]==arm]) for block in samples
                        if block and min(r["seal"] for r in block)>=tuning_cut and any(r["arm"]==arm for r in block)]
                pilot=_shared_fit(earlier,arm,"group",group) if pooled is not None and len(tuning)>=10 else None
                use_pool=(pilot is not None and np.mean((np.asarray(tuning)-pilot[1])**2)<np.mean((np.asarray(tuning)-pilot[0])**2))
                estimates[key]=pooled if use_pool else estimate
                validation[key]=dict(local_prediction=estimate,pooled_prediction=pooled,pooled_used=bool(use_pool),
                    held_blocks=len(obs),held_mean=float(np.mean(obs)))
            if "fill_probability" in estimates:
                # Choose the policy using only earlier episodes. Score its positive profits independently
                # from its avoided losses on the subsequent time blocks.
                winner=max("ABCDEF",key=lambda k:np.mean([np.mean([r["outcomes"][k]["net_r"] for r in b if r["arm"]==arm])
                    for b in train if any(r["arm"]==arm for r in b)]))
                economic=[]
                for block in held:
                    rows=[r["outcomes"] for r in block if r["arm"]==arm]
                    economic.append([np.mean([r[winner]["net_r"]-r["A"]["net_r"] for r in rows]),
                        np.mean([max(0,r[winner]["net_r"])-max(0,r["A"]["net_r"]) for r in rows]),
                        np.mean([r[winner]["net_r"] for r in rows]),any(r[winner]["entered"] for r in rows)])
                delta,gain,net,entered=np.array(economic).T
                lower=float(delta.mean()-2.4*delta.std(ddof=1)/math.sqrt(len(delta)))
                days=len({dt(r["seal"]).date() for b in held for r in b if r["arm"]==arm})
                request=bool(lower>0 and gain.mean()>0 and net.mean()>0 and entered.sum()>=5 and days>1)
                db.execute("insert or ignore into entry_reviews values(?,?,?,?)",(scope,n,at,encode(dict(
                    estimate=estimates,validation=validation,cut=cut,label=group[0],stage="consultative",authorize_orders=False,
                    challenger=scope+"/"+str(n),champion="A",selected_policy=winner,increment_lower_r=lower,
                    held_increment_r=float(delta.mean()),positive_profit_increment_r=float(gain.mean()),
                    holdout_days=days,request_owner_review=request))))

def capture_progress(db,at):
    from evolution23.lifecycle import _shared_episodes
    scopes={};groups=capture_samples(db,at)
    for items in groups.values():
        blocks=_shared_episodes(items)
        for scope in {r["scope"] for r in items}:
            scopes[scope]=sum(any(r["scope"]==scope for r in block) for block in blocks)
    counts=defaultdict(lambda:defaultdict(int))
    for scope,state,n in db.execute("""select json_extract(plan,'$.capture.scope'),
        case when json_extract(body,'$.mature_ms')>=? then 'active' else state end,count(*) from entry_trials
        where json_extract(plan,'$.capture') is not null and seal<? group by 1,2""",(at,at)):
        counts[scope][state]=n
    progress=[]
    for scope,states in counts.items():
        last=db.execute("select n,seal,fit from entry_reviews where scope=? and seal<? order by n desc limit 1",(scope,at)).fetchone()
        fit=json.loads(last[2]) if last else {}
        progress.append(dict(cohorte=scope,detectadas=sum(states.values()),abiertas=states["active"],maduras=states["mature"],
            excluidas=states["excluded"],bloques_independientes=scopes.get(scope,0),siguiente_revision=60 if not last else last[0]+30,
            ultimo_ajuste_ms=last[1] if last else None,campeon="A",aspirante=fit.get("challenger"),
            solicitud="Revisar y autorizar piloto" if fit.get("request_owner_review") else None))
    return progress or [dict(detectadas=0,abiertas=0,maduras=0,bloques_independientes=0,siguiente_revision=60,
        ultimo_ajuste_ms=None,campeon="A",aspirante=None,solicitud=None)]

def financing_plan(f,vote,spec,quote,stamp):
    """A contract-minimum reference only. Never ask the coordinator for an admission."""
    from evolution.bracket_pilot import funding_unit
    day=1440*M
    side="BUY" if f["side"]==1 else "SELL"
    volume=spec.volume_min
    # The existing valuation code uses 22 UTC as a rollover boundary.
    # symbol_info provides the convention and rate, not the precise next debit time.
    cutoff=(stamp+120*M)//day*day+1320*M
    reopen=(stamp//day+1)*day
    body=dict(symbol=f["symbol"],arm=f["arm"],side=side,volume=volume,volume_basis="contract_minimum",
        signal_ms=f["ms"],seal=stamp,contract_debit_time=None,reference_cutoff=cutoff,
        source="MT5 symbol_info",mode=spec.swap_mode,triple_day=spec.swap_rollover3days,
        rate=spec.swap_long if f["side"]==1 else spec.swap_short,
        reopens=reopen,signal_expiry=f["ms"]+3*M,comparison_minutes=60,expected_duration=None,
        current_usd=0.,wait_usd=0.,waiting="expired_before_reopening" if reopen>=f["ms"]+3*M else "check_at_reopening",
        expected_before=None,expected_after_one_debit=None,estimated_debit=None,expected_r=vote.get("expected_r"),
          decision="unknown",authority="hypothetical",pricing_version=2,leg=dict(status="waiting"),
          comparison_rules="funding_minlot_TIME60_v1")
    if not quote or not 0<=stamp-quote.time_msc<5000 or not quote.ask>=quote.bid>0:return body
    plan=bracket(f,quote.bid,quote.ask,spec._asdict(),1)
    if not plan:return body
    body.update(reference_entry=plan["entry"],risk_reference=volume*plan["unit"],frozen_bracket=plan)
    if vote.get("expected_r") is not None:
        body["expected_before"]=float(vote["expected_r"])*volume*plan["unit"]
    try:
        debit=funding_unit(mt,spec,side,plan["entry"])*volume
    except ValueError as exc:
        body["cost_error"]=str(exc)
        return body
    body.update(estimated_debit=debit,triple_debit=3*debit)
    if body["expected_before"] is not None:
        body["expected_after_one_debit"]=body["expected_before"]-debit
        body["decision"]="admit" if body["expected_before"]>3*debit else "decline"
    return body

def funding_comparison(record,f,vote,s,ticks,origin):
    """Paired contract-minimum references on one anchored book and one TIME60 deadline."""
    from types import SimpleNamespace
    from .pricing import target_plans
    first=record["leg"];p=first["plan"];sg=p["side"];start=first["ms"];end=start+60*M
    size=record["volume"];expiry=min(record["signal_expiry"],start+5*M)
    def result(leg):
        y=value(leg,ticks,s,end)
        if y is None:
            gross=value(leg,ticks,s,end,allow_reference_rollover=True)
            debit=record.get("estimated_debit")
            if gross and debit is not None:
                before=gross["net_r"]*leg["plan"]["unit"]*size
                return dict(state="unverified_rollover",net=None,end=gross["end"],entry_ms=leg["ms"],
                    modeled_one_debit_usd=before-debit,modeled_triple_debit_usd=before-3*debit)
            return dict(state="unpriced",net=None)
        return dict(state=y["reason"],net=y["net_r"]*leg["plan"]["unit"]*size,end=y["end"],entry_ms=leg["ms"])
    def skip(reason):return dict(state=reason,net=0.)
    refused=skip("abstain")
    original=result(first)
    cutoff=(record["signal_ms"]//(1440*M)*1440+1320)*M
    if start>cutoff:
        after=dict(original,basis="already_after_estimated_daily_debit")
    elif cutoff>=expiry:
        after=skip("signal_expired_before_reference_cutoff")
    else:
        after=dict(state="debit_time_unconfirmed",net=None)
    results=dict(original=original,abstain=refused,after_reference_debit=after)
    probe=vote.get("shadow_confirmations") or {}
    if probe.get("structure") and probe.get("specialized") is not None:
        sl,tp,state=target_plans(f,probe,p,first["bid"],first["ask"],s)["STRUCT_1.6R"]
        leg={}
        q=SimpleNamespace(bid=first["bid"],ask=first["ask"],time_msc=start)
        if state=="OPEN" and fill_leg(leg,q,s,sg,sl,tp,record["seal"],"structural") and leg["plan"]["unit"]<=p["unit"]+1e-8:
            results["structural"]=result(leg)
        else:results["structural"]=skip(state if state!="OPEN" else "geometry_or_risk")
    else:results["structural"]=dict(state="missing_sealed_structure",net=None)
    anchors=ticks[ticks["time_msc"]==start]
    wait=dict(state="missing_quote_coverage",net=None);previous=start
    if len(anchors):
        for row in ticks[ticks["time_msc"]>start]:
            t=int(row["time_msc"])
            if min(t,expiry)-previous>M:break
            if t>expiry:
                wait=skip("no_improvement_before_expiry");break
            previous=t
            bid=float(row["bid"]+first["bid"]-anchors[-1]["bid"])
            ask=float(row["ask"]+first["ask"]-anchors[-1]["ask"])
            if not ask>=bid>0:break
            mark=bid if sg==1 else ask
            if min((mark-p["stop"])*sg,(p["target"]-mark)*sg)<=0:
                wait=skip("original_bracket_ended_before_entry");break
            price=(ask if sg==1 else bid)+sg*s["point"]
            if (p["entry"]-price)*sg<.15*abs(p["entry"]-p["stop"]):continue
            leg={}
            if fill_leg(leg,SimpleNamespace(time_msc=t,bid=bid,ask=ask),s,sg,p["stop"],p["target"],start,"better_price"):
                wait=result(leg);break
    results["better_price"]=wait
    return dict(origin=origin,policies=results,volume=size,deadline=end,contract_debit_time=record.get("contract_debit_time"))

def financing_progress(db,start,stop):
    """Score only predeclared virtual alternatives with a priced same-episode baseline."""
    groups=defaultdict(list)
    for raw, in db.execute("""select json_extract(body,'$.comparison.policies') from financing_trials
            where json_extract(body,'$.comparison.origin')='prospective_virtual_anchored'
            and json_extract(body,'$.state_ms')>=? and json_extract(body,'$.state_ms')<?""",(start,stop)):
        policies=json.loads(raw);base=policies["original"]["net"]
        for policy,outcome in policies.items():groups[policy].append((base,outcome["net"]))
    result=[]
    for policy in ("original","after_reference_debit","better_price","structural","abstain"):
        data=groups[policy];pairs=[(x,y) for x,y in data if x is not None and y is not None]
        result.append(dict(politica=policy,pares=len(pairs),sin_valoracion=len(data)-len(pairs),
            neto_usd=sum(y for x,y in pairs) if pairs else None,
            incremental_usd=sum(y-x for x,y in pairs) if pairs else None,
            ganancias_sacrificadas_usd=sum(max(0,max(0,x)-max(0,y)) for x,y in pairs) if pairs else None))
    return result

def financing_follow(db,specs,at):
    from .pricing import session_ok
    for key,seal,state,raw in db.execute("select * from financing_trials where state in ('waiting','open') order by seal").fetchall():
        record=json.loads(raw);sym=record["symbol"];leg=record["leg"];s=specs.get(sym)
        if not s:continue
        if state=="waiting":
            if at>=record["signal_expiry"]:
                state="expired"
            else:
                q=mt.symbol_info_tick(sym)
                if record.get("pricing_version")==2:
                    evidence=dict(has_quote=q is not None,after_seal=bool(q and q.time_msc>seal),
                        before_observation=bool(q and q.time_msc<=at),fresh=bool(q and 0<=at-q.time_msc<5000),
                        valid_book=bool(q and q.ask>=q.bid>0),frozen_levels=bool(record.get("frozen_bracket")),
                        contract_debit_known=record.get("estimated_debit") is not None)
                    if q and record.get("frozen_bracket"):
                        p=record["frozen_bracket"];direction=1 if record.get("side","BUY")=="BUY" else -1
                        mark=q.bid if direction==1 else q.ask
                        evidence.update(bid=q.bid,ask=q.ask,stop=p["stop"],target=p["target"],
                            executable_room=(p["target"]-mark)*direction,stop_distance=(mark-p["stop"])*direction)
                    db.execute("insert or ignore into entry_checks values(?,?,?,?,?)",
                        (key,at,"funding_reference",q.time_msc if q else None,encode(evidence)))
                if not q or not seal<q.time_msc<=at or at-q.time_msc>=5000 or not q.ask>=q.bid>0:continue
                if record.get("pricing_version")==2 and not record.get("frozen_bracket"):continue
                f=json.loads(db.execute("select features from signals where id=?",(key,)).fetchone()[0])
                p=record.get("frozen_bracket") or bracket(f,q.bid,q.ask,s,1)
                if not p or not fill_leg(leg,q,s,f["side"],p["stop"],p["target"],seal,"funding_reference"):continue
                state="open"
                if record.get("pricing_version")==2:
                    from .observer import remember_quote
                    remember_quote(db,sym,"shadow_entry",key,dict(ms=q.time_msc,received_ms=at,bid=q.bid,ask=q.ask))
                    fill=leg["plan"]
                    for policy in ("REJECTED_TIME60","REJECTED_BRACKET"):
                        db.execute("""insert or ignore into smart_paths(id,arm,symbol,policy,side,entry_ms,entry,sl,tp,fee,
                            cursor,last_tick,state,initial_ms,initial_price,size,risk_unit,carry_daily)
                            values(?,?,?,?,?,?,?,?,?,?,?,?,'OPEN',?,?,?,?,?)""",
                            (key,record["arm"],sym,policy,f["side"],q.time_msc,fill["entry"],p["stop"],p["target"],
                             fill["fee"],q.time_msc,q.time_msc,q.time_msc,fill["entry"],s["trade_contract_size"],
                             fill["unit"],record["estimated_debit"]/record["volume"] if record["estimated_debit"] is not None else None))
                if session_ok(q.time_msc):record["waiting"]="fresh_at_reopening"
        elif at>leg["ms"]+61*M:
            end=leg["ms"]+60*M
            ticks=mt.copy_ticks_range(sym,dt(leg["ms"]-1000),dt(end+M),mt.COPY_TICKS_ALL)
            if ticks is None:continue
            if record.get("comparison_rules"):
                raw_f,raw_v=db.execute("select features,vote from signals where id=?",(key,)).fetchone()
                record["comparison"]=funding_comparison(record,json.loads(raw_f),json.loads(raw_v),s,ticks,
                    "prospective_virtual_anchored")
            result=value(leg,ticks,s,end)
            if result is None:
                state="unpriced"
                record["exclusion"]="tick_coverage_or_rollover_unknown"
            else:
                net=result["net_r"]*leg["plan"]["unit"]*record["volume"]
                record.update(outcome=result,hypothetical_usd=net,actual_duration_ms=result["end"]-leg["ms"],
                    economic_usd=net if record["decision"]=="admit" else 0. if record["decision"]=="decline" else None,
                    wait_usd=net if record["waiting"]=="fresh_at_reopening" else 0.)
                state="mature"
        else:continue
        record["state_ms"]=at
        db.execute("update financing_trials set state=?,body=? where id=?",(state,encode(record),key))

def link_rejections(db,at):
    """Index only newly observed decisions; reuse paths sealed by their original observer."""
    from .feed import ROOT,readonly
    epoch=db.execute("select at from rejection_epochs where name='coverage'").fetchone()[0]
    cursor=db.execute("select at from rejection_epochs where name='demo_cursor'").fetchone()
    def link(source,key,reason,signal_id,symbol,bound,side,tf,market,seal):
        episode=encode([symbol,int(bound),int(side),int(tf)]) if side in (-1,1) and tf else None
        db.execute("insert or ignore into rejection_links values(?,?,?,?,?,?,?,?)",
                   (source,key,reason,episode,signal_id,market,bound,seal))
    for r in db.execute("""select s.id,s.symbol,s.ms,s.market,s.features,s.seal,s.reason from signals s
            where s.seal>=? and s.state in ('EXPIRED','REJECTED') and not exists
            (select 1 from rejection_links l where l.source='observer' and l.key=s.id and l.reason=s.reason)""",(epoch,)):
        key,symbol,bound,market,raw,seal,reason=r
        f=json.loads(raw)
        link("observer",key,reason,key,symbol,bound,f.get("side"),f.get("minutes"),market,seal)
    for key,book,reason,symbol,bound,market,raw,seal in db.execute("""select s.id,h.book,h.reason,s.symbol,s.ms,s.market,s.features,s.seal
            from holdings h join signals s using(id) where h.state='REJECTED' and s.seal>=? and not exists
            (select 1 from rejection_links l where l.source='virtual/'||h.book and l.key=s.id and l.reason=h.reason)""",(epoch,)):
        f=json.loads(raw)
        link("virtual/"+book,key,reason,key,symbol,bound,f.get("side"),f.get("minutes"),market,seal)
    with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem:
        # Use durable insertion order. An MT5 decision can commit after its decision_ms.
        rows=mem.execute("""select rowid,id,symbol,reason,ticket,features,decision_ms from opportunities
                where rowid>? and origin='demo' and decision='rejected' and decision_ms>=? order by rowid""",
                (cursor[0] if cursor else 0,epoch)).fetchall()
    for idx,key,symbol,reason,raw_ticket,raw_features,seal in rows:
        t=json.loads(raw_ticket or "{}");f=json.loads(raw_features or "{}")
        sid=t.get("source_id")
        source=db.execute("select symbol,ms,features,market from signals where id=? and seal<=?",(sid,seal)).fetchone()
        if source:
            symbol,bound,raw,market=source
            f=json.loads(raw)
        else:
            sid=None
            bound=t.get("signal_ms") or f.get("time") or seal
            market=f.get("market","traditional")
        link("demo_rejection",key,t.get("reason") or reason or "unspecified",sid,symbol,bound,f.get("side"),f.get("minutes"),market,seal)
    if rows:
        db.execute("insert or replace into rejection_epochs values('demo_cursor',?)",(rows[-1][0],))

def event_flags(previous,mark,side,atr,position,level,bar,alternate):
    """Cheap edge detection. A change of quote alone never authorizes a virtual exit."""
    flags=[]
    if bar>previous.get("bar",0):flags.append("native_close")
    if alternate and alternate!=previous.get("alternate"):flags.append("opposing_specialist")
    last=previous.get("mark",mark)
    if level and (last>=level)!=(mark>=level):flags.append("level_cross")
    if atr and atr>0:
        move=side*(mark-last)/atr
        if abs(move)>=.35:flags.append("momentum_shift")
        if move<-.15 and move-previous.get("move",0)<-.35:flags.append("adverse_acceleration")
        if abs(move)>=1:flags.append("range_shock")
        if previous.get("peak",0)>0 and move<-.2:flags.append("profit_drawdown")
        for name,px in (("near_sl",position.sl),("near_tp",position.tp)):
            if px and abs(mark-px)<.4*atr and abs(last-px)>=.4*atr:flags.append(name)
    return flags

def inspect_event(db,position,tr,previous,sample,alternate):
    from evolution23.lifecycle import profit_structure,thesis_decision,dump
    u=tr["terms"];side=u["side"];sym=position.symbol;tf=u["tf"];th=tr.get("thesis")
    start=time.perf_counter_ns()
    q=mt.symbol_info_tick(sym);received=now()
    if not q or not 0<=received-q.time_msc<5000 or not q.ask>=q.bid>0:return
    mark=q.bid if side==1 else q.ask
    bar=received//(tf*M)*(tf*M)
    if q.time_msc<bar:return
    if q.time_msc<previous.get("quote_ms",0) or received<previous.get("received",0):return
    tick_ms=(time.perf_counter_ns()-start)/1e6
    ticket=position.ticket
    if q.time_msc>previous.get("quote_ms",0):
        pending=db.execute("""select event_id,seal,body from reaction_events where ticket=?
            and first_quote is null and seal<? and seal>=?""",(ticket,q.time_msc,q.time_msc-M)).fetchall()
        if pending:
            lo=min(item[1] for item in pending)
            ticks=mt.copy_ticks_range(sym,dt(lo-1000),dt(q.time_msc+1000),mt.COPY_TICKS_ALL)
            for event_id,stamp,body in pending:
                record=json.loads(body)
                if ticks is not None:
                    valid=ticks[(ticks["time_msc"]>stamp)&(ticks["time_msc"]<=q.time_msc)&
                        (ticks["bid"]>0)&(ticks["ask"]>=ticks["bid"])]
                    if len(valid):record["next_archive_ms"]=int(valid["time_msc"].min())
                record["post_received"]=received
                db.execute("update reaction_events set first_quote=?,body=? where ticket=? and event_id=? and first_quote is null",
                    (q.time_msc,dump(record),ticket,event_id))
    atr=previous.get("atr")
    flags=event_flags(previous,mark,side,atr,position,previous.get("mapped"),bar,alternate)
    adaptive=sample>previous.get("sample",0)
    if adaptive:flags.append("adaptive_sample")
    changed=q.time_msc>previous.get("quote_ms",0)
    if not changed and not adaptive and "native_close" not in flags and "opposing_specialist" not in flags:return
    move=side*(mark-previous.get("mark",mark))/atr if atr else 0.
    if changed and previous.get("received") and received-previous["received"]>M:flags.append("coverage_gap")
    state=dict(previous,mark=mark,move=move,quote_ms=q.time_msc,received=received,
        peak=max(previous.get("peak",0.),position.profit),symbol=sym)
    if not flags or (not adaptive and "native_close" not in flags and "opposing_specialist" not in flags
                     and received-previous.get("seal",0)<2000):
        db.execute("insert or replace into reaction_state values(?,?)",(ticket,dump(state)))
        return
    cpu=time.process_time_ns()
    detected=now();begin=time.perf_counter_ns()
    native=bar>previous.get("bar",0)
    if native:
        code=getattr(mt,"TIMEFRAME_H1" if tf==60 else "TIMEFRAME_M"+str(tf))
        raw=mt.copy_rates_range(sym,code,dt(bar-40*tf*M),dt(bar-1))
        if raw is None or len(raw)<22 or int(raw[-1]["time"])*1000+tf*M!=bar:return
        available=now()
        if not np.all(np.diff(raw["time"][-17:])==tf*60):return
        b=pd.DataFrame(raw)
        ref=tr.get("level") or u["entry"]
        st=profit_structure(b,side,ref,u["family"])
        state.update(bar=bar,available=available,atr=st["atr"],closed=st,closes=b.close.tail(3).tolist())
    else:
        st=state["closed"];available=state["available"]
    frame=db.execute("select data from market_frames where bound<=? and seal<=? and bound>=? order by bound desc limit 1",
        (received,received,received-5*M)).fetchone()
    context={}
    if frame:
        data=json.loads(frame[0])
        if sym in data["instruments"]:context=dict(data["instruments"][sym],breadth=data.get("breadth"))
    if th and th["family"]=="relative_strength":
        if native:
            btc=mt.copy_rates_range("BTCUSD",code,dt(bar-13*tf*M),dt(bar-1))
            state["relative"]=None
            if btc is not None and len(btc)==13 and np.array_equal(btc["time"],b.time.to_numpy()[-13:]):
                state["relative"]=float(b.close.iloc[-1]/b.close.iloc[-13]-btc["close"][-1]/btc["close"][0])
        context["relative_native_12"]=state.get("relative")
    probe_start=time.perf_counter_ns()
    archive=mt.copy_ticks_range(sym,dt(q.time_msc-1000),dt(q.time_msc+1000),mt.COPY_TICKS_ALL)
    matches=archive[archive["time_msc"]==q.time_msc] if archive is not None else []
    offset=q.bid-float(matches[-1]["bid"]) if len(matches) else None
    mt_ms=(time.perf_counter_ns()-probe_start)/1e6
    analysis=now();model_start=time.perf_counter_ns()
    if th:
        ev=thesis_decision(th,pd.DataFrame({"close":state["closes"]}),st,context,None,
            dict(u,spread=q.ask-q.bid),mark,bar,offset,dict(actions={"B":"HOLD"},partial=0,stop=None),None)
        state["mapped"]=ev["executable_level"]
    else:
        ev=dict(state="pre_rollout",actions=dict(C="HOLD",D="HOLD"))
    state["status"]=ev["state"]
    if st["reversal"]:flags.append("structural_reversal")
    if st["adverse_expansion"]:flags.append("volatility_expansion")
    if ev["state"] in ("confirmed_invalidation","thesis_invalid"):flags.append("invalidated")
    if previous.get("crossed") and native and state.get("mapped") and (mark-state["mapped"])*side>0:
        flags.append("false_break_reclaimed")
    state["crossed"]=bool("level_cross" in flags or (not native and previous.get("crossed")))
    if native and st["retest"] is not None:flags.append("healthy_retest")
    if native and abs(st["momentum"]-previous.get("closed",{}).get("momentum",st["momentum"]))>=.5:
        flags.append("momentum_shift_close")
    if native and st["acceleration"]<-.5:flags.append("adverse_acceleration_close")
    if not native and not ev.get("deteriorating"):flags.append("intrabar_unconfirmed")
    decision=ev["actions"]["C"] if bar>u["entry_ms"] else "HOLD"
    # Only the closed-bar thesis can invalidate. A quote crossing alone is diagnostic.
    actions={}
    if adaptive:actions["B"]=decision
    if native or any(x not in ("adaptive_sample","intrabar_unconfirmed","invalidated","structural_reversal",
                               "volatility_expansion") for x in flags):
        actions.update(C=decision,D=ev["actions"]["D"])
    finish=now();model_ms=(time.perf_counter_ns()-model_start)/1e6
    if not mt.positions_get(ticket=ticket):return
    seal=now()
    if seal-q.time_msc>=5000 or seal<received or seal//(tf*M)!=bar//(tf*M):return
    state.update(seal=seal,sample=sample,alternate=alternate)
    event=bar if native else q.time_msc
    ident=f"bar/{bar}" if native else f"tick/{q.time_msc}/{sample if adaptive else 0}"
    row=dict(symbol=sym,arm=u["arm"],entry_ms=u["entry_ms"],initial=not previous,type="closed_bar" if native else "intrabar",
        event=event,quote_ms=q.time_msc,received=received,bar=bar,available=available,detected=detected,
        analysis=analysis,finish=finish,seal=seal,flags=flags,decisions=actions,thesis=ev,
        bid=q.bid,ask=q.ask,alternate=alternate,authority="consultative",timing=dict(tick_ms=tick_ms,
        archive_ms=mt_ms,analysis_ms=model_ms,processing_ms=(time.perf_counter_ns()-begin)/1e6,
        cpu_ms=(time.process_time_ns()-cpu)/1e6,bar_query_ms=(available-detected) if native else None))
    write=time.perf_counter_ns()
    inserted=db.execute("insert or ignore into reaction_events values(?,?,?,?,null)",(ticket,ident,seal,dump(row)))
    if inserted.rowcount:
        row["timing"]["sqlite_insert_ms"]=(time.perf_counter_ns()-write)/1e6
        db.execute("update reaction_events set body=? where ticket=? and event_id=?",(dump(row),ticket,ident))
    db.execute("insert or replace into reaction_state values(?,?)",(ticket,dump(state)))

def first_close_quote(db,life,positions,at):
    recent=life.execute("""select ticket,min(sealed) from decisions where origin='live_advisory'
        and json_extract(payload,'$.advice')='CLOSE' group by ticket having min(sealed) between ? and ?""",
        (at-15000,at)).fetchall()
    for ticket,seal in recent:
        ident=str(ticket)
        if db.execute("select 1 from entry_checks where id=? and at=? and stage='first_close_direct'",(ident,seal)).fetchone():continue
        deals=mt.history_deals_get(ticket=ticket)
        pos=positions.get(deals[0].position_id) if deals else None
        if not pos:continue
        q=mt.symbol_info_tick(pos.symbol);received=now()
        if not q or not seal<q.time_msc<=received<=seal+15000 or received-q.time_msc>5000 or not q.ask>=q.bid>0:continue
        with db:
            db.execute("insert or ignore into entry_checks values(?,?,?,?,?)",
                (ident,seal,"first_close_direct",q.time_msc,encode(dict(received=received,bid=q.bid,ask=q.ask,
                 position=pos.ticket,symbol=pos.symbol,volume=pos.volume,swap=pos.swap))))

def react(db):
    from evolution23.lifecycle import PATH
    from evolution22.status import readonly
    from evolution import demo
    positions={p.ticket:p for p in (mt.positions_get() or ()) if p.magic==demo.MAGIC and p.sl and p.tp}
    if not positions:return False
    with closing(readonly(PATH)) as life:
        first_close_quote(db,life,positions,now())
        for deal,body in life.execute("select ticket,body from profit_tracks where state='OPEN'"):
            row=life.execute("select json_extract(body,'$.position') from profit_votes where ticket=? order by seal desc limit 1",(deal,)).fetchone()
            if not row or row[0] not in positions:continue
            pos=positions[row[0]];tr=json.loads(body)
            old=db.execute("select body from reaction_state where ticket=?",(pos.ticket,)).fetchone()
            previous=json.loads(old[0]) if old else {}
            sample=db.execute("select max(ts) from position_sampling where ticket=?",(pos.ticket,)).fetchone()[0] or 0
            alt=db.execute("""select id from signals where symbol=? and ms>? and seal<=?
                and json_extract(features,'$.side')=? order by ms desc,id limit 1""",
                (pos.symbol,max(tr["terms"]["entry_ms"],now()-5*M),now(),-tr["terms"]["side"])).fetchone()
            with db:inspect_event(db,pos,tr,previous,sample,alt[0] if alt else None)
    return True

def watch(db,at):
    from evolution import demo
    for p in mt.positions_get() or ():
        if p.symbol not in CRYPTOS or p.magic!=demo.MAGIC:continue
        old=db.execute("select ts,body from position_sampling where ticket=? order by ts desc limit 1",(p.ticket,)).fetchone()
        if old and at-old[0]<10000:continue
        q=mt.symbol_info_tick(p.symbol)
        if not q or not 0<=at-q.time_msc<30000 or not q.ask>=q.bid>0:continue
        side=1 if p.type==mt.POSITION_TYPE_BUY else -1
        mark=q.bid if side==1 else q.ask
        obs=db.execute("select data from market_frames where bound<=? and seal<=? order by bound desc limit 1",(at,at)).fetchone()
        phase=json.loads(obs[0])["instruments"][p.symbol] if obs else {}
        phase_metrics=phase.get("phase_metrics",{});atr=phase_metrics.get("atr")
        last=json.loads(old[1]) if old else {}
        baseline=not old or at-last["baseline_ms"]>=60000
        flags=[]
        if atr and min(abs(mark-x) for x in (p.sl,p.tp,phase_metrics.get("support") or p.sl,phase_metrics.get("resistance") or p.tp))<atr*.4:flags.append("near_level")
        if phase.get("regime")=="expansion":flags.append("expansion")
        if side*phase_metrics.get("acceleration_atr",0)<-.5:flags.append("adverse_acceleration")
        if atr and side*(mark-last.get("mark",mark))<-.25*atr:flags.append("adverse_move")
        # Once the price moves, compare quote direction with the last persisted move.
        move=side*(mark-last.get("mark",mark))
        if atr and move<-.1*atr and last.get("signed_move",0)>0:flags.append("pressure_proxy_reversed")
        if baseline or flags:
            db.execute("insert or ignore into position_sampling values(?,?,?)",(p.ticket,at,encode(dict(mark=mark,signed_move=move,
                baseline_ms=at if baseline else last["baseline_ms"],baseline=baseline,reasons=flags,
                quote_ms=q.time_msc,net_float=p.profit+p.swap,symbol=p.symbol,authority="measurement_only"))))
