"""Permute simultaneous picks preserving hour, day, asset quotas and eligible direction."""
import numpy as np
import pandas as pd
from .momentum_compare import OUT,PRIOR,KEY,M,DAY,pick
from .alpha_fit import book
def run():
    d=pd.read_pickle(OUT/'predictions.pkl');d=d.query('h==30 and fold==1')
    orig=pd.read_pickle(PRIOR/'oos1.pkl')
    d=d.merge(orig[KEY+['continuation_ev']],on=KEY)
    d=d[d.bound%(60*M)==0].sort_values(['bound','symbol']).reset_index(drop=True)
    rows=[]
    for name,key in [('F','p_net_r'),('G','rank'),('C','continuation_ev')]:
        u=pick(d if name!='C' else d[d.continuation_ev>0],key)
        base=book(u).sum();groups=[]
        for _,g in u.groupby(u.bound//DAY):
            bounds=g.bound.tolist();symbols=g.symbol.tolist()
            lookup={(r.bound,r.symbol):r.Index for r in d[d.bound.isin(bounds)].itertuples()}
            groups.append((bounds,symbols,lookup))
        for seed in range(300):
            rng=np.random.default_rng(seed);indices=[]
            for times,initial,lookup in groups:
                symbols=initial.copy()
                for i,j in rng.integers(len(times),size=(10*len(times),2)):
                    if (times[i],symbols[j]) in lookup and (times[j],symbols[i]) in lookup:
                        symbols[i],symbols[j]=symbols[j],symbols[i]
                indices.extend(lookup[t,s] for t,s in zip(times,symbols))
            v=book(d.loc[indices].sort_values('bound'))
            rows.append(dict(policy=name,seed=seed,net=v.sum(),fills=len(v),candidate=base,changed=sum(d.loc[indices].symbol.to_numpy()!=u.sort_values('bound').symbol.to_numpy())))
    pd.DataFrame(rows).to_csv(OUT/'matched_placebo.csv',index=False)
if __name__=='__main__':run()
