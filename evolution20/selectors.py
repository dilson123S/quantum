"""Paired selector ablation on US SP 500 momentum, keeping the 1.3 account."""
from concurrent.futures import ProcessPoolExecutor
import json
import numpy as np
import pandas as pd
from .portfolio import Allocation,BOUNDS,FROZEN,KEY,OLD,LAB,measurements,archive
from .rules import BASE,OUT,session
ARM="momentum/M15/US SP 500"
def run(cost):
    raw=pd.read_pickle(OLD/"opportunity_paths.pkl")
    raw["arm"]=raw.strategy+"/M"+raw.minutes.astype(str)+"/"+raw.symbol
    rows=raw[raw.arm.isin([BASE,ARM])].merge(pd.read_pickle(LAB/"models/predictions.pkl")[KEY+["contextual_accept","logistic_accept","tree_accept"]],on=KEY,how="left",validate="many_to_one")
    b=pd.read_pickle(OLD/"portfolio_b1_paths.pkl").assign(arm=FROZEN)
    rows=pd.concat([rows,b],ignore_index=True)
    rows["session"]=session(pd.to_datetime(rows.signal_ms,unit="ms",utc=True))
    summary=[]
    for cap in (json.loads((LAB.parents[1]/"evolution/results/observer.json").read_text())["account"]["equity"],10000.):
        names=("technical","contextual","logistic","tree","expanding","rolling90")
        books={k:Allocation(BOUNDS[1],BOUNDS[-1],cost,initial=cap,arm_limits={ARM:.001,BASE:.001}) for k in names}
        stats={k:np.zeros(5) for k in books}
        picks=json.loads((LAB/"specialist_selection.json").read_text())
        for fold in (1,2,3):
            past=rows[(rows.cost==1.5)&(rows.arm==ARM)&(rows.exit_ms<BOUNDS[fold])]
            train={}
            for k,p in [('expanding',past),('rolling90',past[past.signal_ms>=BOUNDS[fold]-90*86400000])]:
                train[k]=(p.r.sum()/(len(p)+20),p.groupby(["regime","session"]).r.agg(["sum","size"]).to_dict("index"))
            sample=rows[(rows.cost==cost)&(rows.fold==fold)].copy()
            sample["priority"]=sample.arm.map({FROZEN:0,BASE:picks[str(fold)]["evidence"][BASE]["stress_mean_r"] or 0,ARM:picks[str(fold)]["evidence"][ARM]["stress_mean_r"] or 0})
            for r in sample.sort_values(["fill_ms","priority","quality","arm","symbol"],ascending=[True,False,False,True,True]).itertuples():
                for k,book in books.items():
                    if r.arm==ARM:
                        accept=True
                        if k in train:
                            mean,cells=train[k];cell=cells.get((r.regime,r.session),dict(sum=0,size=0))
                            accept=(cell["sum"]+20*mean)/(cell["size"]+20)>0
                        elif k!="technical":accept=getattr(r,k+"_accept")==True
                        stats[k][0]+=1
                        if not accept:
                            stats[k][1]+=max(0,r.r);stats[k][2]+=max(0,-r.r);continue
                        stats[k][3]+=1;stats[k][4]+=r.r
                    book.advance(r.fill_ms);book.consider(r)
            for book in books.values():book.advance(BOUNDS[fold+1]-1)
        for k,book in books.items():
            total,forgone,avoided,accepted,net=stats[k]
            summary.append(dict(cost=cost,capital=cap,policy=k,portfolio_net=book.balance-cap,delta_vs_raw=book.balance-books["technical"].balance,
                closes=len(book.closed),dd_pct=100*book.drawdown,opportunities=total,accepted=accepted,forgone_profit_r=forgone,avoided_loss_r=avoided,
                r_per_opportunity=net/total,r_per_accepted=net/accepted if accepted else None))
    (OUT/f"selectors_{cost:g}.json").write_text(json.dumps(summary,indent=2))
if __name__=="__main__":
    with ProcessPoolExecutor(max_workers=2) as pool:list(pool.map(run,(1.,2.)))
