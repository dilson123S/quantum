"""Reconstruct only the eleven Pullback episodes specified on 6 December."""
import json,math
from contextlib import closing
from datetime import datetime,timedelta,timezone
from functools import lru_cache
import numpy as np
import pandas as pd
from evolution26.feed import mt,dt,bars,ROOT,CRYPTOS
from evolution22.status import readonly
from evolution26.pricing import bracket,settlement
from evolution26.router import events
from evolution26.confirmations import evaluate
from evolution26.market_intelligence import market_frame
from evolution23.lifecycle import PATH,LIVE_DB,authority,profit_actions,profit_structure,context,bars as closed_bars
from evolution.demo_live import CRYPTO_PRIORITY
M=60000
def bog(t):return datetime.fromtimestamp(t/1000,timezone(timedelta(hours=-5))).strftime("%d %H:%M:%S")
def overnight(db,r,raw):
    t=r["entry_deals"][0]
    pack=db.execute("select body from profit_tracks where ticket=?",(t,)).fetchone()
    if not pack:return
    tr=json.loads(pack[0]);last=db.execute("select max(seal) from profit_votes where ticket=?",(t,)).fetchone()[0]
    u=tr["terms"].copy();sym=u["symbol"];end=r["exit_time_ms"];tf=u["tf"]
    data=mt.copy_rates_range(sym,getattr(mt,"TIMEFRAME_H1" if tf==60 else "TIMEFRAME_M"+str(tf)),dt(last-42*tf*M),dt(end))
    native=pd.DataFrame(data);times=native.time*1000+tf*M
    spec=mt.symbol_info(sym);q=mt.copy_ticks_range(sym,dt(last),dt(end+60000),mt.COPY_TICKS_ALL)
    q=q[(q["time_msc"]>last)&(q["ask"]>=q["bid"])&(q["bid"]>0)]
    ts=q["time_msc"]
    if not len(q) or np.diff(np.r_[last,ts]).max()>M:return dict(status="missing_ticks")
    snap=json.loads(db.execute("select body from profit_votes where ticket=? and seal=?",(t,last)).fetchone()[0])
    anchor=mt.copy_ticks_range(sym,dt(snap["quote_ms"]-1000),dt(snap["quote_ms"]+1000),mt.COPY_TICKS_ALL)
    anchor=anchor[anchor["time_msc"]==snap["quote_ms"]]
    if not len(anchor):return dict(status="missing_anchor")
    marks=q["ask"]+snap["ask"]-anchor[-1]["ask"];u["spread"]=snap["ask"]-snap["bid"]
    reports=[];stop=r["packet"]["stop_loss"];step=u["volume"];tp=u["tp"]
    guard=np.flatnonzero((marks>=stop)|(marks<=tp));finish=int(guard[0]) if len(guard) else None
    if finish is None:return dict(status="reference_unresolved")
    for bar in times[(times>last)&(times<ts[finish])]:
        j=int(np.searchsorted(ts,bar,side="right"));w=native[times<=bar].tail(40)
        st=profit_structure(w,-1,tr["level"],u["family"])
        # Volatility uses only observations available before this decision.
        # Underlying profit system uses M5 volatility ratio, reconstructed on this closed bar.
        b=raw.loc[raw.index<pd.Timestamp(bar,unit="ms",tz="UTC")];returns=b.close.pct_change()
        before=returns.iloc[-49:-12].std()
        u["vol_ratio"]=float(returns.tail(12).std()/before) if before>0 else 1
        net=(u["entry"]-marks[j]-u["point"])*u["size"]*step-u["fee"]*step
        vote=profit_actions(st,u,marks[j],stop,net,step,None)
        reports.append(dict(j=j,bar=int(bar),stop=vote["stop"],partial=vote["partial"],actions=vote["actions"],
            invalid=st["invalid"],reversal=st["reversal"],flags=st["flags"]))
    net={}
    for k in "ABCDE":
        sl=stop;vol=step;cash=0.;cur=0;acted=[]
        for d in [*reports,dict(j=finish+1)]:
            j=d["j"];hits=np.flatnonzero((marks[cur:j]>=sl)|(marks[cur:j]<=tp))
            if len(hits):
                ix=cur+hits[0];cash+=vol*((u["entry"]-marks[ix]-(2*u["point"] if marks[ix]>=sl else 0))*u["size"]-u["fee"]);break
            if j>finish:break
            a=d["actions"][k]
            if a=="PROTECT" and d["stop"]<sl:
                sl=d["stop"];acted.append((bog(ts[j]),a,float(sl)))
            if a=="EXIT" or a=="PARTIAL" and vol==step:
                qty=vol if a=="EXIT" else d["partial"];vol-=qty
                cash+=qty*((u["entry"]-marks[j]-u["point"])*u["size"]-u["fee"]);acted.append((bog(ts[j]),a,qty))
                if vol==0:break
            cur=j
        net[k]=dict(net=round(cash,2),actions=acted)
    return dict(last_sealed=bog(last),last_float=snap["mark_net"],bars=len(reports),
        original_level=tr["level"],reversal=sum(r["reversal"] for r in reports),invalidation=sum(r["invalid"] for r in reports),
        both=sum(r["invalid"] and r["reversal"] for r in reports),policies=net,status="reconstructed")

def run():
    assert mt.initialize()
    out=[]
    with closing(readonly(LIVE_DB)) as l,closing(readonly(PATH)) as db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
        authority(l,mt,execution=False)
        for raw, in l.execute("select report from intents where json_array_length(report,'$.entry_deals')>0 order by rowid"):
            r=json.loads(raw);arm=r["candidate"];p=r["packet"];bound=p["bar_close_ms"]
            if "/pullback/" not in arm or bound>1796578200000:continue
            sym=r["symbol"];sig=src.execute("select features,vote from signals where arm=? and ms=?",(arm,bound)).fetchone()
            f,v=map(json.loads,sig);side=int(f["side"]);tf=int(f["minutes"]);entry=r["entry_time_ms"];risk=p["risk"];net=r["diagnostics"]["realized_net"]
            end=max(bound+2*tf*M,r["exit_time_ms"] or bound)
            raw={s:bars(s,mt.TIMEFRAME_M5,dt(bound-6*86400000),dt(end)) for s in CRYPTOS}
            frame=market_frame(raw,bound);ctx=frame["instruments"][sym]
            probe=v.get("shadow_confirmations") or evaluate(f,raw[sym],raw["BTCUSD"],frame)
            m=probe["measurements"];spec=mt.symbol_info(sym);px=r["diagnostics"]["executed_price"]
            op=dict(arm=arm,signal=r["signal"],side=side,entry_time=bog(entry),entry=px,SL=p["stop_loss"],TP=p["take_profit"],
                net=net,risk=risk,R=net/risk if net is not None else None,exit=r.get("close_basis"),H4=f["context"],
                H4_quality=None,eff=f["eff"],atr=f["atr"],depth=m.get("pullback_depth_atr"),phase=ctx["phase_metrics"],
                resumed=probe["specialized"].get("resumed"),structure=probe["structure"],aligned=probe["confirmations"],
                room=m.get("target_room_r"),spread_stop=r["diagnostics"]["spread"]/abs(px-p["stop_loss"]),expected_r=v.get("expected_r"),
                btc=frame["instruments"]["BTCUSD"]["momentum"],breadth=frame["breadth"],relative=ctx["relative_btc"],correlations=frame["correlations"][sym])
            # Search only the next two native closes for independently authorized, observed events.
            op["alternatives"]=[dict(arm=a,when=bog(ms),id=i) for a,ms,i in src.execute("select arm,ms,id from signals where symbol=? and ms between ? and ? and reason='natural' order by ms,arm",
                (sym,bound,bound+2*tf*M)) if a!=arm and a in CRYPTO_PRIORITY[sym]]
            from evolution26.router import resample
            h4=resample(raw[sym],240).loc[:pd.Timestamp(bound,unit="ms",tz="UTC")]
            op["H4_quality"]=float(side*(h4.close.iloc[-1]-h4.close.iloc[-7])/max(1e-12,h4.close.diff().abs().tail(6).sum()))
            if bound in (1796529900000,1796531400000,1796533200000):op["overnight"]=overnight(db,r,raw[sym])
            out.append(op)
    (ROOT/"evolution23/results/entry_cases_20261206.json").write_text(json.dumps(out,indent=2,allow_nan=False,default=lambda x:x.item()),"utf8")
    for a in out:print(a["arm"],a["entry_time"],a["net"],round(a["R"] or 0,3),a["phase"].get("phase"),a["resumed"],round(a["room"],2),len(a["alternatives"]),a.get("overnight",""))
if __name__=="__main__":run()

