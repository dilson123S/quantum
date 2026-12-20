"""Decompose the previously reported 151 reduced winners by matched signal and intervention."""
import json
from unittest.mock import patch
import pandas as pd
from evolution24 import validation as prior
from .profit import OUT
from evolution24.models import OUT as OLD
from evolution21.data import IDS

def decompose():
    path=prior.universe()
    ref=prior.json.loads((OLD/'validation.json').read_text(encoding='utf8'))
    scenario=next(s for s in ref['scenarios'] if s['capital']==20000 and s['cost']==1)
    def capture(label,capital,cost,books,quarters,source):
        frames=[]
        for mode,b in books.items():
            frame=pd.DataFrame(b.closed).set_index(IDS)[['net','volume','exit_reason','entry_price','exit_ms']]
            frames.append(frame.add_suffix('_'+mode))
        return pd.concat(frames,axis=1).fillna({'net_'+k:0. for k in books})
    with patch.object(prior,'scenario',capture):
        ledger=prior.replay_cost(path,pd.read_csv(OLD/'entry_walk.csv'),pd.read_pickle(OLD/'entry_alternatives.pkl'),
                        pd.read_pickle(OLD/'exit_walk.pkl'),{'20000':20000},1.)[0]
    report={}
    for old,new in [('baseline','entry'),('entry','entry_context'),('entry_context','challenger'),('baseline','challenger')]:
        a=ledger['net_'+old];b=ledger['net_'+new]
        forgone=(a.clip(lower=0)-b.clip(lower=0)).clip(lower=0)
        mask=(a>0)&(b<a-1e-8)
        matched=ledger['volume_'+old].notna()&ledger['volume_'+new].notna()
        same=a[matched]-b[matched]*ledger.loc[matched,'volume_'+old]/ledger.loc[matched,'volume_'+new]
        key=old+'_to_'+new
        ledger[key+'_forgone']=forgone
        report[key]=dict(delta_usd=float((b-a).sum()),sacrificed_winners=int(mask.sum()),
            sacrificed_profit_usd=float(forgone.sum()),displaced_winners=int((mask&~matched).sum()),
            displaced_profit=float(forgone[~matched].sum()),matched_winner_profit_reduced=float(forgone[matched].sum()),
            winners_to_loss=int(((a>0)&(b<0)).sum()),losers_to_winners=int(((a<0)&(b>0)).sum()),
            matched_price_path_delta_usd=float(-same.sum()), matched_resize_delta_usd=float((b[matched]-a[matched]+same).sum()))
    total=report['baseline_to_challenger']
    assert total['sacrificed_winners']==151 and abs(total['sacrificed_profit_usd']-2793.26)<.01
    assert abs(report['entry_context_to_challenger']['delta_usd']-scenario['incremental_usd']['exit'])<1e-6
    ledger.to_csv(OUT/'profit_autopsy_by_signal.csv')
    (OUT/'profit_autopsy.json').write_text(json.dumps(report,indent=2),encoding='utf8');print(report)
if __name__=='__main__':decompose()
