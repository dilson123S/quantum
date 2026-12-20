"""Export counts including zero-market-days and check against the deployed baseline replay."""
import hashlib
import json
import platform
import pandas as pd
import numpy as np
from .portfolio import inputs,BOUNDS,LAB
from .rules import OUT,session,ARMS
from specialist_lab.validation import market_days,archive
def run():
    rows=pd.concat([pd.read_json(f) for f in OUT.glob("books_*.json")],ignore_index=True)
    check=pd.DataFrame(json.loads((LAB/"pilot13_replay.json").read_text())["rows"]).query("policy=='technical'")
    for b in check.itertuples():
        r=rows[(rows.capital==b.initial)&(rows.cost==1)&(rows.book=="Evolution 1.3")].iloc[0]
        assert r.n==b.n and abs(r.net_usd-b.net)<.001 and abs(r.dd_pct-b.dd_pct)<.001
    assert len(rows)==16*4*2 and (rows.replications==10000).all()
    extras=pd.concat([pd.read_json(f) for f in OUT.glob("breadth_*.json")],ignore_index=True)
    assert len(extras)==40
    rows=pd.concat([rows,extras],ignore_index=True)
    rows.to_csv(OUT/"ranking.csv",index=False)
    trades=pd.concat([pd.read_pickle(OUT/f) for f in ("closes.pkl","breadth_closes.pkl")]);t=pd.to_datetime(trades.fill_ms,unit="ms",utc=True)
    trades["date"]=t.dt.strftime("%Y-%m-%d");trades["week"]=t.dt.strftime("%G-W%V");trades["month"]=t.dt.strftime("%Y-%m");trades["session"]=session(t)
    covered=sorted(pd.Timestamp(d*86400000,unit="ms",tz="UTC").strftime("%Y-%m-%d") for d in market_days(tuple(sorted(archive.SPECS))) if BOUNDS[1]//86400000<=d<BOUNDS[-1]//86400000)
    counts=[]
    for (cap,k),g in trades.groupby(["capital","book"]):
        for col in ("date","week","month","symbol","arm","session"):
            d=g.groupby(col).net.agg(["size","sum"])
            if col=="date":d=d.reindex(covered,fill_value=0)
            if col in ("week","month"):
                fmt="%G-W%V" if col=="week" else "%Y-%m"
                d=d.reindex(pd.to_datetime(covered).strftime(fmt).unique(),fill_value=0)
            counts.extend(dict(capital=cap,book=k,dimension=col,key=idx,closes=int(r["size"]),net_usd=r["sum"]) for idx,r in d.iterrows())
    pd.DataFrame(counts).to_csv(OUT/"frequency.csv",index=False)
    p=inputs().query("cost==1 and fold>=1").copy()
    p["session"]=session(pd.to_datetime(p.signal_ms,unit="ms",utc=True))
    p["cost_r"]=(p.gross-p.net)/p.unit_risk
    p.groupby(["arm","regime","session"]).agg(n=("r","size"),mean_net_r=("r","mean"),mean_cost_r=("cost_r","mean"),mean_mfe_r=("mfe_r","mean"),mean_mae_r=("mae_r","mean")).to_csv(OUT/"opportunity_diagnostics.csv")
    hashes={}
    for f in [*OUT.parent.glob("*.py"),*OUT.glob("books_*.json"),*OUT.glob("breadth_*.json"),*OUT.glob("selectors_*.json"),
              OUT/"prior.json",OUT/"new_paths.pkl",OUT/"universe.csv",OUT/"external_ticks.json",OUT/"external_closes.pkl",
              OUT/"closes.pkl",OUT/"breadth_closes.pkl",OUT/"frequency.csv",OUT/"ranking.csv",LAB/"models/predictions.pkl"]:
        hashes[str(f.relative_to(OUT.parents[1]))]=hashlib.sha256(f.read_bytes()).hexdigest()
    (OUT/"manifest.json").write_text(json.dumps(dict(python=platform.python_version(),pandas=pd.__version__,numpy=np.__version__,seed=120312,sha256=hashes),indent=2))
if __name__=="__main__":run()
