"""Causal capital-shared replays, including the three-strategy book."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import numpy as np
import pandas as pd
from evolution20.portfolio import Allocation,BOUNDS,LAB,archive,measurements,block_draw
from .models import NAMES
from .data import OUT,CORE,IDS

def run(cost):
    universe=pd.read_pickle(OUT/'candidates.pkl')
    d=universe[(universe.cost==cost)&universe.fold.ge(1)].copy()
    pred=pd.read_pickle(OUT/'forecasts.pkl')
    d=d.merge(pred,on=IDS+["fold"],how="left",validate="one_to_one")
    thresholds=json.loads((OUT/'thresholds.json').read_text());old=json.loads((LAB/'specialist_selection.json').read_text())
    equity=7980.61  # Capital of the archived 1,312-trade book.
    metrics=[];executed=[];blocked=[]
    for cap in (equity,10000.):
        ref=None
        for policy in ('demo3','technical',*NAMES,*[f'q{x}' for x in (2,3,4,5,7,10)]):
            b=Allocation(BOUNDS[1],BOUNDS[-1],cost,initial=cap,arm_limits={a:.001 for a in d.arm.unique() if a!=CORE[0]});counts=Counter()
            for fold in (1,2,3):
                g=d[d.fold==fold].copy();core=g.arm.isin(CORE)
                prior=old[str(fold)]['evidence'];g['priority']=g.arm.map({k:r['stress_mean_r'] or 0. for k,r in prior.items()}).fillna(0.)
                if policy=='demo3':g=g[core]
                elif policy!='technical':
                    name='return_boost' if policy.startswith('q') else policy
                    th=thresholds[str(fold)][policy[1:]] if policy.startswith('q') else 0.
                    counts['model_veto']+=int((~core&~(g[name]>th)).sum())
                    g=g[core|(g[name]>th)].copy()
                    g.loc[~g.arm.isin(CORE),'priority']=g.loc[~g.arm.isin(CORE),name]
                for row in g.sort_values(['fill_ms','priority','quality','arm','symbol'],ascending=[True,False,False,True,True]).itertuples():
                    b.advance(row.fill_ms);why=b.consider(row);counts[why]+=1
                    if cap==equity and cost==1 and policy=='technical' and why!='accepted':
                        blocked.append(dict(arm=row.arm,symbol=row.symbol,signal_ms=row.signal_ms,reason=why,hypothetical_net_r=row.r))
                b.advance(BOUNDS[fold+1]-1)
                assert not b.open and abs(b.equity-b.balance)<.00001
            trades=pd.DataFrame(b.closed);met,vec=measurements(trades,BOUNDS[1],BOUNDS[-1],tuple(archive.SPECS))
            if ref is None:ref=vec[-1]
            metrics.append(dict(capital=cap,cost=cost,policy=policy,delta=met['net_usd']-sum(ref),dd_pct=b.drawdown*100,**met,**block_draw(*vec,ref),rejections=dict(counts)))
            if cost==1 and cap==equity:executed.append(trades.assign(policy=policy))
    (OUT/f"replay_{cost:g}.json").write_text(json.dumps(metrics,indent=2,allow_nan=False))
    if executed:pd.concat(executed).to_pickle(OUT/'executed.pkl');pd.DataFrame(blocked).to_csv(OUT/'blocked.csv',index=False)
if __name__=='__main__':
    with ProcessPoolExecutor(max_workers=2) as pool:list(pool.map(run,(1.,1.25,1.5,2.)))
