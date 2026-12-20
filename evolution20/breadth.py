"""One breadth sensitivity: liquid session impulses and pullbacks, with a causal cost ceiling."""
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
import json
import numpy as np
import pandas as pd
from .portfolio import inputs,Allocation,BOUNDS,FROZEN,OLD,LAB,KEY,measurements,block_draw,archive
from .rules import ARMS,BASE,OUT,session

def run(cost):
    d=inputs()
    raw=pd.read_pickle(OLD/"opportunity_paths.pkl")
    raw=raw[(raw.cost==cost)&raw.fold.ge(1)&raw.minutes.isin((15,30))&raw.symbol.isin(("EURUSD","GBPUSD","USDJPY","XAUUSD","XAGUSD"))&
            raw.strategy.isin(("momentum","pullback","compression_breakout","volatility_expansion"))].copy()
    raw["session"]=session(pd.to_datetime(raw.signal_ms,unit="ms",utc=True))
    raw=raw[raw.session.isin(["London","overlap","New York"])]
    # For all alternatives use only the bid/ask at entry and stop width known at the decision.
    from strategy_lab.market import quote_at
    raw=raw.sort_values(["symbol","signal_ms"])
    cache={}
    keep=[]
    for r in raw.itertuples():
        k=(r.symbol,r.signal_ms)
        if k not in cache:cache[k]=quote_at(*k)
        q=cache[k];keep.append(q is not None and (q[2]-q[1])*cost<=.12*r.stop_distance)
    raw=raw[keep].copy()
    raw["arm"]="liquid/"+raw.strategy+"/M"+raw.minutes.astype(str)+"/"+raw.symbol
    full=pd.concat([d[(d.cost==cost)&d.fold.ge(1)],raw],ignore_index=True)
    sets={5:("EURUSD",),7:("EURUSD","GBPUSD","USDJPY"),10:("EURUSD","GBPUSD","USDJPY","XAUUSD","XAGUSD")}
    outs=[];closes=[]
    eq=json.loads((LAB.parents[1]/"evolution/results/observer.json").read_text())["account"]["equity"]
    picks=json.loads((LAB/"specialist_selection.json").read_text())
    for cap in (eq,10000.):
        books={k:Allocation(BOUNDS[1],BOUNDS[-1],cost,initial=cap,arm_limits={a:.001 for a in full.arm.unique() if a!=FROZEN}) for k in ["control","SP + Tokyo",5,7,10]}
        skips={k:Counter() for k in books}
        for fold in (1,2,3):
            g=full[full.fold==fold].copy();pr=picks[str(fold)]["evidence"]
            g["priority"]=g.arm.map({a:v["stress_mean_r"] or 0. for a,v in pr.items()}).fillna(0.)
            for r in g.sort_values(["fill_ms","priority","quality","arm","symbol"],ascending=[True,False,False,True,True]).itertuples():
                for k,b in books.items():
                    if r.arm not in (FROZEN,BASE):
                        if k=="control":continue
                        if k=="SP + Tokyo" and r.arm not in (ARMS[1],ARMS[7]):continue
                        if isinstance(k,int) and r.arm.startswith("liquid/") and r.symbol not in sets[k]:continue
                    b.advance(r.fill_ms);skips[k][b.consider(r)]+=1
            for b in books.values():b.advance(BOUNDS[fold+1]-1)
        ref=None
        for k,b in books.items():
            t=pd.DataFrame(b.closed);met,vec=measurements(t,BOUNDS[1],BOUNDS[-1],tuple(archive.SPECS))
            if ref is None:ref=vec[-1]
            book=str(k) if isinstance(k,str) else f"breadth {k}"
            outs.append(dict(book=book,cost=cost,capital=cap,**met,delta=met["net_usd"]-sum(ref),dd_pct=b.drawdown*100,
                rejections=dict(skips[k]),**block_draw(*vec,ref)))
            if cost==1:closes.append(t.assign(book=book,capital=cap))
    (OUT/f"breadth_{cost:g}.json").write_text(json.dumps(outs,indent=2))
    if closes:pd.concat(closes).to_pickle(OUT/"breadth_closes.pkl")
if __name__=="__main__":
    with ProcessPoolExecutor(max_workers=2) as pool:list(pool.map(run,(1.,1.25,1.5,2.)))
