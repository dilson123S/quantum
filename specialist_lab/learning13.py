"""Advisory decisions and evidence-based post-close labels."""
def peer_context(symbol,bars,folder,at):
    import pandas as pd
    end=pd.Timestamp(at,unit="ms",tz="UTC")
    own=bars.loc[bars.index<=end,"close"].pct_change().tail(64)
    out={}
    for peer in ("US Tech 100","EURUSD","XAUUSD"):
        path=folder/(peer+"_bars.pkl")
        if peer==symbol or not path.exists():continue
        close=pd.read_pickle(path)["close"]
        if len(own)>1 and (own.index[-1]-own.index[-2])==pd.Timedelta(minutes=30):
            close=close.resample("30min",closed="right",label="right").last().dropna()
        paired=pd.concat([own,close.loc[close.index<=end].pct_change()],axis=1,join="inner").dropna().tail(64)
        if len(paired)>=24 and (paired.std()>0).all():
            out[peer]=dict(correlation=float(paired.iloc[:,0].corr(paired.iloc[:,1])),bars=len(paired),last_ms=int(paired.index[-1].timestamp()*1000))
    return out

def advice(pred,cost):
    if cost.get("expected_cost_r") is None or cost.get("error"):
        action="WAIT"
    elif not cost.get("allow_cost"):
        action="REJECT"
    else:
        action=pred.get("recommendation","WAIT")
        if action=="ACCEPT" and any(v.get("recommendation")=="REJECT" for v in pred.get("forecasts",{}).values()):
            action="REDUCE_RISK"
    return dict(action=action,authority="consultative",version="1.3")

def diagnose(f,out,cost):
    tags=[]
    def tag(label,evidence,confidence):
        tags.append(dict(label=label,evidence=evidence,confidence=confidence))
    if not f.get("accepted",True):tag("veto técnico original",f.get("reason"),"alta")
    if cost.get("error"):tag("incidencia de cotización al decidir",cost["error"],"alta")
    if out.get("gross",0)>0>=out.get("net",0):
        tag("costos absorbieron el beneficio bruto",dict(gross=out["gross"],net=out["net"]),"alta")
    if out.get("verified_event_overlap"):tag("coincidencia con publicación",out.get("observed_events"),"alta")
    if out.get("exit_regime") and f.get("regime") and f["regime"]!=out["exit_regime"]:
        tag("cambio de régimen",[f["regime"],out["exit_regime"]],"media")
    if f.get("strategy") in ("momentum","compression_breakout") and out.get("mfe_r",0)>=.25 and out.get("r",0)<0:
        tag("patrón compatible con falso rompimiento",dict(mfe_r=out["mfe_r"],net_r=out["r"]),"baja")
    if out.get("slip"):tag("deslizamiento modelado",out["slip"],"alta")
    return dict(labels=tags,causa="indeterminada",exit=out.get("exit_reason",out.get("reason")))
