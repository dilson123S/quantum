"""Join historical signals, sealed-time replay estimates and separate mature tick labels."""
import sqlite3
from pathlib import Path
import pandas as pd
from .models12 import scoped,KEY
from .costs import OUT,market


def build():
    s=scoped(pd.read_pickle(market.OUT/'signals.pkl'))
    labels=pd.read_pickle(market.OUT/'opportunity_paths.pkl')
    p=scoped(labels[labels.cost==1])[KEY+['fill_ms','exit_ms','r','mfe_r','mae_r','gross','net','slip','spread','fee','swap','exit_reason']]
    pred=pd.read_pickle(OUT/'models/predictions.pkl').drop(columns=['r','exit_ms','fold'])
    costs=pd.read_pickle(OUT/'cost_gate.pkl').query('cost==1').drop(columns=['cost']).rename(columns={'reason':'cost_reason'})
    s=s.merge(costs,on=KEY,how='left',validate='one_to_one').merge(pred,on=KEY,how='left',validate='one_to_one')
    s['session_utc']=pd.to_datetime(s.signal_ms,unit='ms',utc=True).dt.hour//4
    s['macro_as_of']=None
    s['model_version']=s.fold.map(lambda v:f'walk-forward-fold-{v}' if v else None).where(s.logistic_p.notna())
    path=OUT/'historical_memory.tmp'
    with sqlite3.connect(path) as db:
        s.assign(origin='historical_replay').to_sql('opportunities',db,index=False,if_exists='replace')
        p.to_sql('mature_outcomes',db,index=False,if_exists='replace')
        for t in ('opportunities','mature_outcomes'):
            db.execute(f'create unique index key_{t} on {t}(symbol,strategy,minutes,signal_ms)')
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
    db.close()
    path.replace(OUT/'historical_memory.sqlite3')
    print(len(s),len(p))

if __name__=='__main__':build()
