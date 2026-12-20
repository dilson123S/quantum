"""Offline causal-context and post-trade diagnosis regressions. No connection or persistent journal."""
import numpy as np
import pandas as pd

from .context import H,correlated_exposure,exit_context
from .memory import clean,diagnose,market_features


def main():
    size=240
    close=100+np.arange(size)*.1+np.sin(np.arange(size)*.07)
    t=np.arange(size)*H
    bars=pd.DataFrame(dict(time=t,open=close-.05,close=close,high=close+.2,low=close-.2,spread=2))
    cut=200*H
    book=market_features(bars,.01)
    prior=market_features(bars.loc[bars.time+H<=cut],.01)
    for key in ("d1_close_utc","d1_trend_utc","momentum_3_closed_bars","range_high_before_bar"):
        assert book.loc[cut,key]==prior.loc[cut,key]
    assert book.loc[cut,"d1_available_ms"]<=cut
    assert book.loc[cut,"d1_close_utc"]==bars.loc[bars.time==191*H,"close"].iloc[0]
    pos=[dict(symbol="XAGUSD",type=1,volume=.02)]
    snapshot=correlated_exposure("XAUUSD",1,pos,{"XAUUSD":bars,"XAGUSD":bars},cut)
    assert snapshot["positions"][0]["signed_correlation"]<-.99999
    absent=correlated_exposure("XAUUSD",1,pos,{},cut)
    assert absent["positions"][0]["correlation"] is None
    f=dict(time=cut,gate=True,warm=True,macro=1,side=1,regime="lateral",breakout_up=True,
           range_high_before_bar=100,events=[dict(at=cut,title="announced",source="fixture",event_ms=cut+H),
           dict(at=cut+1,title="unavailable",source="fixture",event_ms=cut+H)])
    path=pd.DataFrame(dict(close=[101,99,90],regime=["lateral","tendencia","expansión"]), index=[cut,cut+H,cut+2*H])
    end=cut+H
    later=exit_context(f,path,end)
    assert later["exit_regime"]=="tendencia" and later["failed_break_after_entry"]["observed_ms"]==end
    ticket=dict(side=1,stop=99,entry_price=100,target=102,risk=10,decision_ms=cut,fill_ms=cut)
    d=diagnose(ticket,f,dict(net=-3,gross=1,mfe_usd=12,mae_usd=4,exit_ms=end,**later))
    assert set(d["labels"])=={"COST_IMPACT","NEWS_EXPOSURE","EXIT_INEFFICIENCY","REGIME_CHANGE","FALSE_BREAKOUT"}
    assert len(d["observed_after_entry"]["overlapping_known_events"])==1
    assert diagnose(ticket,dict(f,events=[]),dict(net=-3,exit_ms=end))["labels"]==["GOOD_LOSS"]
    assert diagnose(ticket,dict(f,events=[]),dict(net=3,exit_ms=end))["labels"]==["GOOD_WIN"]
    assert "BAD_ENTRY" in diagnose(ticket,dict(f,gate=False),dict(net=2,exit_ms=end))["labels"]
    assert diagnose({}, {},dict(net=1))["labels"]==["UNKNOWN"]
    assert "EXECUTION_ERROR" in diagnose(ticket,f,dict(net=-3,technical_error="confirmed",exit_ms=end))["labels"]
    assert "events" not in clean(prior.loc[cut].to_dict())
    print("Passed closed-day, prefix-invariance, correlation, temporal event availability and all ten diagnosis labels.")


if __name__=="__main__":
    main()
