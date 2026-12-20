"""Integrity checks for reusable historical shared-account validation."""
import json
import numpy as np
import pandas as pd
from specialist_lab.validation import OUT, FROZEN, PAIRED, COSTS, BOUNDS, KEY, market_days


def main():
    d=pd.read_pickle(OUT/"specialist_shared_closes.pkl")
    states=pd.read_json(OUT/"specialist_shared_states.json")
    stats=pd.read_csv(OUT/"specialist_shared.csv")
    mc=pd.read_csv(OUT/"specialist_shared_mc.csv")
    attr=pd.read_csv(OUT/"specialist_shared_attribution.csv")
    picks=json.loads((OUT/"specialist_selection.json").read_text())
    assert len(PAIRED)==13 and len(set(PAIRED))==13
    assert set(stats.cost)==set(COSTS)
    assert set(stats.period)=={"walk_forward","final","fold_1","fold_2"}
    assert set("plus:"+a for a in PAIRED)<=set(stats.book)
    assert not d.duplicated(["book","cost","arm","symbol","signal_ms"]).any()
    np.testing.assert_allclose(d.net,d.gross-d.spread-d.slip-d.fee+d.swap,atol=1e-7)
    np.testing.assert_allclose(d.r,d.net/d.reserved,atol=1e-8)
    assert ((d.signal_ms<=d.fill_ms)&(d.fill_ms<=d.exit_ms)&(d.volume>0)&(d.reserved>0)).all()
    assert (states.peak_reserved_pct<=.75+1e-7).all()
    for (cost,name),group in d.groupby(["cost","book"]):
        s=states[(states.cost==cost)&(states.book==name)].sort_values("fold")
        assert len(s)==3
        for r in s.itertuples():
            earlier=group[group.exit_ms<BOUNDS[int(r.fold)+1]]
            quarter=earlier[earlier.signal_ms>=BOUNDS[int(r.fold)]]
            assert abs(10000+earlier.net.sum()-r.balance)<1e-5
            assert r.proposals==len(quarter)+sum(r.rejections.values())
        for _,rows in group.sort_values("fill_ms").groupby("symbol"):
            assert (rows.signal_ms.values[1:]>rows.exit_ms.values[:-1]).all()
        if name=="walk_forward_selected":
            for f in (1,2,3):
                sub=group[group.signal_ms.between(BOUNDS[f],BOUNDS[f+1]-1)]
                assert set(sub.arm)<=set(picks[str(f)]["arms"]+[FROZEN])
    assert (mc.replications==10000).all() and (attr.replications==10000).all()
    assert (mc.delta_p05_usd<=mc.delta_p95_usd).all()
    assert (stats.market_days<=stats.calendar_days).all()
    assert (stats.market_days_in_entry_windows<=stats.market_days).all()
    for row in attr.itertuples():
        pair=stats[(stats.cost==row.cost)&(stats.period==row.period)].set_index("book")
        assert abs(pair.loc[row.treatment,"net_usd"]-pair.loc[row.control,"net_usd"]-row.net_incremental_usd)<1e-7
    print("Verified",len(PAIRED),"specialists,",len(d),"allocated scenario closures,",len(mc),"paired Monte Carlo distributions,",len(attr),"within-policy contrasts.")


if __name__=="__main__":
    main()
