"""Counterfactual exit policies, specified before the trajectory, priced on later executable ticks."""
import numpy as np
from .pricing import prices

POLICIES=('HOLD','EARLY15','TIME30','PROTECT','TRAIL','INVALIDATE','HALF')
def alternatives(p,t,b,a,entry_ms,ref,s,k):
    # Underlying reference exit has priority on the same tick. Never widen the initial stop.
    side=p["side"];entry=p['entry'];risk=abs(entry-p['stop'])
    valid=(t>entry_ms)&(t<ref['end']);tt=t[valid];bid=b[valid];ask=a[valid];marks=prices(bid,ask,k,side,False)
    signed=side*(marks-entry);size=s['trade_contract_size'];step=s['trade_tick_size']
    result={name:dict(end=int(ref['end']),net=float(ref['net']),cost=float(ref['cost'])) for name in POLICIES}
    if not len(tt):return result
    peak=np.maximum.accumulate(signed);prior=np.r_[0.,peak[:-1]]
    dist=max(s['point']*s['trade_stops_level'],step)
    trail=np.floor((prior-max(.6*risk,dist))/step)*step
    # Invalidation observes a completed five-minute bucket, then closes on the next timestamp.
    bucket=tt//300000;starts=np.flatnonzero(np.diff(bucket)!=0)+1
    invalid=np.zeros(len(tt),dtype=bool)
    invalid[starts]=signed[starts-1]<-.5*risk
    checks=dict(EARLY15=tt>=entry_ms+900000,TIME30=tt>=entry_ms+1800000,
        PROTECT=(prior>=max(.75*risk,dist))&(signed<=0),
        TRAIL=(prior>=risk)&(signed<=trail),INVALIDATE=invalid,HALF=prior>=risk)
    for name,mask in checks.items():
        matches=np.flatnonzero(mask)
        if not len(matches):continue
        i=matches[0];slip=(2 if name in ("PROTECT","TRAIL") else 1)*s['point']*k
        net=(signed[i]-slip)*size-p["fee"];gross=((bid[i]+ask[i])*.5-p["mid"])*side*size
        if name=="HALF":
            result[name]=dict(end=int(ref["end"]),net=(net+ref["net"])/2,cost=(gross-net+ref["cost"])/2,
                partial_ms=int(tt[i]),partial_unit_net=net)
        else:result[name]=dict(end=int(tt[i]),net=net,cost=gross-net)
    return result
