"""Quarterly opportunity expansion with frozen technical triggers and closed labels."""
import json
from pathlib import Path
from contextlib import closing
import numpy as np
import pandas as pd
from evolution24.validation import BOUNDS,CORE,KEY,universe
from evolution20.rules import session
from evolution.demo_live import authority
from evolution22.status import readonly

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evolution25/results'
FAMILIES=('momentum','pullback','mean_reversion','volatility_expansion','opening_range_breakout')
def opportunity_pool():
    paths=pd.read_pickle(ROOT/'strategy_lab/results/opportunity_paths.pkl')
    paths=paths[(paths.minutes==15)&paths.strategy.isin(FAMILIES)&paths.cost.isin((1.,1.5,2.))].copy()
    paths['arm']=paths.strategy+'/M15/'+paths.symbol
    extra=pd.read_pickle(ROOT/'evolution21/results/candidates.pkl')
    extra=extra[extra.arm.isin(('micro_speed/M5/EURUSD','relative_strength/M15/US Tech 100'))&extra.cost.isin((1.,1.5,2.))]
    paths=pd.concat([paths,extra],ignore_index=True)
    # Same technical family as Tokyo expansion already has a separate core identity in Tokyo.
    tokyo=(paths.arm=='volatility_expansion/M15/USDJPY')&(session(pd.to_datetime(paths.signal_ms,unit='ms',utc=True))=='Tokyo')
    paths=paths[~tokyo].copy()
    assert not paths.duplicated(KEY).any()
    return paths

def select(pool):
    windows=[];records=[]
    for fold in (1,2,3):
        hist=pool[(pool.cost==1.5)&(pool.exit_ms<BOUNDS[fold])].copy()
        hist['return_r']=hist.net/hist.unit_risk
        g=hist.groupby('arm').return_r.agg(['size','mean','std'])
        # Predeclared lower confidence bound under 150% costs; rank at most one family per symbol.
        g['lower']=g['mean']-1.64*g['std']/np.sqrt(g['size'])
        ordered=g[(g['size']>=25)&(g.lower>0)].sort_values('lower',ascending=False)
        seen=set()
        for arm,r in ordered.iterrows():
            sym=arm.split('/')[-1]
            if sym in seen:continue
            seen.add(sym)
            q=pool[(pool.arm==arm)&(pool.fold==fold)].copy()
            q['eligible']=True;q['training_cutoff_ms']=hist[hist.arm==arm].exit_ms.max()
            q['context_expected_net_r']=r['mean'];q['uncertainty_r']=r['std']
            q['volatility_r']=1/1.25;q['priority']=-10+r['lower']
            windows.append(q)
            records.append(dict(fold=fold,arm=arm,n=int(r['size']),lower=r['lower'],last_label_ms=int(q.training_cutoff_ms.iloc[0]) if len(q) else None))
    OUT.mkdir(exist_ok=True,parents=True)
    (OUT/'opportunity_selection.json').write_text(json.dumps(dict(universe=sorted(pool.arm.unique()),records=records,signal_counts=pool[pool.cost==1].groupby('arm').size().to_dict()),indent=2),encoding='utf8')
    return pd.concat(windows,ignore_index=True) if windows else pool.iloc[:0]

def prepare():
    new=select(opportunity_pool())
    import MetaTrader5 as mt
    if not mt.initialize():raise RuntimeError(mt.last_error())
    try:
        with closing(readonly(ROOT/'evolution/runtime/demo-live.sqlite3')) as c:authority(c,mt,execution=False)
        margins=[mt.order_calc_margin(mt.ORDER_TYPE_BUY if r.side==1 else mt.ORDER_TYPE_SELL,r.symbol,1.,r.entry_price) for r in new.itertuples()]
        if not np.all(np.array(margins,dtype=float)>0):raise ValueError("Missing margin")
        new['margin_per_lot']=margins
    finally:mt.shutdown()
    new.to_pickle(OUT/'specialist_candidates.pkl')
    print(new.groupby(['fold','cost']).size())
if __name__=='__main__':prepare()
