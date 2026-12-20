"""Pair causal signals with strictly later quotes, including a duration-matched random entry."""
import sys,hashlib
from functools import lru_cache
from .archive import STORE
from .feed import *
from .pricing import bracket,settlement,session_ok,prices
from .router import resample,events

@lru_cache(12)
def tape(sym,day):
    p=STORE/f"{sym}_{day}.npz"
    if not p.exists():return None
    with np.load(p) as a:return a["t"]+day,a["b"],a["a"]
def ticks(sym,lo,hi):
    parts=[]
    for d in range(lo//DAY*DAY,hi+1,DAY):
        a=tape(sym,d)
        if a is None:return None
        l,h=np.searchsorted(a[0],[lo,hi+1])
        if h>l:parts.append(tuple(v[l:h] for v in a))
    if not parts:return None
    return parts[0] if len(parts)==1 else tuple(np.concatenate(v) for v in zip(*parts))
def frames(s):
    return pd.read_pickle(STORE/(s+"_M5.pkl"))
def traditional_signals(sym,df,s):
    from evolution.memory import replay
    from strategy_lab.signals import generate
    from evolution20.rules import session
    # H1 terminal rates are bid bars. Use completed available M5 constituents on session boundaries.
    h=df.resample("1h").agg(dict(open="first",high="max",low="min",close="last",spread="last")).dropna()
    h["time"]=h.index.as_unit("ms").asi8;h=h.reset_index(drop=True)
    f=replay.engine.prepare_features(h,s["point"])
    f=f[f.warm & f.gate & f.side.isin([-1,1]) & f.regime.ne("expansión")].copy()
    f["arm"]="B1-NE/60";f["ms"]=f.time;f["dist"]=1.5*f.atr;f["minutes"]=60
    f["strategy"]="B1-NE";f["market"]="traditional";f["symbol"]=sym
    arr=[f]
    if sym in ("US Tech 100","USDJPY"):
        n=30 if sym=="US Tech 100" else 15
        g=generate(resample(df,n),sym,n)
        g=g[g.strategy==("mean_reversion" if n==30 else "volatility_expansion")].copy()
        if n==15:g=g[session(g.index)=="Tokyo"]
        g["ms"]=g.index.as_unit("ms").asi8;g["dist"]=g.stop_distance;g["arm"]=g.strategy+"/M"+str(n)+"/"+sym
        g["market"]="traditional";arr.append(g)
    return pd.concat(arr,ignore_index=True)
def tra_path(row,t,b,a,s,k,gold):
    from evolution.memory import replay
    eng=replay.engine
    side=row["side"];entry=prices(b[0],a[0],k,side,True)+side*s["point"]*k
    step=s["trade_tick_size"];entry=round(entry/step)*step
    b1=row["strategy"]=="B1-NE"
    sl=round(((row["close"] if b1 else entry)-side*row["dist"])/step)*step
    dist=(entry-sl)*side;target=round((entry+side*(2 if b1 else 1.5)*dist)/step)*step
    mark=prices(b[0],a[0],k,side,False)
    if min(side*(mark-sl),side*(target-mark))<max(step,s["trade_stops_level"]*s["point"]):return None
    fee=7*entry*eng.scale(s,entry)/(100*gold)*k;holding=(7*DAY if b1 else 4*3600000)
    trade=dict(fill_ms=int(t[0]),entry_price=entry,side=side,volume=1.)
    adverse=sl-2*side*s["point"]*k
    unit=abs(entry-adverse)*eng.scale(s,adverse)+fee+max(0,-eng.funding(trade,s,int(t[0])+holding,adverse))
    marks=prices(b[1:],a[1:],k,side,False)
    hits=np.flatnonzero(((marks-sl)*side<=0)|((marks-target)*side>=0)|(t[1:]>=min(t[0]+holding,int(END.timestamp()*1000)-300000)))
    if not len(hits):return None
    i=hits[0];r="SL" if (marks[i]-sl)*side<=0 else "TP" if (marks[i]-target)*side>=0 else "TIME"
    px=marks[i]-side*s["point"]*k*{"TP":0,"SL":2,"TIME":1}[r];end=int(t[i+1]);scale=eng.scale(s,px)
    net=side*(px-entry)*scale-fee+eng.funding(trade,s,end,px)
    cost=side*((a[i+1]+b[i+1]-a[0]-b[0])*.5)*scale-net
    return dict(end=end,net=net,cost=cost,reason=r,unit=unit,entry=entry,adverse=min(0,float(np.min((marks[:i+1]-entry)*side*scale-fee)),net))
def labels(sym):
    df=frames(sym);selected=sym not in TRAD
    specs=json.loads((OUT/"valuation.json").read_text());s=specs[sym];rng=np.random.default_rng(26)
    ev=events(df,sym,frames("BTCUSD")) if selected else traditional_signals(sym,df,s)
    if ev.empty:return
    ev=ev[(ev.ms>=int(START.timestamp()*1000))&(ev.ms<int(END.timestamp()*1000))]
    results=[];golds=frames("XAUUSD").close
    # Only close prices known at least one whole M5 bar before the signal enter the fee proxy.
    misses={}; coverage=[]
    for d in pd.date_range(START,END,inclusive="left"):
        a=tape(sym,int(d.timestamp()*1000))
        if a is not None and len(a[0]):
            ret=np.diff(np.log((a[1]+a[2])/2));nz=ret[ret!=0];sg=np.sign(nz)
            spread=a[2]-a[1];gap=np.diff(a[0])/1000
            coverage.append(dict(day=str(d.date()),weekend=d.dayofweek>=5,ticks=len(ret)+1,
                max_gap_s=float(gap.max()) if len(gap) else None,zero_changes=float(np.mean(ret==0)),
                lag1=float(np.corrcoef(ret[:-1],ret[1:])[0,1]) if len(ret)>2 and np.std(ret)>0 else None,
                flip_rate=float(np.mean(sg[1:]!=sg[:-1])) if len(sg)>1 else None,
                ret_p01=float(np.quantile(ret,.01)),ret_p99=float(np.quantile(ret,.99)),volatility=float(np.std(ret)),
                median_spread=float(np.median(spread)),spread_p95=float(np.quantile(spread,.95))))
    for r in ev.sort_values('ms').to_dict('records'):
        ms=int(r["ms"]);day=ms//DAY*DAY
        if ms>=int(END.timestamp()*1000)-300000 or selected and not session_ok(ms):continue
        horizon=(3600000 if selected else 7*DAY if r["strategy"]=="B1-NE" else 4*3600000)
        lo=ms+(30000 if r["strategy"]=="B1-NE" else 1)
        # Avoid cross-split censoring by retaining only fully observed paths.
        hi=min(lo+horizon+(180000 if selected else 3*DAY),int(END.timestamp()*1000)-1)
        a=ticks(sym,lo,hi)
        if a is None or a[0][0]-ms>=180000 or len(a[0])<2:
            misses['no_timely_data']=misses.get('no_timely_data',0)+1;continue
        t,b,ask=a
        offset=int(rng.integers(1,240))*60000
        ctl=ticks(sym,ms+offset,ms+offset+3600000+180000) if selected else None
        gold=float(golds.asof(pd.Timestamp(ms-300000,unit='ms',tz='UTC')))
        for k in (1.,1.5,2.):
            if selected:
                p=bracket(r,b[0],ask[0],s,k)
                if p is None:continue
                v=settlement(p,t[1:],b[1:],ask[1:],int(t[0])+horizon,s,k)
                if not v:continue
                v.update(unit=p["unit"],entry=p["entry"])
                if ctl is not None and ctl[0][0]-ms-offset<180000:
                    ct,cb,ca=ctl;cp=bracket(r,cb[0],ca[0],s,k);j=np.searchsorted(ct,ct[0]+v["end"]-t[0])
                    if cp and j<len(ct):
                        # Control holds for the exact matched duration. A separate protected control preserves the stop.
                        ex=prices(cb[j],ca[j],k,r['side'],False)-r['side']*s['point']*k
                        v["control_r"]=((ex-cp['entry'])*r['side']*s['trade_contract_size']-cp['fee'])/cp['unit']
                        cv=settlement(cp,ct[1:],cb[1:],ca[1:],int(ct[0])+horizon,s,k)
                        if cv:v["protected_control_r"]=cv["net"]/cp["unit"]
            else:
                v=tra_path(r,t,b,ask,s,k,gold)
                if not v:continue
            v.update(ms=ms,fill=int(t[0]),symbol=sym,arm=r["arm"],strategy=r["strategy"],market=r["market"],side=int(r["side"]),stress=k,
                weekend=dt(ms).weekday()>=5,regime="trend" if r.get("eff",0)>.42 else "range",r=v["net"]/v["unit"])
            results.append(v)
    pd.DataFrame(results).to_pickle(OUT/(sym+"_labels.pkl"));publish(sym+"_quality.json",dict(days=coverage,missing=misses))
    print(sym,len(results),flush=True)
if __name__=="__main__":
    from concurrent.futures import ProcessPoolExecutor
    names=sys.argv[1:] or list(CRYPTOS+SYNTH+TRAD)
    with ProcessPoolExecutor(max_workers=3) as pool:list(pool.map(labels,names))
