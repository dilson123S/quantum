"""Targeted verification of recorded spreads, forecasts, and pre-fill invalidations."""
from contextlib import closing
from collections import defaultdict
import json
from statistics import mean
import numpy as np
from evolution26.feed import connected,mt,dt
from evolution26.pricing import bracket
from evolution26.confirmations import timing_paths
from evolution22.status import readonly
from evolution.demo_live import LIVE_DB
from .mastery import OUT
from . import lifecycle as life


def stats(rows):
    pred=[r["prediction"] for r in rows];obs=[r["observed_r"] for r in rows]
    pairs=[(a["prediction"],b["prediction"]) for a in rows for b in rows if a["observed_r"]>0>b["observed_r"]]
    return dict(n=len(rows),mean_forecast=mean(pred),mean_realized=mean(obs),
                bias_observed_minus_forecast=mean(obs)-mean(pred),mae=mean(abs(y-x) for x,y in zip(pred,obs)),
                auc=mean((a>b)+.5*(a==b) for a,b in pairs) if pairs else None,
                positive_negative_pairs=len(pairs),mean_uncertainty=mean(r["uncertainty"] for r in rows))


def run():
    cases=json.loads((OUT/"mastery_22.json").read_text(encoding="utf8"))
    rows=[]
    with connected(),closing(readonly(LIVE_DB)) as live,closing(readonly(OUT/"experience.sqlite3")) as mem:
        for case in cases:
            f=case["technical"];symbol=f["symbol"];spec=mt.symbol_info(symbol);side=f["side"]
            row=live.execute("select report from intents where signal=?",(case["key"],)).fetchone()
            demo=case["origin"]=="demo";p=json.loads(row[0])["packet"] if demo else None
            e=case["entry"];t=case["source_seal"];stop=case["prices"]["stop"]
            q=mt.copy_ticks_range(symbol,dt(t-35000),dt(max(e,t)+2000),mt.COPY_TICKS_ALL)
            def quote(at):
                if q is None:return None
                valid=q[(q["time_msc"]<=at)&(q["time_msc"]>=at-30000)&(q["bid"]>0)&(q["ask"]>=q["bid"])]
                if not len(valid):return None
                x=valid[-1];return dict(ms=int(x["time_msc"]),bid=float(x["bid"]),ask=float(x["ask"]),lag_ms=at-int(x["time_msc"]))
            before=quote(t);near=quote(e);pre=None
            if before:
                geom=bracket(f,before["bid"],before["ask"],spec._asdict(),1)
                if geom:pre=(before["ask"]-before["bid"])/abs(before["ask" if side==1 else "bid"]-geom["stop"])
            ratio=p["spread"]/abs(p["requested_price"]-stop) if demo else None
            eligible=mem.execute("select eligible,reason from experiences where source='evolution' and id=?",(case["key"],)).fetchone()
            frame=case.get("contemporaneous_frame") or {}
            decision_quote=frame.get("quotes",{}).get(symbol)
            record=dict(sealed_quote=decision_quote,archived_preorder_quote=quote(int(p["received_ms"])) if p else None,key=case["key"],arm=f["arm"],origin=case["origin"],bar_ms=f["ms"],source_seal=t,
                legacy_ratio=case["checks"]["measurements"]["spread_stop"],prior_quote_reconstructed=before,
                prior_ratio=pre,preorder_ratio=ratio,preorder_received_ms=p["received_ms"] if p else None,
                preorder_spread=p["spread"] if p else None,requested_entry=p["requested_price"] if p else None,
                stop=stop,fill=case["prices"]["entry"] if demo else None,prior_spread_over_fill_distance=case["spread_stop"] if demo else None,
                virtual_entry_ratio=case["spread_stop"] if not demo else None,fill_quote_proxy=near if demo else None,
                broker_fill_spread=None,observed_r=case["net_r"],net=case["net"],prediction=case["vote"]["expected_r"],
                uncertainty=case["vote"]["uncertainty"],eligible=bool(eligible and eligible[0] and demo))
            if any(v["reason"] in ("invalid_bracket","stop_crossed_before_fill","target_crossed_before_fill","requested_price_outside_bracket") for v in case["alternatives"].values()):
                ticks=mt.copy_ticks_range(symbol,dt(e-1000),dt(e+3660000),mt.COPY_TICKS_ALL)
                ticks=ticks[(ticks["bid"]>0)&(ticks["ask"]>=ticks["bid"])]
                b,btc=[life.bars(s,f["ms"],e+3660000) for s in (symbol,"BTCUSD")]
                from functools import lru_cache
                @lru_cache(None)
                def ctx(at):return life.context(b,btc,at,side)
                fixed=timing_paths(ticks,f,case["prices"],case["checks"],spec,e,e+3600000,ctx)
                record["invalidations"]={k:v for k,v in fixed.items() if case["alternatives"][k]["reason"] in ("invalid_bracket","stop_crossed_before_fill","target_crossed_before_fill","requested_price_outside_bracket")}
            rows.append(record)
    summary={}
    for name,field,subset in [("demo_preorden","preorder_ratio",[x for x in rows if x["origin"]=="demo"]),
        ("virtual_entrada","virtual_entry_ratio",[x for x in rows if x["origin"]!="demo"]),
        ("demo_predecision_reconstruida","prior_ratio",[x for x in rows if x["origin"]=="demo"]),
        ("virtual_predecision_reconstruida","prior_ratio",[x for x in rows if x["origin"]!="demo"])]:
        valid=[x for x in subset if x[field] is not None];vetos=[x for x in valid if x[field]>.1+1e-12]
        summary[name]=dict(n=len(valid),veto=len(vetos),avoided_r=-sum(min(0,x["observed_r"]) for x in vetos),
            sacrificed_r=sum(max(0,x["observed_r"]) for x in vetos),delta=sum(-x["net"] for x in vetos) if name.startswith("demo") else None)
    demo=[x for x in rows if x["origin"]=="demo"];by_arm=defaultdict(list)
    for r in demo:by_arm[r["arm"]].append(r)
    result=dict(rows=rows,spread=summary,ai=dict(demo=stats(demo),eligible=stats([r for r in demo if r["eligible"]]),
            hypothetical=stats([r for r in rows if r["origin"]!="demo"]),specialists={k:stats(v) for k,v in by_arm.items()}))
    (OUT/"precision_22.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps({k:v for k,v in result.items() if k!="rows"},indent=2))
if __name__=="__main__":run()
