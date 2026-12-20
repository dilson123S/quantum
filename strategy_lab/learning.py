"""Local shadow selector: conditional net-R estimates updated only after a label matures."""
from collections import defaultdict
from pathlib import Path
import json
import sqlite3

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results'


def replay_memory(frame):
    data=frame[frame.cost.eq(1)].copy().sort_values(['signal_ms','strategy','minutes','symbol']).reset_index(drop=True)
    if data.duplicated(['signal_ms','strategy','minutes','symbol']).any():
        raise ValueError('Duplicate signal identity')
    if (data.exit_ms<data.fill_ms).any() or (data.signal_ms>data.fill_ms).any():
        raise ValueError('Non-causal timestamps')
    rows=list(data.itertuples())
    order=np.argsort(data.exit_ms.to_numpy(),kind='stable')
    state=defaultdict(lambda:[0,0.])
    def groups(x):
        arm=(x.strategy,x.minutes)
        return [arm,(*arm,x.regime),(*arm,x.regime,x.symbol)]
    forecasts=[];j=0
    for row in rows:
        while j<len(order) and rows[order[j]].exit_ms<row.signal_ms:
            closed=rows[order[j]]
            for key in groups(closed):
                stats=state[key];stats[0]+=1;stats[1]+=closed.r
            j+=1
        estimate=0
        for key in groups(row):
            n,total=state[key]
            estimate=(total+20*estimate)/(n+20)
        n_arm=state[(row.strategy,row.minutes)][0]
        forecasts.append((n_arm,n,estimate,'WAIT' if n_arm<30 else 'ACCEPT' if estimate>0 else 'REJECT'))
    data[['mature_arm_count','mature_context_count','expected_r','advice']]=pd.DataFrame(forecasts,index=data.index)
    data['origin']='retrospective_replay'
    data['session_utc_hour']=pd.to_datetime(data.signal_ms,unit='ms',utc=True).dt.hour
    data['macro_at_decision']=None
    return data


def main():
    raw=pd.read_pickle(OUT/'trades.pkl')
    data=replay_memory(raw)
    db=sqlite3.connect(OUT/'strategy_memory.sqlite3')
    try:
        data.to_sql('shadow_experiences',db,index=False,if_exists='replace',chunksize=1000)
        db.execute('CREATE UNIQUE INDEX experience_key ON shadow_experiences(symbol,strategy,minutes,signal_ms)')
        db.commit()
    finally: db.close()
    final=data[data.signal_ms>=pd.Timestamp('2026-07-01',tz='UTC').value//1000000]
    final=final[final.exit_ms<pd.Timestamp('2026-10-01',tz='UTC').value//1000000]
    rows=[]
    for (s,t),g in final.groupby(['strategy','minutes']):
        accepted=g[g.advice.eq('ACCEPT')]
        rows.append(dict(strategy=s,minutes=t,n=len(g),accepted=len(accepted),base_net=g.net.sum(),filtered_net=accepted.net.sum(),
                         delta_net=accepted.net.sum()-g.net.sum(),mean_predicted=g.expected_r.mean(),mean_observed=g.r.mean()))
    pd.DataFrame(rows).to_csv(OUT/'shadow_selector.csv',index=False)


if __name__=='__main__':main()
