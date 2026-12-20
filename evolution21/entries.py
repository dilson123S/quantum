"""Tick-based paired execution ablation on the EURUSD sleeve that drove trading frequency."""
import numpy as np
import pandas as pd
from strategy_lab import market
from specialist_lab.costs import alternative,bars_ref
from .data import OUT
def run():
    d=pd.read_pickle(OUT/'candidates.pkl')
    d=d[(d.cost==1)&d.arm.str.startswith('liquid/')&d.fold.ge(1)]
    results=[]
    for m,g in d.groupby('minutes'):
        b=pd.read_pickle(market.CACHE/f'EURUSD_{m}.pkl');ref=bars_ref('EURUSD',m)
        close=b.close;ema=close.ewm(span=8,adjust=False).mean();ts=b.index.as_unit('ms').asi8
        candle_range=b.high-b.low
        typical=candle_range.shift().rolling(32,min_periods=32).median()
        for row in g.to_dict('records'):
            stamp=row['signal_ms'];side=row['side'];q=market.quote_at('EURUSD',stamp);idx=ts.searchsorted(stamp)
            for policy in ('immediate','confirmed','normalized','limit','short_horizon','volatility_bracket','invalidation','exhaustion'):
                path=None;reason='filled'
                if policy=='immediate':path=row
                elif policy in ('confirmed','normalized','limit'):
                    path,reason=alternative('EURUSD',row,float(ref.iloc[idx]),policy)
                elif policy in ('short_horizon','volatility_bracket'):
                    adj=row.copy()
                    if policy=='short_horizon':adj['hold_bars']=max(1,row['hold_bars']//2)
                    else:
                        high='/high/' in row['regime'];adj.update(stop_distance=row['stop_distance']*(1.2 if high else .9),target_r=1.25 if high else 1.75)
                    path,why=market.model_path('EURUSD',adj,stamp,q,1.);reason=why or 'filled'
                else:
                    path=row
                    end=ts.searchsorted(row['exit_ms'])
                    # Exit only after a subsequent close confirms loss of the EMA.
                    for j in range(idx+1,end):
                        if policy=='exhaustion':
                            wick=(b.high.iloc[j]-close.iloc[j]) if side==1 else (close.iloc[j]-b.low.iloc[j])
                            if not (candle_range.iloc[j]>1.5*typical.iloc[j] and wick>.5*candle_range.iloc[j]):continue
                        elif (close.iloc[j]-ema.iloc[j])*side>=0:continue
                        tick=market.quote_at('EURUSD',ts[j])
                        if tick and tick[0]<row['exit_ms']:
                            t,bid,ask=tick;spec=market.contract('EURUSD',1.)
                            mark=(bid if side==1 else ask)-side*spec['point']
                            swap=market.engine.funding(dict(fill_ms=row['fill_ms'],side=side,volume=1.,entry_price=row['entry_price']),spec,t,mark)
                            net=side*(mark-row['entry_price'])*market.engine.scale(spec,mark)-row['fee']+swap
                            path=dict(r=net/row['unit_risk'],fill_ms=row['fill_ms'])
                        break
                results.append(dict(fold=row['fold'],arm=row['arm'],signal_ms=stamp,policy=policy,status=reason,filled=int(path is not None),
                    r=path['r'] if path else 0.,immediate_r=row['r'],latency_ms=path['fill_ms']-stamp if path else None))
    x=pd.DataFrame(results);x.to_pickle(OUT/'execution_paths.pkl')
    x['matched']=x.immediate_r.where(x.filled==1)
    x.groupby(['fold','policy']).agg(opportunities=('r','size'),fills=('filled','sum'),net_r_per_attempt=('r','mean'),immediate_mean=('immediate_r','mean'),matched_immediate=('matched','mean'),latency_ms=('latency_ms','mean')).to_csv(OUT/'execution.csv')
if __name__=='__main__':run()
