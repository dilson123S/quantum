"""One bounded walk-forward pass with pooled capital and a separate calendar-day extension."""
from .data import *
from .specialists import ENTRIES,EXITS,path,fit,vote,features,context
from evolution26 import validation as val
from evolution26.router import events
from evolution26.pricing import session_ok
import hashlib
import pickle
FOLDS=((21,28),(28,42),(42,56),(56,57))
def crypto():
    allrows=[]
    for s in PAIR:
        ev=events(frame(s),s,frame("BTCUSD"))
        for r in ev[(ev.arm==s+"/pullback/M15")&(ev.ms>=MS)&(ev.ms<FINAL)].to_dict("records"):
            ms=r["ms"]
            if not session_ok(ms):continue
            arr=ticks(s,ms+1,min(ms+65*60000,FINAL-1))
            if arr is None or len(arr[0])<2 or arr[0][0]-ms>=180000:continue
            x=features(r,context(frame("BTCUSD"),ms),context(frame("ETHUSD"),ms))
            for k in KS:
                paths={e:path(r,*arr,k,e) for e in ENTRIES}
                if paths["NOW"]:
                    allrows.append(dict(r,x=x.tolist(),stress=k,paths=paths,mature=max(p["end"] for p in paths.values() if p)))
    return allrows
def traditional():
    rows=[]
    for s in TRAD:
        base=pd.read_pickle(OLD/(s+"_labels.pkl"))
        rows.extend(base.to_dict("records"))
        ev=labels.traditional_signals(s,frame(s),SPEC[s])
        for r in ev[(ev.ms>=MS+21*DAY)&(ev.ms<FINAL)].to_dict("records"):
            ms=r["ms"];old=ms<STOP
            labels.END=pd.Timestamp(STOP if old else FINAL,unit="ms",tz="UTC")
            lo=ms+(30000 if r["strategy"]=="B1-NE" else 1)
            a=ticks(s,lo,min(STOP-1 if old else FINAL-1,lo+(10*DAY if r["strategy"]=="B1-NE" else 4*3600000+3*DAY)))
            if a is None or len(a[0])<2 or a[0][0]-ms>=180000:continue
            gold=frame("XAUUSD").close.asof(pd.Timestamp(ms-300000,unit="ms",tz="UTC"))
            for k in ((1.25,) if old else KS):
                v=labels.tra_path(r,*a,SPEC[s],k,gold)
                if v:rows.append(dict(r,**{**v,"stress":k,"fill":int(a[0][0]),"r":v["net"]/v["unit"]}))
    return pd.DataFrame(rows)
def setup():
    val.STOP=FINAL;val.tape=tape;val.ticks=ticks;val.frames=frame
    series=pd.concat({s:frame(s).close.resample("1h").last() for s in (*PAIR,*TRAD)},axis=1).pct_change(fill_method=None)
    return {d:series.loc[(series.index<pd.Timestamp(d,unit="ms",tz="UTC"))&(series.index>=pd.Timestamp(d-7*DAY,unit="ms",tz="UTC"))].corr(min_periods=48) for d in range(MS,FINAL,DAY)}
def build():
    rows=crypto()
    save("live_models.json",{s:fit([r for r in rows if r["symbol"]==s and r["stress"]==1],FINAL) for s in PAIR})
    base=traditional();corr=setup()
    equity=json.loads((OUT/"cost_evidence.json").read_text())["equity"]
    metrics=[];ledger=[];predictions=[];models={};comp=[];autopsy=[];policy=[]
    for first,last in FOLDS:
        lo=MS+first*DAY;hi=MS+last*DAY
        m={s:fit([r for r in rows if r["symbol"]==s and r["stress"]==1],lo) for s in PAIR}
        models[first]=m
        for k in KS:
            subset=[r for r in rows if lo<=r["ms"]<hi and r["stress"]==k]
            variants={"original":[],"AI":[]}
            for r in subset:
                s=r["symbol"];v=vote(m[s],r["x"]);x=r["paths"]["NOW"]
                if k==1:
                    predictions.append(dict(fold=first,ms=r["ms"],symbol=s,weekend=r["weekend"],eff=r["eff"],vol=r["vol"],spread_points=r["spread_points"],**v))
                    for e,p in r["paths"].items():
                        for ex in EXITS:
                            policy.append(dict(fold=first,ms=r["ms"],symbol=s,entry=e,exit=ex,filled=bool(p),net_r=p["alts"][ex]["net"]/p["unit"] if p else 0))
                for kind,entry,ex in (("original","NOW","HOLD"),("AI",v["action"],v["exit"])):
                    p=r["paths"].get(entry)
                    if not p:continue
                    a=p["alts"][ex]
                    variants[kind].append(dict(symbol=s,arm=r["arm"],market="crypto",ms=r["ms"],fill=p["fill"],unit=p["unit"],side=r["side"],stress=k,entry=p["entry"],**{z:a[z] for z in ("end","cost","net")},r=a["net"]/p["unit"],reason=p["reason"]))
                if first==42 and k==1:
                    autopsy.append(dict(symbol=s,fill=x["fill"],ms=r["ms"],weekend=r["weekend"],side=r["side"],reason=x["reason"],mfe_r=x["favorable"]/x["unit"],mae_r=x["adverse"]/x["unit"],net_r=x["r"],cost_r=x["cost"]/x["unit"],eff=r["eff"],vol=r["vol"],z=r["z"],cost_flipped=x["net"]<=0<x["net"]+x["cost"],gave_back_profit=x["net"]<0 and x["favorable"]>.5*x["unit"],regime=r["context"],btc=r["x"][6],eth=r["x"][7]))
            b,_=val.fold_close(base[(base.ms>=lo)&(base.ms<hi)&(base.stress==k)].reset_index(drop=True),hi)
            for kind,arr in variants.items():
                d=pd.DataFrame(arr,columns=["symbol","arm","market","ms","fill","unit","side","stress","entry","end","cost","net","r","reason"])
                d,_=val.fold_close(d,hi)
                for cap in dict.fromkeys((equity,10000.,20000.)):
                    for rate in (.0005,.001):
                        baseline,bday,bcl=val.sim(b,cap,rate,999,lo,hi,corr)
                        for names in ((PAIR[0],),(PAIR[1],),PAIR):
                            g=d[d.symbol.isin(names)]
                            for combined in (False,True):
                                book=("B+" if combined else "")+"+".join(names)
                                rows_book=pd.concat([b,g],ignore_index=True) if combined else g
                                st,day,cl=val.sim(rows_book,cap,rate,999,lo,hi,corr)
                                tag=dict(fold=first,stress=k,capital=cap,rate=rate,book=book,variant=kind)
                                metrics.append(dict(**tag,**st,increment=st["net"]-baseline["net"] if combined else None,base_net=baseline["net"],displaced=len(set(zip(bcl.symbol,bcl.arm,bcl["fill"]))-set(zip(cl.symbol,cl.arm,cl["fill"]))) if combined else None,**(val.sample(day,cap,bday) if last-first>=3 else {})))
                                if cap==equity and rate==.0005 and k==1:
                                    ledger.extend(cl.merge(rows_book[["symbol","arm","fill","ms"]],on=["symbol","arm","fill"],validate="one_to_one").assign(**tag).to_dict("records"))
    save("walk_models.json",models)
    live={s:fit([r for r in rows if r["symbol"]==s and r["stress"]==1],FINAL) for s in PAIR}
    save("live_models.json",live)
    for name,data in (("portfolios",metrics),("predictions",predictions),("ledger",ledger),("policies",policy)):
        pd.DataFrame(data).to_csv(OUT/(name+".csv"),index=False)
    L=pd.DataFrame(ledger)
    single=L[(L.fold==42)&(L.variant=="original")&(L.book==L.symbol)]
    audit=single.merge(pd.DataFrame(autopsy),on=["symbol","ms","fill"],validate="one_to_one")
    audit.to_csv(OUT/"trade_diagnosis.csv",index=False)
if __name__=="__main__":build()

