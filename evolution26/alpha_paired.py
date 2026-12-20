"""Direction on paired windows and the independent reversal that was available at entry."""
import numpy as np
import pandas as pd
from .alpha_discovery import OUT,ROOT,CRYPTOS,DAY,M
from .router import resample
def run():
    L=pd.read_pickle(OUT/'barriers.pkl')
    h4={}
    for s in CRYPTOS:
        raw=pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl')
        h=resample(raw,240).close;h4[s]=np.sign(h.ewm(span=6,min_periods=6).mean().diff(2))
    metrics=[];reversals=[]
    for fold in (0,1):
        d=pd.read_pickle(OUT/f'oos{fold}.pkl')
        if 'reversal_ev' not in d:d['reversal_ev']=np.nan
        for s,g in d.groupby('symbol'):
            d.loc[g.index,'h4']=h4[s].reindex(pd.to_datetime(g.bound,unit='ms',utc=True),method='ffill',tolerance=pd.Timedelta(hours=4)).values
        for (s,b),g in d.groupby(['symbol','bound']):
            if set(g.side)!={-1,1}:continue
            orig=g[g.original]
            if orig.empty:continue
            u=orig.iloc[0];other=g[g.side==-u.side].iloc[0]
            reversals.append(dict(fold=fold,symbol=s,bound=b,loss=u.net<0,own_signal=other.reversal,positive_ev=other.reversal_ev>0,
                original_r=u.net/u.unit,opposite_r=other.net/other.unit))
        z=d[d.original][['bound','symbol','side']].drop_duplicates(['bound','symbol'])
        paired=d.merge(z.rename(columns={'side':'base_side'}),on=['bound','symbol'])
        for name,flag in [('original',paired.side==paired.base_side),('H4',paired.side==paired.h4),('momentum',paired.v>0),
                         ('selector',paired.best>0),('reversal',paired.reversal & (paired.reversal_ev>0))]:
            pick=paired[flag].sort_values('best',ascending=False).drop_duplicates(['bound','symbol'])
            v=pick[['bound','symbol','side']].merge(L,on=['bound','symbol','side'])
            for h,g in v[v.status=='covered'].groupby('h'):
                metrics.append(dict(fold=fold,rule=name,h=h,total_reference=len(z),scored=len(g),correct=g.direction.astype(float).mean(),
                    first_quarter=g['net0.25'].eq(1).mean(),half=g['net0.5'].eq(1).mean(),median_first=g.first_sec.median()))
    pd.DataFrame(metrics).to_csv(OUT/'paired_direction.csv',index=False)
    pd.DataFrame(reversals).to_csv(OUT/'opposite_signals.csv',index=False)
if __name__=='__main__':run()

