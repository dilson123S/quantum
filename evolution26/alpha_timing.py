"""Matched admissible latency/price experiment and directional controls."""
import numpy as np
import pandas as pd
from .alpha_discovery import OUT,SPEC,DAY,M
from .direction_portfolio import tape_day
from .pricing import settlement
def run():
    d=pd.read_pickle(OUT/'oos1.pkl')
    d=d[(d.bound%(60*M)==0)&(d.original|d.resumption|d.reversal)].sort_values(['symbol','bound'])
    rows=[]
    for r in d.itertuples():
        sp=SPEC[r.symbol];cs=sp['trade_contract_size'];pt=sp['point'];tick=sp['trade_tick_size'];side=r.side
        t,b,a=tape_day(r.symbol,r.bound//DAY*DAY)
        i,j=np.searchsorted(t,[r.entry_ms,r.entry_ms+30*M])
        if j>=len(t) or np.diff(t[i:j+1]).max()>M:continue
        sl=round((r.entry-side*r.risk_price)/tick)*tick
        tp=(np.ceil if side==1 else np.floor)((r.entry+side*1.6*r.risk_price)/tick)*tick
        for delay in (15,60,120):
            k=np.searchsorted(t,r.bound+delay*1000);mark=b if side==1 else a
            if t[k]>=r.bound+180000 or t[k]-r.bound-delay*1000>10000:continue
            px=(a[k] if side==1 else b[k])+side*pt
            guard=max(pt*sp['trade_stops_level'],tick)
            admissible=min((mark[k]-sl)*side,(tp-mark[k])*side)>=guard and not np.any(((mark[i:k]-sl)*side<=0)|((mark[i:k]-tp)*side>=0))
            g=dict(entry=px,side=side,stop=sl,target=tp,fee=px*cs*.00015,mid=(a[k]+b[k])/2)
            leg=settlement(g,t[k:j+1],b[k:j+1],a[k:j+1],r.entry_ms+30*M,sp,1) if admissible else None
            net=leg['net']/max(r.unit,abs(px-sl)*cs+g['fee']+2*pt*cs) if leg else 0.
            rows.append(dict(bound=r.bound,symbol=r.symbol,side=side,delay=delay,filled=bool(leg),net_r=net,better=(px-r.entry)*side < -tick/2,
                             missed=r.net>0 and net<=0,original_r=r.net/r.unit))
    pd.DataFrame(rows).to_csv(OUT/'latency.csv',index=False)
    L=pd.read_pickle(OUT/'barriers.pkl')
    controls=[]
    for fold in (0,1):
        df=pd.read_pickle(OUT/f'oos{fold}.pkl')
        for name,flag in [('original',df.original),('momentum',df.v>0),('selector',df.best>0),('reversal',df.reversal),('continuation',df.continuation)]:
            z=df[flag].sort_values('best' if name=='selector' else 'bound',ascending=name!='selector').drop_duplicates(['symbol','bound'])
            g=z[['symbol','bound','side']].merge(L,on=['symbol','bound','side'])
            for h,v in g[g.status=='covered'].groupby('h'):
                controls.append(dict(fold=fold,control=name,h=h,n=len(v),favorable=v.direction.astype(float).mean(),quarter=v['net0.25'].eq(1).mean(),
                 half=v['net0.5'].eq(1).mean(),no_mfe=v.mfe.eq(0).mean(),mae=v.mae.mean(),first_sec=v.first_sec.median()))
    pd.DataFrame(controls).to_csv(OUT/'direction_controls.csv',index=False)
if __name__=='__main__':run()


