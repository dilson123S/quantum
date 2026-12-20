"""Focused independent checks of bar boundaries, first tick, fees, stop path and lot sizing."""
from unittest.mock import patch

import numpy as np
import pandas as pd

from strategy_lab import market


def verify_ledgers():
    for name in ("opportunity_paths","trades"):
        path=market.OUT/(name+".pkl")
        if not path.exists():
            continue
        frame=pd.read_pickle(path)
        assert not frame.duplicated(["strategy","minutes","symbol","signal_ms","cost"]).any()
        assert set(frame.cost)==set(market.COSTS)
        assert set(frame.symbol)==set(market.archive.SPECS)
        assert ((frame.fill_ms>=frame.signal_ms)&(frame.fill_ms-frame.signal_ms<180000)&(frame.exit_ms>=frame.fill_ms)).all()
        assert ((frame.mae_r<=frame.r+1e-9)&(frame.mfe_r>=frame.r-1e-9)).all()
        assert ((frame.side*(frame.entry_price-frame.stop)>0)&(frame.side*(frame.target-frame.entry_price)>0)).all()
        np.testing.assert_allclose(frame.net,frame.gross-frame.spread-frame.slip-frame.fee+frame.swap,atol=1e-7)
        risk=frame.unit_risk if name=="opportunity_paths" else frame.risk
        np.testing.assert_allclose(frame.r,frame.net/risk,atol=1e-9)
        if name=="trades":
            assert (risk<=frame.initial_balance*.0025+1e-8).all()
            for _,group in frame.groupby(["strategy","minutes","symbol","cost"]):
                assert np.all(group.signal_ms.values[1:]>group.exit_ms.values[:-1])
        print("Verified",len(frame),name)


def main():
    t=np.array([899000,900000,900999,901000,901000,902000,908000],dtype=np.int64)
    b=np.array([99.99,99.99,100.04,99.98,99.69,100.06,100.11])
    a=b+.02
    s=dict(side=1,stop_distance=.30,target_r=1.5,hold_bars=1,minutes=15)
    with patch.object(market.archive,"tile",return_value=(t,b,a)):
        market.day_ticks.cache_clear()
        q=market.quote_at("XAUUSD",900000)
        np.testing.assert_allclose(q,[900000,99.99,100.01],rtol=0,atol=1e-9)
        path,reason=market.model_path("XAUUSD",s,900000,q,1.)
        assert reason is None and path["exit_reason"]=="SL" and path["exit_ms"]==901000
        # Frozen XAU contracts: 100 ounces/lot. Stop arrival bid 99.69, plus 0.02 exit slip.
        assert abs(path["entry_price"]-100.02)<1e-9 and abs(path["exit_price"]-99.67)<1e-9
        assert abs(path["net"]-(-35.-7.))<1e-8
        assert abs(path["gross"]-path["spread"]-path["slip"]-path["fee"]+path["swap"]-path["net"])<1e-8
        assert path["mae_r"]<=0<=path["mfe_r"] and path["r"]==path["net"]/path["unit_risk"]
        assert market.quote_at("XAUUSD",910000) is None
    market.day_ticks.cache_clear()
    p=market.CACHE/"EURUSD_15.pkl"
    if p.exists():
        frame=pd.read_pickle(p)
        bar=frame.iloc[0]
        end=int(frame.index[0].timestamp()*1000)
        t,b,a=market.archive.tile("EURUSD",(end-1)//market.DAY)
        mask=(t>=end-15*60000)&(t<end)
        mid=(a[mask]+b[mask])*.5
        np.testing.assert_allclose([bar.open,bar.high,bar.low,bar.close],[mid[0],mid.max(),mid.min(),mid[-1]])
        assert bar.tick_volume==mask.sum()
    verify_ledgers()
    print("OK: causal bar, first tick, millisecond ties, missing quote, modeled stop, costs, R.")


if __name__=="__main__":
    main()
