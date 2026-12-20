"""Dated, descriptive validation of independently funded arms. Portfolio results are separate."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'results'
START=pd.Timestamp('2025-10-01',tz='UTC')
END=pd.Timestamp('2026-10-01',tz='UTC')
CUT=pd.Timestamp('2026-07-01',tz='UTC')
GROUP=['strategy','minutes']
SEED=111203
RISK_UNIT=25.0


def cal(start,end):
    return pd.date_range(start,end,freq='D',inclusive='left')


def analyze(g,start,end):
    days=cal(start,end)
    day=pd.to_datetime(g.fill_ms,unit='ms',utc=True).dt.floor('D')
    counts=day.value_counts().reindex(days,fill_value=0)
    money=g.sort_values('exit_ms').net
    curve=np.r_[0.,money.cumsum().values]
    times=pd.concat([pd.Series(1,index=g.fill_ms),pd.Series(-1,index=g.exit_ms)]).groupby(level=0).sum().sort_index().cumsum()
    return dict(n=len(g),net_usd=float(money.sum()),win_rate=float((money>0).mean()) if len(g) else None,
        pf=float(money[money>0].sum()/-money[money<0].sum()) if (money<0).any() else None,
        mean_net_usd=float(money.mean()) if len(g) else None,mean_r=float(g.r.mean()) if len(g) else None,
        realized_dd_usd=float((np.maximum.accumulate(curve)-curve).max()),trades_calendar_day=float(counts.mean()),
        trades_week=float(counts.mean()*7),trades_month=float(counts.sum()/len(days.tz_localize(None).to_period('M').unique())),
        zero_days=int((counts==0).sum()),days_ge3=int((counts>=3).sum()),max_simultaneous=int(times.max()) if len(times) else 0,
        daily_distribution=json.dumps({int(k):int(v) for k,v in counts.value_counts().sort_index().items()}),
        spread_usd=float(g.spread.sum()),slip_usd=float(g.slip.sum()),commission_usd=float(g.fee.sum()),swap_usd=float(g.swap.sum()))


def bootstrap(g,start,end):
    # Calendar-day P/L blocks preserve same-day cross-symbol dependence and clustered quiet days.
    days=cal(start,end)
    daily=g.groupby(pd.to_datetime(g.exit_ms,unit='ms',utc=True).dt.floor('D')).agg(net=('net','sum'),r=('r','sum'),n=('r','size')).reindex(days,fill_value=0)
    gen=np.random.default_rng(SEED)
    n=len(days); width=7
    starts=gen.integers(0,n,(10000,(n+width-1)//width))
    index=((starts[:,:,None]+np.arange(width))%n).reshape(10000,-1)[:,:n]
    cash=daily.net.to_numpy()[index]
    curve=np.pad(cash.cumsum(axis=1),((0,0),(1,0)))
    dd=(np.maximum.accumulate(curve,axis=1)-curve).max(axis=1)
    ns=daily.n.to_numpy()[index].sum(axis=1)
    means=daily.r.to_numpy()[index].sum(axis=1)/np.where(ns>0,ns,np.nan)
    return dict(replications=10000,block_calendar_days=width,seed=SEED,p_negative=float((cash.sum(axis=1)<0).mean()),
                dd_usd_p95=float(np.quantile(dd,.95)),mean_r_p025=float(np.nanquantile(means,.025)) if np.any(ns) else None,
                mean_r_p975=float(np.nanquantile(means,.975)) if np.any(ns) else None)


def main():
    data=pd.read_pickle(OUT/'trades.pkl')
    data['date']=pd.to_datetime(data.fill_ms,unit='ms',utc=True)
    exits=pd.to_datetime(data.exit_ms,unit='ms',utc=True)
    periods=[('full',START,END),('development',START,pd.Timestamp('2026-04-01',tz='UTC')),
             ('validation',pd.Timestamp('2026-04-01',tz='UTC'),CUT),('final',CUT,END)]
    rows=[];mc=[]
    arms=data[GROUP].drop_duplicates().itertuples(index=False,name=None)
    for strat,tf in arms:
        frame=data[(data.strategy==strat)&(data.minutes==tf)]
        for scope,start,end in periods:
            for cost in (1,1.25,1.5,2):
                g=frame[(frame.cost==cost)&(frame.date>=start)&(frame.date<end)&(exits.loc[frame.index]<end)]
                tag=dict(strategy=strat,minutes=tf,cost=cost,period=scope)
                rows.append({**tag,**analyze(g,start,end)})
                if scope=='final':mc.append({**tag,**bootstrap(g,start,end)})
    stats=pd.DataFrame(rows)
    stats.to_csv(OUT/'standalone_metrics.csv',index=False)
    pd.DataFrame(mc).to_csv(OUT/'block_monte_carlo.csv',index=False)
    final=data[(data.cost==1)&(data.date>=CUT)&(exits<END)].copy()
    final['arm']=final.strategy+'/'+final.minutes.astype(str)
    final['day']=pd.to_datetime(final.exit_ms,unit='ms',utc=True).dt.floor('D')
    returns=final.pivot_table(index='day',columns='arm',values='net',aggfunc='sum',fill_value=0).reindex(cal(CUT,END),fill_value=0)
    returns.corr().to_csv(OUT/'final_pnl_correlations.csv')
    by_asset=final.groupby(['strategy','minutes','symbol']).agg(trades=('net','size'),net_usd=('net','sum'),mean_net_r=('r','mean'),
                    win_rate=('net',lambda x:(x>0).mean()),fees_usd=('fee','sum'),spread_usd=('spread','sum'),slippage_usd=('slip','sum'),swap_usd=('swap','sum'))
    by_asset.to_csv(OUT/'final_by_instrument.csv')
    counts=final.pivot_table(index='day',columns='arm',values='net',aggfunc='size',fill_value=0).reindex(cal(CUT,END),fill_value=0)
    counts.to_csv(OUT/'daily_close_counts.csv')
    ranks=stats[stats.period=='final'].pivot(index=GROUP,columns='cost',values='mean_r').rename(columns=lambda k:f'r_x{k:g}')
    ranks=ranks.join(stats[(stats.period=='final')&(stats.cost==1)].set_index(GROUP)[['n','pf','net_usd','trades_calendar_day','realized_dd_usd']])
    ranks.join(pd.DataFrame(mc).query('cost==1').set_index(GROUP)[['p_negative','mean_r_p025','mean_r_p975']]).sort_values('r_x2',ascending=False).to_csv(OUT/'ranking.csv')


if __name__=='__main__': main()
