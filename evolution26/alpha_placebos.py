"""Frequency-matched technical placebo: same day, instrument, geometry rule and eligible family."""
import numpy as np
import pandas as pd
from .alpha_discovery import OUT,SPEC,DAY,M
from evolution.capital import available
def run():
    d=pd.read_pickle(OUT/'oos1.pkl')
    d=d[d.bound%(60*M)==0].copy()
    d['day']=d.bound//DAY
    out=[]
    for family in ('continuation','selector'):
        key='continuation_ev' if family=='continuation' else 'best'
        chosen=d[d[key]>0].sort_values(key,ascending=False).drop_duplicates('bound')
        menu=d[d.continuation] if family=='continuation' else d[d[['impulse','continuation','reversal','breakout','resumption']].any(axis=1)]
        groups=[]
        for (day,s),block in chosen.groupby(['day','symbol']):
            pool=menu[(menu.day==day)&(menu.symbol==s)]
            slots=[list(g.itertuples()) for _,g in pool.groupby('bound')]
            groups.append((list(block.bound),slots))
        results=[]
        for seed in range(1000):
            rng=np.random.default_rng(seed)
            reserved=set(chosen.bound);picks=[]
            # Start from a feasible quota assignment. Reassign each group within
            # its day/symbol while reserving the other groups' occupied hours.
            assignments=[list(times) for times,slots in groups]
            for sweep in range(3):
                for k in rng.permutation(len(groups)):
                    times,slots=groups[k];reserved.difference_update(assignments[k])
                    eligible=[g for g in slots if g[0].bound not in reserved]
                    chosen_groups=[eligible[i] for i in rng.choice(len(eligible),len(times),replace=False)]
                    assignments[k]=[g[0].bound for g in chosen_groups];reserved.update(assignments[k])
                    if sweep==2:
                        picks.extend(g[rng.integers(len(g))] for g in chosen_groups)
            eq=peak=opening=8000.;day=None;streak=0;fills=0
            for r in sorted(picks,key=lambda x:x.bound):
                if r.day!=day:day=r.day;opening=eq
                sp=SPEC[r.symbol]
                try:budget=available(eq,opening,peak,0,0,streak)
                except ValueError:continue
                cap=min(budget/r.unit,eq/(r.entry*sp['margin_per_price_lot']),sp['volume_max'])
                qty=sp['volume_min']+np.floor((cap-sp['volume_min'])/sp['volume_step']+1e-10)*sp['volume_step']
                if qty<sp['volume_min']:continue
                eq+=qty*r.net;peak=max(peak,eq);streak=streak+1 if r.net<0 else 0;fills+=1
            results.append(dict(policy=family,seed=seed,slots=len(picks),fills=fills,net=eq-8000))
        out+=results
    pd.DataFrame(out,columns=['policy','seed','slots','fills','net']).to_csv(OUT/'technical_placebos.csv',index=False)
if __name__=='__main__':run()

