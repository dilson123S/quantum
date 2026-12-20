"""Pre-entry structural map and executable 30-minute comparator on the exact bracket opportunities."""
import numpy as np
import pandas as pd
from .trajectory_study import OUT,COMP,PRIOR,ROOT,DAY,M,SPEC,tape_day,sequence,bracket,book
from .pricing import settlement
def audit():
    labels=pd.read_pickle(OUT/'trajectory_labels.pkl')
    picks=pd.read_csv(OUT/'decisiones.csv');picks=picks[~picks.policy.str.startswith('random')]
    d=labels[(labels.factor==1)&labels.bound.isin(picks.bound)&labels.net.notna()]
    offsets=pd.read_csv(COMP/'costos.csv').set_index('symbol');rr=[];levels=[]
    for s,gr in d.groupby('symbol'):
        sp=SPEC[s];seq=sequence(pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl'))
        for day,g in gr.groupby(gr.bound//DAY*DAY):
            t,b,a=tape_day(s,int(day))
            for row in g.itertuples():
                i=t.searchsorted(row.bound+15000);j=t.searchsorted(row.entry_ms);h=row.entry_ms+30*M
                k=t.searchsorted(h)+1;z=seq.loc[pd.to_datetime(row.bound,unit='ms',utc=True)];sd=row.side
                geom=bracket(dict(side=sd,dist=max(1.25*z.atr,z.price-z.lo if sd>0 else z.hi-z.price)),b[i],a[i],sp,1)
                rscale=row.unit/sp['trade_contract_size'];base=row.entry;tp_dist=abs(geom['target']-base)
                local=z.hi if sd>0 else z.lo;pivot=z.price+sd*z.atr*row.room
                edge=z.price+sd*z.atr*(z.depth_up if sd>0 else z.depth_down)
                reject=z.price+sd*z.atr*((z.upper if sd>0 else z.lower)*z.expansion)
                features={'extremo_4':local,'pivote':pivot,'extremo_20':edge,'limite_1ATR':z.price+sd*z.atr}
                if sd*z.rejection<0:features['pivote_rechazado']=pivot
                front=[y for y in (pivot,edge,local) if np.isfinite(y) and sd*(y-base)>0]
                if front:features['primer_obstaculo']=min(front,key=lambda y:sd*(y-base))
                end=t.searchsorted(row.end,side='right')
                valid=end<=len(t) and end>j and t[end-1]==row.end
                for name,level in features.items():
                    dist=sd*(level-base);record=dict(bound=row.bound,symbol=s,side=sd,kind=name,atr=dist/z.atr,r=dist/rscale,tp_fraction=dist/tp_dist)
                    if dist>0 and valid:
                        mark=b[j:end]+offsets.at[s,'bid_offset'] if sd>0 else a[j:end]+offsets.at[s,'ask_offset'];hits=np.flatnonzero(sd*(mark-level)>0)
                        record['pierced']=float(bool(len(hits)))
                        if len(hits):
                            ts=t[j:end];sample=ts.searchsorted(ts[hits[0]]+np.array([1,2,3])*M)
                            if sample[-1]<len(ts):
                                record['accepted']=float(np.all(sd*(mark[sample]-level)>0))
                                record['continued']=float(row.tp)
                    levels.append(record)
                geom.update(entry=base,mid=(a[j]+b[j])/2,fee=base*sp['trade_contract_size']*(.00015 if s=='BTCUSD' else 0))
                if k>len(t):continue
                leg=settlement(geom,t[j:k],b[j:k]+offsets.at[s,'bid_offset'],a[j:k]+offsets.at[s,'ask_offset'],h,sp,1)
                if leg and np.diff(t[j:t.searchsorted(leg['end'],side='right')]).max(initial=0)<=60000:
                    rr.append(dict(bound=row.bound,key=row.key,net30=leg['net'],end30=leg['end']))
    pd.DataFrame(levels).to_csv(OUT/'niveles_previos.csv',index=False)
    d=d.merge(pd.DataFrame(rr),on=['bound','key']);out=[]
    for p,g in picks.merge(d,on=['bound','key']).sort_values('bound').groupby('policy'):
        v=book(g);short=g.copy();short['net']=g.net30;short['end']=g.end30;w=book(short)
        out.append(dict(policy=p,conocidas=len(g),net30=w.sum(),fills30=len(w),net_full=v.sum(),fills_full=len(v)))
    pd.DataFrame(out).to_csv(OUT/'horizonte_bracket.csv',index=False)
if __name__=='__main__':audit()
