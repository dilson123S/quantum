"""Reduced-risk comparisons using the frozen shared-book allocator and tick archive."""
from collections import Counter
import json
import pandas as pd
from .validation import Allocation, BOUNDS, FROZEN, OUT, KEY, load_inputs

ARM="mean_reversion/M30/US Tech 100"

def run():
    state=json.loads((OUT.parents[1]/"evolution/results/observer.json").read_text())
    if state["connection"]!="Deriv-Demo":raise ValueError("demo equity unavailable")
    equity=state["account"]["equity"]
    paths=load_inputs(1.,False)
    forecasts=pd.read_pickle(OUT/"models/predictions.pkl")
    paths=paths[paths.arm.isin([FROZEN,ARM])].merge(forecasts[KEY+["contextual_accept","logistic_accept","tree_accept"]],on=KEY,how="left",suffixes=("_old",""))
    picks=json.loads((OUT/"specialist_selection.json").read_text())
    result=[]
    for initial in sorted({10000.,equity}):
        for policy in ("B1","technical","contextual","logistic","tree"):
            book=Allocation(BOUNDS[1],BOUNDS[-1],1.,initial=initial,arm_limits={ARM:.001})
            reasons=Counter(); rejected=[]
            for fold in (1,2,3):
                sample=paths[paths.fold==fold].copy()
                sample["priority"]=sample.arm.map({ARM:picks[str(fold)]["evidence"][ARM]["stress_mean_r"] or 0.}).fillna(0.)
                for row in sample.sort_values(["fill_ms","priority","quality","arm","symbol"],ascending=[True,False,False,True,True]).itertuples():
                    if row.arm==ARM and policy=="B1":continue
                    if row.arm==ARM and policy!="technical" and getattr(row,policy+"_accept")!=True:
                        rejected.append(row.r);continue
                    book.advance(row.fill_ms)
                    reasons[book.consider(row)]+=1
                book.advance(BOUNDS[fold+1]-1)
                assert not book.open and abs(book.balance-book.equity)<.00001
            spec=[r for r in book.closed if r["arm"]==ARM]
            result.append(dict(initial=initial,policy=policy,n=len(book.closed),specialist_closes=len(spec),
                net=book.balance-initial,dd_pct=book.drawdown*100,peak_reserved_pct=book.peak_risk*100,
                exclusions=dict(reasons),rejected_profit_r=sum(max(0,r) for r in rejected),
                avoided_loss_r=-sum(min(0,r) for r in rejected)))
    (OUT/"pilot13_replay.json").write_text(json.dumps(dict(equity_asof=state["at_utc"],rows=result),indent=2))

if __name__=="__main__":run()
