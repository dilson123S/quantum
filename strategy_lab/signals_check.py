"""Offline regression: prefix equivalence, veto logging, timezone and invalid bar handling."""
import numpy as np
import pandas as pd
from .signals import BASELINES, STRATEGIES, _context, _opening_range, generate


def main():
    rng=np.random.default_rng(420)
    for m in (15,30):
        index=pd.date_range("2025-03-03 00:00","2025-03-21 00:00",freq=f"{m}min",tz="UTC")
        walk=.04*np.sin(np.arange(len(index))/80)+rng.normal(0,.2,len(index))
        close=100+walk.cumsum()
        op=np.r_[close[0],close[:-1]]
        bars=pd.DataFrame(dict(open=op,close=close,high=np.maximum(op,close)+rng.uniform(.01,.22,len(op)),
                 low=np.minimum(op,close)-rng.uniform(.01,.22,len(op))),index=index)
        allrows=generate(bars,"XAUUSD",m,include_rejections=True)
        assert set(allrows.strategy)==set(STRATEGIES+BASELINES)
        for cut in (index[481],index[-305]):
            prefix=generate(bars.loc[:cut],"XAUUSD",m,include_rejections=True)
            pd.testing.assert_frame_equal(allrows.loc[:cut],prefix)
        ok=generate(bars,"XAUUSD",m)
        pd.testing.assert_frame_equal(ok,allrows[allrows.accepted])
        assert not ok.empty and (ok.stop_distance>0).all() and ok.quality.between(0,1).all()
        assert not allrows[~allrows.accepted].empty and ok.index.has_duplicates
        assert allrows[~allrows.accepted].reason.isin(["regime_veto","insufficient_context"]).all()
        gapped=bars.drop(index[480:520])
        ctx=_context(gapped.close,m,4)
        assert ctx.loc[index[520]]!=ctx.loc[index[520]] or (index[520]-index[479])<=pd.Timedelta(hours=4)
        before="2025-03-07 15:45:00+00:00" if m==15 else "2025-03-07 16:00:00+00:00"
        after="2025-03-10 14:45:00+00:00" if m==15 else "2025-03-10 15:00:00+00:00"
        hi,lo,present=_opening_range(bars,"US SP 500",m)
        assert present.loc[before] and present.loc[after]
        miss=bars.drop(pd.Timestamp("2025-03-10 14:00:00+00:00"))
        assert not _opening_range(miss,"US SP 500",m)[2].loc[after]
        invalid=bars.iloc[:4].copy()
        invalid.iloc[0,invalid.columns.get_loc("high")]=0
        try:
            generate(invalid,"XAUUSD",m)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid OHLC accepted")
    print("M15/M30: 11 routes, prefix invariance, simultaneous triggers, regime vetoes, partial H4, DST, incomplete ORB, invalid OHLC passed.")


if __name__=="__main__":
    main()
