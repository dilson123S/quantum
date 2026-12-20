"""Expanding-quarter allocation on the 1.3 account, without an order transport."""
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pandas as pd
from specialist_lab.validation import Allocation,BOUNDS,FROZEN,KEY,OLD,OUT as LAB,measurements,block_draw,archive
from .rules import ARMS,BASE,OUT,session

def inputs():
    p=pd.read_pickle(OLD/"opportunity_paths.pkl")
    p["arm"]=p.strategy+"/M"+p.minutes.astype(str)+"/"+p.symbol
    case=p[(p.strategy=="volatility_expansion")&(p.minutes==15)&(p.symbol=="USDJPY")].copy()
    case=case[session(pd.to_datetime(case.signal_ms,unit="ms",utc=True))=="Tokyo"]
    case["arm"]=ARMS[7]
    p=pd.concat([p[p.arm.isin([BASE,*ARMS])],case,pd.read_pickle(OUT/"new_paths.pkl")],ignore_index=True)
    preds=pd.read_pickle(LAB/"models/predictions.pkl")
    p=p.merge(preds[KEY+["contextual_accept"]],on=KEY,how="left",validate="many_to_one")
    p=p[(~p.arm.isin(ARMS[1:3]))|p.contextual_accept.eq(True)]
    b=pd.read_pickle(OLD/"portfolio_b1_paths.pkl").assign(arm=FROZEN)
    return pd.concat([p,b],ignore_index=True)

def run(cost):
    allp=inputs()
    data=allp[allp.cost==cost].copy()
    equity=json.loads((LAB.parents[1]/"evolution/results/observer.json").read_text())["account"]["equity"]
    prior=json.loads((LAB/"specialist_selection.json").read_text())
    targets={"Evolution 1.3":[],**{s:[s] for s in ARMS}}
    for n,size in zip((2,3,5,7,10),(1,3,5,7,9)):targets[f"target {n}"]=list(ARMS[:size])
    targets["adaptive"]=list(ARMS)
    stats=[];ledger=[]
    for capital in (equity,10000.):
        books={k:Allocation(BOUNDS[1],BOUNDS[-1],cost,initial=capital,arm_limits={a:.001 for a in [BASE,*ARMS]}) for k in targets}
        rejects={k:Counter() for k in books}
        quarter={k:[] for k in books}
        for fold in (1,2,3):
            train=allp[(allp.exit_ms<BOUNDS[fold])&(allp.cost==1.5)]
            agg=train.groupby("arm").r.agg(["mean","size"])
            scores=(agg["mean"]*agg["size"]/(20+agg["size"])).to_dict()
            scores[BASE]=prior[str(fold)]["evidence"][BASE]["stress_mean_r"] or 0.
            scores[FROZEN]=0.
            frame=data[data.fold==fold].copy()
            frame["priority"]=frame.arm.map(scores).fillna(0.)
            frame=frame.sort_values(["fill_ms","priority","quality","arm","symbol"],ascending=[True,False,False,True,True])
            for row in frame.itertuples(index=False):
                for k,arms in targets.items():
                    if row.arm not in (BASE,FROZEN):
                        if row.arm not in arms:continue
                        if k=="adaptive" and (scores.get(row.arm,0)<=0 or agg.loc[row.arm,"size"]<30):continue
                    b=books[k];b.advance(row.fill_ms)
                    why=b.consider(row);rejects[k][why]+=1
            for k,b in books.items():
                b.advance(BOUNDS[fold+1]-1)
                assert not b.open and abs(b.equity-b.balance)<.0001
                quarter[k].append(b.balance)
        reference=None
        for k,b in books.items():
            trades=pd.DataFrame(b.closed)
            met,vec=measurements(trades,BOUNDS[1],BOUNDS[-1],tuple(archive.SPECS))
            if reference is None:reference=vec[-1]
            mc=block_draw(*vec,reference)
            stats.append(dict(capital=capital,cost=cost,book=k,dd_pct=b.drawdown*100,delta=met["net_usd"]-sum(reference),**met,
                **mc,quarter_balances=quarter[k],rejections=dict(rejects[k])))
            if cost==1:ledger.append(trades.assign(book=k,capital=capital))
    (OUT/f"books_{cost:g}.json").write_text(json.dumps(stats,indent=2,allow_nan=False))
    if ledger:pd.concat(ledger).to_pickle(OUT/"closes.pkl")
if __name__=="__main__":
    with ProcessPoolExecutor(max_workers=2) as pool:list(pool.map(run,(1.,1.25,1.5,2.)))
