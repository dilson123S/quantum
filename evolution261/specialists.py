"""Two frozen technical references and a separately versioned, consultative challenger."""
import hashlib,json
import numpy as np
import pandas as pd
from evolution26.pricing import bracket,settlement
from evolution26.exits import alternatives
from .data import SPEC
ENTRIES=("NOW","CONFIRM","RETEST","BETTER")
EXITS=("HOLD","EARLY15","TIME30","PROTECT","TRAIL","INVALIDATE")
def context(frame,ms):
    cutoff=pd.Timestamp(ms-300000,unit="ms",tz="UTC")
    if frame.empty:raise ValueError("context bars unavailable")
    closes=frame.loc[:cutoff,"close"].tail(13)
    if len(closes)<13 or cutoff-closes.index[-1]>pd.Timedelta(minutes=5):return 0.
    return float(np.clip(100*(closes.iloc[-1]/closes.iloc[0]-1),-5,5))
def features(r,btc,eth):
    return np.array([1,r["eff"],min(r["vol"],4),np.clip(r["z"]*r["side"],-4,4),int(r["weekend"]),
        np.clip(r["spread_points"]*SPEC[r["symbol"]]["point"]/r["dist"],0,2),r["side"]*btc,r["side"]*eth],float)
def trigger(t,b,a,r,mode):
    if mode=="NOW":return 0
    mid=(a+b)*.5;movement=(mid-mid[0])*r["side"]/r["dist"]
    pull=np.minimum.accumulate(movement)
    condition={"CONFIRM":movement>=.15,"BETTER":movement<=-.15,"RETEST":(pull<=-.15)&(movement>=0)}[mode]
    ix=np.flatnonzero(condition & (t<=t[0]+300000))
    if not len(ix):return None
    # Detect on one tick; execute on a strictly later timestamp within the waiting window.
    i=t.searchsorted(t[ix[0]]+1)
    if i<len(t) and t[i]<=t[0]+300000:return i
def entry_plan(r,t,b,a,k,mode):
    s=SPEC[r["symbol"]];i=trigger(t,b,a,r,mode)
    if i is None:return None
    p=bracket(r,b[i],a[i],s,k);orig=bracket(r,b[0],a[0],s,k)
    if not p or not orig:return None
    side=r["side"]
    if side*(p["stop"]-orig["stop"])<0:
        p["stop"]=orig["stop"]
        if side*((b[i] if side==1 else a[i])-p["stop"]) < max(s["trade_tick_size"],s["trade_stops_level"]*s["point"]):return None
        p["unit"]=(abs(p["entry"]-p["stop"])+2*s["point"]*k)*s["trade_contract_size"]+p["fee"]
    return i,p
def path(r,t,b,a,k,mode):
    resolved=entry_plan(r,t,b,a,k,mode)
    if resolved is None:return None
    i,p=resolved;s=SPEC[r["symbol"]]
    expiry=int(t[0])+3600000
    j=t.searchsorted(t[i]+1)
    v=settlement(p,t[j:],b[j:],a[j:],expiry,s,k)
    if not v:return None
    alts=alternatives(p,t[i:],b[i:],a[i:],int(t[i]),v,s,k)
    return dict(v,fill=int(t[i]),entry=p["entry"],unit=p["unit"],r=v["net"]/p["unit"],alts=alts)
def fit(rows,cut):
    eligible=[r for r in rows if r["mature"]<cut and r["paths"]["NOW"]]
    if len(eligible)<25:return None
    X=np.array([r["x"] for r in eligible]);v=[r["paths"]["NOW"] for r in eligible]
    Y=np.array([[p["r"],float(p["favorable"]>=.5*p["unit"]),float(p["reason"]=="SL"),float(p["reason"]=="TP")] for p in v])
    # Ablate external features on a purged, chronological development split.
    split=eligible[int(.7*len(eligible))]["ms"];tr=np.array([r["mature"]<split for r in eligible]);va=np.array([r["ms"]>=split for r in eligible])
    def solve(x,y):
        pen=np.eye(x.shape[1])*10;pen[0,0]=.1
        return np.linalg.solve(x.T@x+pen,x.T@y)
    scores={}
    for n in (6,7,8):
        yhat=X[va,:n]@solve(X[tr,:n],Y[tr])
        scores[n]=float(np.mean((yhat-Y[va])**2))
    n=min(scores,key=scores.get);beta=solve(X[:,:n],Y)
    # Select one entry, then one exit, on mature development observations only.
    def utility(values):
        a=np.array(values);return float(a.mean()-a.std()/np.sqrt(len(a)))
    entry_scores={e:utility([r["paths"][e]["r"] if r["paths"][e] else 0 for r in eligible]) for e in ENTRIES}
    entry=max(ENTRIES,key=entry_scores.get)
    exit_scores={e:utility([p["alts"][e]["net"]/p["unit"] if (p:=r["paths"][entry]) else 0 for r in eligible]) for e in EXITS}
    model=dict(cut=cut,n=len(X),features=n,beta=beta.tolist(),noise=float(np.std(Y[:,0]-X[:,:n]@beta[:,0])),context_mse=scores,entry=entry,exit=max(EXITS,key=exit_scores.get),entry_scores=entry_scores,exit_scores=exit_scores)
    model["version"]=hashlib.sha256(json.dumps(model,sort_keys=True).encode()).hexdigest()[:16]
    return model
def vote(m,x):
    if not m:return dict(action="NOW",exit="HOLD",version="technical")
    y=np.array(x[:m["features"]])@np.array(m["beta"])
    return dict(action="REJECT" if y[0]<-.10 else m["entry"],exit=m["exit"],expected_r=float(y[0]),continuation=float(np.clip(y[1],0,1)),stop=float(np.clip(y[2],0,1)),target=float(np.clip(y[3],0,1)),uncertainty=m["noise"],cost_distance=float(x[5]),exhaustion_proxy=float(x[3]),version=m["version"])



