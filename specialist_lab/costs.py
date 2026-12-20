"""Read-only cost model. Currency amounts are USD per lot."""
from pathlib import Path
import math
import numpy as np
import pandas as pd
from strategy_lab import market
from .catalog import specialist

OUT=Path(__file__).resolve().parent/'results'
LIMIT=.15


def estimate(symbol,side,bid,ask,stop_distance,target_r,reference_spread,decision_ms,hold_minutes,gold,cost=1.0):
    if (reference_spread is None or side not in (-1,1) or
        not all(x is not None and math.isfinite(x) for x in (bid,ask,stop_distance,target_r,reference_spread,gold)) or
        not 0<bid<=ask or not gold or min(gold,stop_distance,target_r)<=0 or reference_spread<0):
        return dict(allow_cost=False,expected_cost_r=None,reason='missing_cost_context')
    spec=market.contract(symbol,cost)
    mid=(bid+ask)/2
    factor=market.engine.scale(spec,mid)
    spr=(ask-bid)*cost
    fee=7*mid*factor/(100*gold)*cost
    slip=3*spec['point']*cost*factor
    d=dict(fill_ms=int(decision_ms),entry_price=mid,side=int(side),volume=1.)
    funding=max(0.,-market.engine.funding(d,spec,int(decision_ms+hold_minutes*60000),mid))
    total=(spr+reference_spread*cost)*factor/2+fee+slip+funding
    ratio=total/(stop_distance*factor)
    return dict(allow_cost=ratio<=LIMIT,reason='within_budget' if ratio<=LIMIT else 'cost_exceeds_budget',
                expected_cost_r=ratio,spread_atr=spr/(stop_distance/1.25),spread_stop=spr/stop_distance,
                observed_spread=spr,historical_spread=reference_spread*cost,expected_fee_unit=fee,
                expected_slippage_unit=slip,expected_carry_debit_unit=funding,expected_cost_unit=total,
                target_to_cost=target_r/max(ratio,1e-12))


def bars_ref(symbol,minutes):
    b=pd.read_pickle(market.CACHE/f'{symbol}_{minutes}.pkl')
    return b.spread.groupby(b.index.hour//4).transform(lambda x:x.shift().rolling(64,min_periods=4).median())


def build():
    paths=pd.read_pickle(market.OUT/'opportunity_paths.pkl')
    paths=paths[[specialist(r.strategy,r.minutes,r.symbol) or (r.strategy=='momentum' and r.minutes==15) for r in paths.itertuples()]]
    rows=[]
    for (symbol,minutes),g in paths.groupby(['symbol','minutes']):
        refs=bars_ref(symbol,minutes)
        ref=dict(zip(refs.index.as_unit('ms').asi8,refs))
        for t,part in g.groupby('signal_ms'):
            q=market.quote_at(symbol,t)
            if q is None:continue
            at,b,a=q
            gold=(b+a)/2 if symbol=='XAUUSD' else float(market.archive.gold_history().asof(t-market.engine.H))
            for r in part.itertuples():
                v=estimate(symbol,r.side,b,a,r.stop_distance,r.target_r,ref.get(t),at,r.hold_bars*minutes,gold,r.cost)
                rows.append(dict(symbol=symbol,minutes=minutes,signal_ms=t,strategy=r.strategy,cost=r.cost,**v))
    df=pd.DataFrame(rows)
    tmp=OUT/'cost_gate.tmp'
    df.to_pickle(tmp);tmp.replace(OUT/'cost_gate.pkl')
    return paths


def alternative(symbol,row,ref,policy):
    t=int(row['signal_ms']); q=market.quote_at(symbol,t)
    if q is None:return None,'missing_quote'
    fill,b,a=q;side=row['side'];dist=row['stop_distance'];tick=market.archive.SPECS[symbol]['trade_tick_size']
    gold=(b+a)/2 if symbol=='XAUUSD' else float(market.archive.gold_history().asof(t-market.engine.H))
    first=estimate(symbol,side,b,a,dist,row['target_r'],ref,fill,row['minutes']*row['hold_bars'],gold)
    if policy=='gated' and not first['allow_cost']:return None,'cost_veto'
    if policy in ('confirmed','normalized','limit'):
        mid=(a+b)/2
        raw=(a if side==1 else b)-side*.1*dist
        limit=(math.floor(raw/tick) if side==1 else math.ceil(raw/tick))*tick
        for day in range(fill//market.DAY,(t+179999)//market.DAY+1):
            ts,bb,aa=market.day_ticks(symbol,day)
            start=ts.searchsorted(fill,side='right')
            end=ts.searchsorted(t+180000)
            bb,aa,ts=bb[start:end],aa[start:end],ts[start:end]
            if policy=='confirmed':matches=side*((bb+aa)*.5-mid)>=.1*dist
            elif policy=='normalized':matches=aa-bb<=ref
            else:matches=side*((aa if side==1 else bb)-limit)<=-tick
            hits=np.flatnonzero(matches)
            if len(hits):
                j=hits[0]; fill,b,a=int(ts[j]),float(bb[j]),float(aa[j])
                if policy=='limit':
                    # Fix entry bracket at the limit; actual tick path remains untouched.
                    actual_mid=(a+b)/2
                    shift=limit-side*market.archive.SPECS[symbol]['point']-(a if side==1 else b)
                    b+=shift;a+=shift
                break
        else:return None,'expired'
    p,reason=market.model_path(symbol,row,t,(fill,b,a),1.)
    if policy=='limit' and p:
        if abs(p['entry_price']-limit)>tick*1.e-5:raise ValueError('Limit price violated')
        # Restore actual mark midpoint at touch in gross and slippage attribution.
        delta=side*((a+b)/2-actual_mid)*market.engine.scale(market.archive.SPECS[symbol],p['exit_price'])
        p['gross']+=delta;p['slip']+=delta
    return p,reason or 'filled'


def compare(paths):
    data=paths[(paths.cost==1)&(paths.fold==3)]
    rows=[]
    for (symbol,minutes),group in data.groupby(['symbol','minutes']):
        refs=bars_ref(symbol,minutes);ref=dict(zip(refs.index.as_unit('ms').asi8,refs))
        for row in group.to_dict('records'):
            for policy in ('immediate','gated','confirmed','normalized','limit'):
                if policy=='immediate':p,reason=row,'filled'
                else:p,reason=alternative(symbol,row,ref.get(row['signal_ms'],np.nan),policy)
                rows.append(dict(symbol=symbol,strategy=row['strategy'],minutes=minutes,signal_ms=row['signal_ms'],
                    policy=policy,status=reason,r=p['r'] if p else None,net_unit=p['net'] if p else None,
                    latency_ms=p['fill_ms']-row['signal_ms'] if p else None,mae_r=p['mae_r'] if p else None,immediate_r=row['r']))
    df=pd.DataFrame(rows);df.to_pickle(OUT/'alternative_labels.pkl')
    df['filled']=df.status.eq('filled')
    df['r_per_opportunity']=df.r.fillna(0.)
    df['immediate_r_matched']=df.immediate_r.where(df.filled)
    df.groupby(['symbol','minutes','strategy','policy']).agg(n=('filled','size'),fills=('filled','sum'),r_fill=('r','mean'),
            r_opportunity=('r_per_opportunity','mean'),mean_mae=('mae_r','mean'),immediate_r_of_filled=('immediate_r_matched','mean'),
            all_immediate_r=('immediate_r','mean')).to_csv(OUT/'entry_policies.csv')

if __name__=='__main__':compare(build())
