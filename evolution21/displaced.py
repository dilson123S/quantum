"""Recover mutually displaced opportunities using the original allocator, including its ordering."""
from collections import Counter
import json
import pandas as pd
from evolution20.portfolio import OLD,LAB,Allocation,BOUNDS
from evolution20.rules import OUT as PREV
from .data import OUT,CORE
def run():
    p=pd.read_pickle(OUT/'candidates.pkl')
    effort=[]
    for name in ('breadth 5','target 10'):
        book=Allocation(BOUNDS[1],BOUNDS[-1],1.,initial=7980.61,arm_limits={a:.001 for a in p.arm.unique() if a!=CORE[0]})
        for fold in (1,2,3):
            g=p[(p.cost==1)&(p.fold==fold)].copy()
            if name=='target 10':
                g=g[~g.arm.str.startswith('liquid/')].copy();past=p[(p.cost==1.5)&(p.exit_ms<BOUNDS[fold])].groupby('arm').r.agg(['sum','size'])
                scores=(past['sum']/(past['size']+20)).to_dict()
            else:scores={}
            ev=json.loads((LAB/'specialist_selection.json').read_text())[str(fold)]['evidence']
            if name=='breadth 5':scores.update({a:v['stress_mean_r'] or 0. for a,v in ev.items()})
            scores[CORE[0]]=0.;scores[CORE[1]]=ev[CORE[1]]['stress_mean_r'] or 0.
            g['priority']=g.arm.map(scores).fillna(0.)
            for r in g.sort_values(['fill_ms','priority','quality','arm','symbol'],ascending=[True,False,False,True,True]).itertuples():
                book.advance(r.fill_ms);occupant=book.open.get(r.symbol)
                why=book.consider(r)
                if why!='accepted':
                    effort.append(dict(book=name,symbol=r.symbol,arm=r.arm,signal=r.signal_ms,why=why,
                        incumbent=occupant['row'].arm if occupant else None,standalone_r=r.r))
            book.advance(BOUNDS[fold+1]-1)
        assert len(book.closed)==(1312 if name=='breadth 5' else 941)
        assert abs(book.balance-7980.61-(-232.76109357 if name=='breadth 5' else 255.933385977))<.01
    blocked=pd.DataFrame(effort);blocked.to_pickle(OUT/'displaced.pkl')
    blocked.groupby(['book','why']).standalone_r.agg(n='size',wins=lambda r:(r>0).sum(),losses=lambda r:(r<0).sum(),hypothetical_r='sum').to_csv(OUT/'displaced.csv')
if __name__=='__main__':run()
