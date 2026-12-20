"""Reconcile all original birth episodes; comparisons are observational."""
import pandas as pd
import numpy as np
from .scenario_study import OUT,ROOT,KEY,FOLDS,epoch,M,CRYPTOS,DAY,SPEC,sequence
from .early_impulse import OUT as EARLY
from .momentum_study import features
from .direction_portfolio import tape_day
from .pricing import bracket

def run():
    paths=pd.read_csv(EARLY/'birth_paths.csv')
    v=paths.pivot(index=KEY,columns='arm',values='net_r').reset_index()
    fills=paths[paths.arm=='early'][KEY+['filled']];v=v.merge(fills,on=KEY)
    parts=[]
    for i,(a,b,c) in enumerate(FOLDS):
        z=v[v.bound.between(epoch(b),epoch(c)-125*M)].copy();z['fold']=i;parts.append(z)
    z=pd.concat(parts);assert len(z)==606 and not z.duplicated(KEY).any()
    z['group']=np.select([(z.early>0)&(z.original==0),(z.early>0)&(z.original<0),(z.early>z.original)&(z.original>0),
        (z.early<=0)&(z.original>0),(z.early<0)&(z.original==0),(z.early<0)&(z.original<0)],
        ['new_win','converted','amplified','sacrificed','new_loss','both_loss'],default='other')
    raw={s:pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl') for s in CRYPTOS}
    fs=features(raw);enrich=[]
    for s,g in z.groupby('symbol'):
        f=sequence(raw[s]);sp=SPEC[s]
        for r in g.itertuples():
            stamp=pd.to_datetime(r.bound,unit='ms',utc=True);d=f.loc[stamp];m=fs[s].loc[stamp];side=r.side
            t,b,a=tape_day(s,r.bound//DAY*DAY);i=np.searchsorted(t,r.bound+15000)
            geo=bracket(dict(side=side,dist=max(1.25*d.atr,d.price-d.lo if side==1 else d.hi-d.price)),b[i],a[i],sp,1)
            risk=abs(geo['entry']-geo['stop'])
            end=np.searchsorted(t,t[i]+30*M);move=side*((a[i:end+1]+b[i:end+1])/2-geo['mid'])/risk
            enrich.append(dict(bound=r.bound,symbol=s,side=side,compression=d.compression,breakout=side*d.bos,acc=side*d.a3,eff=d.er3,
                persistence=side*d.close_run,rejection=side*d.rejection,room=d.pivot_hi if side==1 else d.pivot_lo,correlation=m.correlation,
                relative=m.relative*side*m.side,spread_r=(a[i]-b[i])/risk,cost_reserve_r=geo['unit']/(risk*sp['trade_contract_size'])-1,
                age_continuation=m.age,never_quarter=move.max()<.25))
    z=z.merge(pd.DataFrame(enrich),on=KEY,validate='one_to_one');z.to_csv(OUT/'birth606.csv',index=False)
    z.groupby(['fold','group']).agg(n=('bound','size'),**{k:(k,'median') for k in enrich[0] if k not in KEY+['never_quarter']}).to_csv(OUT/'birth_contrasts.csv')
if __name__=='__main__':run()
