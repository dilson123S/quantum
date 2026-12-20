"""Chronological economic utility models. Predictions never invoke a broker."""
from datetime import UTC,datetime
from functools import lru_cache
import hashlib,json
import numpy as np
import pandas as pd
import joblib
from sklearn.feature_extraction import DictVectorizer
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression,Ridge
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import HistGradientBoostingClassifier,HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits
from evolution20.portfolio import BOUNDS
from evolution20.rules import OUT as PREV
from .data import OUT,CORE,IDS,CAT,NUM

NAMES=("logistic","tree","boost","return_boost","return_ridge","context")
def features(f):
    v={k:str(f.get(k) or "unknown") for k in CAT}
    for k in NUM:
        try:value=float(f.get(k))
        except (ValueError,TypeError):value=np.nan
        v[k]=value if np.isfinite(value) else 0.
        v["missing_"+k]=int(not np.isfinite(value))
    return v

def design(d):
    return [features(f) for f in d.to_dict("records")]

def fit(d):
    d=d.sort_values("signal_ms",kind="stable");split=int(d.signal_ms.iloc[int(.75*len(d))]);train=d[d.exit_ms<split];cal=d[d.signal_ms>=split]
    vec=DictVectorizer(sparse=False)
    sc=StandardScaler()
    x=sc.fit_transform(vec.fit_transform(design(train)));xc=sc.transform(vec.transform(design(cal)))
    out=dict(vec=vec,scale=sc,models={},cal={},last=int(d.exit_ms.max()),split=split)
    for k,mdl in [("logistic",LogisticRegression(C=.25,max_iter=500)),("tree",DecisionTreeClassifier(max_depth=4,min_samples_leaf=35,random_state=21)),("boost",HistGradientBoostingClassifier(max_iter=55,max_leaf_nodes=9,min_samples_leaf=35,early_stopping=False,random_state=21))]:
        mdl.fit(x,train.r>0);p=mdl.predict_proba(xc)[:,1];out['models'][k]=mdl;out['cal'][k]=LogisticRegression().fit(p[:,None],cal.r>0)
    for k,mdl in [('return_boost',HistGradientBoostingRegressor(max_iter=55,max_leaf_nodes=9,min_samples_leaf=35,early_stopping=False,random_state=21)),('return_ridge',Ridge(alpha=80))]:
        mdl.fit(x,train.r.clip(-3,3));out['models'][k]=mdl
    out['win']=train.loc[train.r>0,'r'].mean();out['loss']=train.loc[train.r<=0,'r'].mean()
    out['avg_cost']=float(((train.gross-train.net)/train.unit_risk).median())
    out['scales']={};out['groups']={}
    for key,g in train.groupby("arm"):
        pos=g[g.r>0];neg=g[g.r<=0]
        out['scales'][key]=((pos.r.sum()+20*out['win'])/(len(pos)+20),(neg.r.sum()+20*out['loss'])/(len(neg)+20),float(g.r.std()) if len(g)>1 else 1.,len(g),float(((g.gross-g.net)/g.unit_risk).median()))
    for key,g in train.groupby(["arm","regime","session"]):
        out['groups'][key]=(g.r.sum()/(len(g)+25),len(g))
    return out

def score(model,d):
    x=model["scale"].transform(model["vec"].transform(design(d)))
    r=pd.DataFrame(index=d.index)
    vals=[model['scales'].get(a,(model['win'],model['loss'],1.,0,model['avg_cost'])) for a in d.arm]
    arr=np.array(vals)
    for j,k in enumerate(["gain_r","loss_r","dispersion_r","support","expected_cost_r"]):r[k]=arr[:,j]
    for k,m in model['models'].items():
        if k in model['cal']:
            p=model['cal'][k].predict_proba(m.predict_proba(x)[:,1,None])[:,1]
            r[k+"_p"]=p;r[k]=p*r.gain_r+(1-p)*r.loss_r
        else:r[k]=m.predict(x)
    contexts=[model['groups'].get((a,b,c),(0.,0)) for a,b,c in zip(d.arm,d.regime,d.session)]
    r["context"]=[s for s,n in contexts];r["context_n"]=[n for s,n in contexts]
    return r

def prospective(asof):
    from evolution22.intelligence import collect
    rows, _, _ = collect(int(asof)-1, PREV/'shadow.sqlite3')
    return pd.DataFrame(rows)

def train():
    d=pd.read_pickle(OUT/'candidates.pkl');d=d[(d.cost==1)&~d.arm.isin(CORE)].copy()
    allpred=[];thresholds={};metrics=[]
    with threadpool_limits(1):
        for fold in (1,2,3):
            before=d[d.exit_ms<BOUNDS[fold]];test=d[d.fold==fold].copy()
            model=fit(before);pred=score(model,test)
            assert model['last']<test.signal_ms.min()
            calib=before[before.signal_ms>=model['split']]
            vals=score(model,calib).return_boost
            days=max(1,calib.signal_ms.floordiv(86400000).nunique())
            thresholds[fold]={k:float(vals.quantile(max(0.,1-(k-1)*days/len(vals)))) for k in (2,3,4,5,7,10)}
            for k in NAMES:
                taken=pred[k]>0
                metrics.append(dict(fold=fold,model=k,n=len(test),accepted=int(taken.sum()),avoided=-test.loc[~taken,'r'].clip(upper=0).sum(),forgone=test.loc[~taken,'r'].clip(lower=0).sum(),accepted_mean=test.loc[taken,'r'].mean(),per_opportunity=test.loc[taken,'r'].sum()/len(test),
                    brier=float(((pred[k+"_p"]-(test.r>0).astype(float))**2).mean()) if k+"_p" in pred else None))
            allpred.append(pd.concat([test[IDS+["fold"]],pred],axis=1))
        asof=int(datetime.now(UTC).timestamp()*1000);extra=prospective(asof)
        model=fit(pd.concat([d,extra],ignore_index=True));model['origins']=dict(historical=len(d),prospective=len(extra));model['latest_hypothetical_ids']=extra.get("id",pd.Series(dtype=str)).tolist()
    file=OUT/'candidate.tmp';joblib.dump(model,file);version=hashlib.sha256(file.read_bytes()).hexdigest();file.replace(OUT/(version+'.joblib'))
    registry=OUT/'registry.json';old=json.loads(registry.read_text()) if registry.exists() else {}
    hist=old.get('versions',[])
    if version not in hist:hist.append(version)
    registry.with_suffix('.tmp').write_text(json.dumps(dict(champion=old.get('champion',version),challenger=version,versions=hist,origins=model['origins'],asof=asof,authority="advisory"),indent=2))
    registry.with_suffix('.tmp').replace(registry)
    pd.concat(allpred).to_pickle(OUT/'forecasts.pkl');pd.DataFrame(metrics).to_csv(OUT/'model_metrics.csv',index=False)
    (OUT/'thresholds.json').write_text(json.dumps(thresholds))
@lru_cache(4)
def load(version):return joblib.load(OUT/(version+'.joblib'))
def advise(f,cost,budget):
    reg=json.loads((OUT/'registry.json').read_text());v=reg['challenger'];mdl=load(v)
    if f["signal_ms"]<=mdl["last"]:return dict(action="WAIT",reason="training cutoff",version=v)
    row=dict(f);row['spread_stop']=cost.get("spread_stop")
    with threadpool_limits(1):r=score(mdl,pd.DataFrame([row])).iloc[0].to_dict()
    ev=r['return_boost']
    action="WAIT" if not budget or not cost.get("expected_cost_unit") or not r['support'] else "REJECT" if not f.get("accepted",True) or ev<=0 else "REDUCE_RISK" if r['logistic']<=0 else "PRIORITIZE" if ev>.15 else "ACCEPT"
    if f["arm"].startswith("liquid/") and (cost.get("spread_stop") or 0)>.12:action="REJECT"
    champion=reg["champion"]
    if champion!=v and load(champion)["last"]<f["signal_ms"]:
        with threadpool_limits(1):reference=float(score(load(champion),pd.DataFrame([row])).iloc[0].return_boost)
    else:reference=ev
    return dict(action=action,version=v,champion=champion,champion_r=reference,expected_contribution_usd=ev*budget,portfolio_budget_usd=budget,**r)
if __name__=='__main__':train()
