"""Executable bracket pricing for USD-settled contracts; positive carry never assumed."""
from math import ceil,floor
import numpy as np
from .feed import DAY,FEE_RATE

def prices(b,a,stress,side,entry):
    mid=(a+b)*.5
    return mid+(1 if entry else -1)*side*(a-b)*.5*stress

def bracket(r,b,a,s,k):
    side=int(r["side"]);tick=s["trade_tick_size"];p=s["point"]
    entry=prices(b,a,k,side,True)+side*k*p
    dist=r["dist"];stop=(floor if side==1 else ceil)((entry-side*dist)/tick)*tick
    target=(ceil if side==1 else floor)((entry+side*1.6*abs(entry-stop))/tick)*tick
    size=s["trade_contract_size"];fee=entry*size*FEE_RATE*k
    reserve=(abs(entry-stop)+2*p*k)*size+fee
    mark=prices(b,a,k,side,False)
    if min(side*(mark-stop),side*(target-mark))<max(tick,s["trade_stops_level"]*p):return None
    return dict(entry=float(entry),stop=stop,target=target,unit=reserve,fee=fee,mid=(b+a)*.5,side=side)

def settlement(plan,x,b,a,expiry,s,k):
    side=plan["side"];marks=prices(b,a,k,side,False)
    hits=np.flatnonzero(((marks-plan["stop"])*side<=0)|((marks-plan["target"])*side>=0)|(x>=expiry))
    if not len(hits):return None
    i=hits[0];reason="SL" if (marks[i]-plan["stop"])*side<=0 else "TP" if (marks[i]-plan["target"])*side>=0 else "TIME"
    px=marks[i]-side*s["point"]*k*{"SL":2,"TP":0,"TIME":1}[reason];size=s["trade_contract_size"]
    net=(px-plan["entry"])*side*size-plan["fee"]
    gross=((a[i]+b[i])*.5-plan["mid"])*size*side
    return dict(end=int(x[i]),net=float(net),cost=float(gross-net),reason=reason,px=float(px),
        adverse=float(min(0,np.min((marks[:i+1]-plan["entry"])*side*size-plan["fee"]),net)),
        favorable=float(max(0,np.max((marks[:i+1]-plan["entry"])*side*size-plan["fee"]),net)))

def session_ok(ms):
    # Flat before common financing windows; no carry estimate for missing rollover history.
    return ms%DAY<19*3600000


def target_plans(f,probe,original,bid,ask,spec):
    """Freeze all alternatives at the first eligible quote, per unit of volume."""
    side=int(f["side"]);entry=original["entry"];st=probe["structure"]
    tick=spec["trade_tick_size"];guard=max(tick,spec["point"]*spec["trade_stops_level"])
    mark=bid if side==1 else ask
    original_pair=(original["stop"],original["target"],"OPEN")
    plans={"ORIGINAL":original_pair}
    pivot=st.get("pivot_low" if side==1 else "pivot_high")
    if pivot is None:pivot=st["support" if side==1 else "resistance"]
    family=f["strategy"]
    if family in ("expansion","breakout") and st.get("break_side")==side:
        pivot=st["resistance" if side==1 else "support"]
    if family=="mean_reversion":pivot=st["support" if side==1 else "resistance"]
    # Use the pre-seal volatility ratio only for the structural invalidation buffer.
    buffer=max(ask-bid,.1*f["atr"]*max(1.,min(2.,f.get("vol",1.))),tick)
    stop=(floor if side==1 else ceil)((pivot-side*buffer)/tick)*tick
    distance=side*(entry-stop)
    levels=[*st.get("prior_levels",[]),st["resistance" if side==1 else "support"]]
    if f["strategy"]=="mean_reversion":
        equilibrium=probe["specialized"].get("equilibrium")
        if equilibrium is not None:levels.append(equilibrium)
    ahead=[side*(level-entry) for level in levels if side*(level-entry)>0]
    room=min(ahead) if ahead else 0
    for rr in (1.6,2.,2.5,3.):
        target=(ceil if side==1 else floor)((entry+side*rr*distance)/tick)*tick
        state="OPEN"
        if distance<=0 or side*(mark-stop)<guard or distance>abs(entry-original["stop"])+tick/100:
            state="infeasible_structural_stop"
        elif side*(target-mark)<guard or side*(target-entry)+buffer>room:
            state="insufficient_structural_room"
        elif side*(target-entry)*spec["trade_contract_size"]<=original["fee"]+2*spec["point"]*spec["trade_contract_size"]:
            state="insufficient_net_reward"
        plans[f"STRUCT_{rr:g}R"]=(stop,target,state)
    return plans


def mark_target(row,ticks,to,spec,excursion=None):
    """Resolve only from observed consecutive quotes; carry at rollover is unknown."""
    last=row["last_tick"];end=row["cursor"]
    ticks=ticks[(ticks["time_msc"]>end)&(ticks["time_msc"]<=to)&(ticks["bid"]>0)&(ticks["ask"]>=ticks["bid"])]
    ticks=np.sort(ticks,order="time_msc") if len(ticks)>1 and np.any(np.diff(ticks["time_msc"])<0) else ticks
    side=row["side"];marks=ticks["bid" if side==1 else "ask"]
    policy=row["policy"] if "policy" in row.keys() else ""
    horizon=policy.startswith(("JT_DIR","JT_CONT"))
    if horizon:
        minutes=int(policy.removeprefix("JT_DIR").removeprefix("JT_CONT"))
        hits=np.flatnonzero(ticks["time_msc"]>=row["entry_ms"]+minutes*60000)
    else:
        timed=ticks["time_msc"]>=row["entry_ms"]+3600000 if policy in ("TIME60","REJECTED_TIME60") else False
        hits=np.flatnonzero(((marks-row["sl"])*side<=0)|((marks-row["tp"])*side>=0)|timed)
    i=int(hits[0]) if len(hits) else len(ticks)-1
    times=ticks["time_msc"][:i+1];finish=int(times[-1]) if len(times) else last
    gaps=np.diff(np.r_[last,times,finish if len(hits) else to])
    if gaps.max()>60000:return to,finish,"tick_gap",None,None
    if excursion is not None and len(times):
        signed=(marks[:i+1]-row["entry"])*side*spec["trade_contract_size"]
        peaks=np.maximum.accumulate(np.r_[excursion["mfe"],signed])[1:]
        excursion["retracement"]=max(excursion["retracement"],float(np.max(peaks-signed)))
        excursion["mfe"]=max(excursion["mfe"],float(np.max(signed)))
        excursion["mae"]=min(excursion["mae"],float(np.min(signed)))
    if not len(hits):return to,finish,"OPEN",None,None
    sl=(marks[i]-row["sl"])*side<=0
    tp=(marks[i]-row["tp"])*side>=0
    reason="HORIZON" if horizon else "SL" if sl else "TP" if tp else "TIME60"
    px=float(marks[i])-side*spec["point"]*(2 if reason=="SL" else 0 if reason=="TP" else 1)
    rolled=(row["entry_ms"]+7200000)//DAY!=(finish+7200000)//DAY
    gross_less_fee=(px-row["entry"])*side*spec["trade_contract_size"]-row["fee"]
    net=None if rolled else gross_less_fee
    if rolled and policy.startswith("JT_") and row["carry_daily"] is not None:
        nights=(finish+7200000)//DAY-(row["entry_ms"]+7200000)//DAY
        net=gross_less_fee-3*nights*row["carry_daily"]
    return finish,finish,reason,finish,net
