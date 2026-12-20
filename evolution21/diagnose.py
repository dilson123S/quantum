"""Post-trade diagnosis of both archived high-frequency books; outcome fields stay out of predictors."""
import json
import pandas as pd
import numpy as np
from strategy_lab.market import CACHE
from evolution20.rules import OUT as PREV
from evolution20.portfolio import OLD
from .data import IDS,OUT
def run():
    frames=[pd.read_pickle(PREV/"breadth_closes.pkl").query("book=='breadth 5' and capital<10000"),pd.read_pickle(PREV/"closes.pkl").query("book=='target 10' and capital<10000")]
    d=pd.concat(frames)
    meta=pd.read_pickle(OUT/'candidates.pkl').query("cost==1")
    d=d.merge(meta[IDS+['mfe_r','mae_r','quality','spread_stop','regime_transition','accepted','stop_distance','h1_direction','h4_direction']],on=IDS,how="left",validate="many_to_one",indicator=True)
    assert d._merge.eq("both").all() and list(d.groupby('book').size())==[1312,941]
    signals=pd.read_pickle(OLD/'signals.pkl')
    reg=signals[['symbol','minutes','signal_ms','regime']].drop_duplicates(['symbol','minutes','signal_ms'])
    d['exit_regime_proxy']=None
    for (s,m),g in d.groupby(['symbol','minutes']):
        r=reg[(reg.symbol==s)&(reg.minutes==m)].sort_values('signal_ms')
        if not len(r):continue
        ix=r.signal_ms.searchsorted(g.exit_ms,side='right')-1
        rr=r.iloc[ix.clip(0)]
        ok=(ix>=0)&((g.exit_ms.to_numpy()-rr.signal_ms.to_numpy())<m*60000)&(rr.signal_ms.to_numpy()>g.signal_ms.to_numpy())
        d.loc[g.index[ok],'exit_regime_proxy']=rr.regime.to_numpy()[ok]
    d['cost_usd']=d.gross-d.net;d['cost_flip']=(d.gross>0)&(d.net<=0);d['latency_ms']=d.fill_ms-d.signal_ms
    d['late_proxy']=d.latency_ms>30000;d['change_observed']=d.exit_regime_proxy.notna()&(d.exit_regime_proxy!=d.regime)
    d['false_break_proxy']=d.strategy.str.contains('momentum|breakout|expansion')&(d.mfe_r>=.25)&(d.net<0)
    d['exhaustion_at_signal']=False
    for symbol,g in d.groupby('symbol'):
        b=pd.read_pickle(CACHE/f'{symbol}_15.pkl')
        width=b.high-b.low
        median=width.shift().rolling(32,min_periods=32).median()
        times=b.index.as_unit('ms').asi8
        i=times.searchsorted(g.signal_ms,side='right')-1
        wick=np.where(g.side==1,(b.high-b.close).iloc[i],(b.close-b.low).iloc[i])
        valid=(i>=0)&(g.signal_ms.to_numpy()-times[i]<900000)
        d.loc[g.index,'exhaustion_at_signal']=valid&(width.iloc[i].to_numpy()>1.5*median.iloc[i].to_numpy())&(wick>.5*width.iloc[i].to_numpy())
    d['giveback_proxy']=(d.mfe_r>=1)&(d.net<=0);d['loss_unexplained']=(d.net<0)&~d[['cost_flip','late_proxy','change_observed','false_break_proxy','giveback_proxy','exhaustion_at_signal']].any(axis=1)
    d.to_pickle(OUT/'trade_diagnosis.pkl')
    d.groupby(['book','arm','regime']).agg(n=('r','size'),gross=('gross','sum'),net=('net','sum'),cost_usd=('cost_usd','sum'),mean_r=('r','mean')).to_csv(OUT/'regimes.csv')
    (OUT/'diagnosis.json').write_text(d.groupby('book').agg(n=('r','size'),gross=('gross','sum'),net=('net','sum'),costs=('cost_usd','sum'),losses=('net',lambda a:(a<0).sum()),cost_flips=('cost_flip','sum'),late=('late_proxy','sum'),regime_changes=('change_observed','sum'),exit_regime_known=('exit_regime_proxy','count'),false_break_proxy=('false_break_proxy','sum'),gave_back_one_r=('giveback_proxy','sum'),unexplained_losses=('loss_unexplained','sum')).to_json(orient="index",indent=2))
if __name__=='__main__':run()
