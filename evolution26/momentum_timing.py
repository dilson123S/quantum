"""Value first causal timing events with the frozen absolute bracket and common deadline."""
import numpy as np
import pandas as pd
from .momentum_study import OUT,M,DAY
from .alpha_discovery import SPEC
from .direction_portfolio import tape_day
from .pricing import settlement
def run():
    d=pd.read_pickle(OUT/'predictions.pkl').query('h==30').sort_values(['symbol','bound'])
    results=[]
    for r in d.itertuples():
        s=r.symbol;side=r.side;sp=SPEC[s];cs=sp['trade_contract_size'];pt=sp['point'];tick=sp['trade_tick_size']
        t,b,a=tape_day(s,r.bound//DAY*DAY);i,j=np.searchsorted(t,[r.entry_ms,r.entry_ms+30*M])
        if j>=len(t) or i>=j:continue
        t,b,a=t[i:j+1],b[i:j+1],a[i:j+1];entry=a if side==1 else b;mark=b if side==1 else a
        sl=round((r.entry-side*r.risk_price)/tick)*tick;tp=(np.ceil if side>0 else np.floor)((r.entry+side*1.6*r.risk_price)/tick)*tick
        move=side*((a+b)-(a[0]+b[0]))/2/r.risk_price
        n=np.searchsorted(t,r.bound+180000);m=move[:n];tt=t[:n]
        if not n:continue
        def hit(mask):
            ids=np.flatnonzero(mask)
            # Quote immediately following confirmation, never reuse a prior quote.
            return np.searchsorted(t,t[ids[0]],'right') if len(ids) else n
        past=np.searchsorted(tt,tt-10000,'right')-1;older=np.searchsorted(tt,tt-20000,'right')-1
        v=m-m[np.maximum(past,0)];old=m[np.maximum(past,0)]-m[np.maximum(older,0)]
        ks={str(delay):np.searchsorted(t,r.bound+delay*1000) for delay in (15,30,60,120)}
        ks.update(acceleration=hit((older>=0)&(v>0)&(v>old)&(old>0)),pullback=hit(m<=-.15),
            recovery=hit((older>=0)&(old<0)&(v>0)&(np.minimum.accumulate(m)<=-.10)),
            better=hit(side*(entry[:n]-entry[0])<=-.1*r.risk_price),
            extension=hit((m>.25)&(m>=np.maximum.accumulate(m))))
        for policy,k in ks.items():
            valid=k<n and min((mark[k]-sl)*side,(tp-mark[k])*side)>=max(tick,pt*sp['trade_stops_level']) and not ((side*(mark[:k]-sl)<=0)|(side*(mark[:k]-tp)>=0)).any()
            if policy.isdigit() and k<n and t[k]-r.bound-int(policy)*1000>10000:valid=False
            net=0.;improve=None;mae=None;seconds=None
            if valid:
                px=entry[k]+side*pt;unit=max(r.unit,(abs(px-sl)+2*pt+px*.00015)*cs)
                g=dict(entry=px,side=side,stop=sl,target=tp,fee=px*cs*.00015,mid=(a[k]+b[k])/2)
                leg=settlement(g,t[k:],b[k:],a[k:],r.entry_ms+30*M,sp,1)
                net=leg['net']/unit;improve=(r.entry-px)*side/r.risk_price
                m1=(side*(mark[k:np.searchsorted(t,t[k]+M)]-px)-pt-px*.00015)*cs/unit
                mae=min(0,m1.min());pos=np.flatnonzero(m1>0);seconds=(t[k+pos[0]]-t[k])/1000 if len(pos) else None
            results.append(dict(fold=r.fold,bound=r.bound,symbol=s,side=side,policy=policy,filled=valid,net_r=net,base=r.net/r.unit,
                captured=net>0>=r.net,sacrificed=net<=0<r.net,improvement_r=improve,mae_1m=mae,first_profit_sec_1m=seconds))
    pd.DataFrame(results).to_csv(OUT/'timing.csv',index=False)
if __name__=='__main__':run()
