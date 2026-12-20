"""Local shadow forecasts for the predefined 1.2 specialists. No broker or execution interface."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier

from .catalog import specialist, PAIRS

ROOT=Path(__file__).resolve().parent
ARCHIVE=ROOT.parent/"strategy_lab"/"results"
OUT=ROOT/"results"/"models"
KEY=["symbol","strategy","minutes","signal_ms"]
NAMES=("logistic","tree")
SCHEMA=1


def dump(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile("w",dir=path.parent,delete=False,encoding="utf8") as f:
        json.dump(obj,f,ensure_ascii=False,allow_nan=False,indent=2)
        tmp=Path(f.name)
    tmp.replace(path)


def in_scope(row):
    return specialist(row["strategy"],row["minutes"],row["symbol"]) or (
        row["strategy"]=="momentum" and int(row["minutes"])==15)


def scoped(f):
    mask=f.strategy.eq("momentum")&f.minutes.eq(15)
    for (name,minutes),symbols in PAIRS.items():
        mask|=f.strategy.eq(name)&f.minutes.eq(minutes)&f.symbol.isin(symbols)
    return f.loc[mask].copy()


def vector(r):
    """Explicit allowlist. No fill, realized cost, maturity, outcome or portfolio state."""
    strategy,symbol,minutes=r["strategy"],r["symbol"],int(r["minutes"])
    regime=r["regime"]
    side=float(r["side"])
    hour=(int(r["signal_ms"])%86400000)/3600000
    if not isinstance(regime,str) or len(regime.split("/"))!=3 or side not in {-1,1}:
        raise ValueError("Invalid signal metadata")
    quality=float(r["quality"])
    # Warm-up vetoes can lack H1/H4, so scoring must distinguish missing context.
    directions=[float(r[k]) for k in ("h1_direction","h4_direction")]
    if not 0<=quality<=1 or not all(x in (-1.,0.,1.) for x in directions):
        raise ValueError("Insufficient causal context")
    trend,vol,structure=regime.split("/")
    return dict(arm=f"{strategy}/{minutes}",symbol=symbol,
        specialist=f"{strategy}/{minutes}/{symbol}",trend=trend,volatility=vol,structure=structure,
        regime=regime,side=side,quality=quality,h1_alignment=directions[0]*side,h4_alignment=directions[1]*side,
        session=str(int(hour//4)),hour_sin=math.sin(hour*math.pi/12),hour_cos=math.cos(hour*math.pi/12),
        transition=float(bool(r["regime_transition"])))


def keys(r):
    arm=(r["strategy"],int(r["minutes"]))
    return [arm,(*arm,r["regime"]),(*arm,r["regime"],r["symbol"])]


def update_context(state,r):
    for key in keys(r):
        n,total=state.get(key,(0,0.))
        state[key]=(n+1,total+r["r"])


def context(state,r):
    estimate=0.
    ks=keys(r)
    for key in ks:
        n,total=state.get(key,(0,0.))
        estimate=(total+20*estimate)/(n+20)
    count=state.get(ks[0],(0,0))[0]
    return dict(expected_net_r=estimate,arm_mature=count,context_mature=n,
                recommendation="WAIT" if count<30 else "ACCEPT" if estimate>0 else "REJECT")


def context_series(queries,labels):
    ordered=labels.sort_values("exit_ms",kind="stable").to_dict("records")
    state={}
    j=0
    result=[]
    for r in queries.sort_values("signal_ms",kind="stable").to_dict("records"):
        while j<len(ordered) and ordered[j]["exit_ms"]<r["signal_ms"]:
            update_context(state,ordered[j])
            j+=1
        result.append(context(state,r))
    return result


def economics(rows):
    tables={}
    groups=[((),rows)]
    for cols in (["strategy","minutes","symbol"],["strategy","minutes","symbol","regime"]):
        groups.extend(rows.groupby(cols,sort=False))
    for key,group in groups:
        wins=group.r>0
        loss=group.loc[~wins,"r"]
        pos=group.loc[wins,"r"]
        cost=group.cost_r.dropna()
        proxy=group.loc[group.false_break_proxy.notna(),"false_break_proxy"]
        tables[key]=dict(n=len(group),win=float(pos.sum()),nw=len(pos),loss=float(loss.sum()),nl=len(loss),
            cost=float(cost.sum()),nc=len(cost),proxy=float(proxy.sum()),np=len(proxy),
            net=float(group.r.sum()))
    return tables


def estimate(tables,r):
    sk=(r["strategy"],int(r["minutes"]),r["symbol"])
    global_=tables[()]
    def mean(t,k,n,fallback):
        return (t[k]+20*fallback)/(t[n]+20)
    win=global_["win"]/max(1,global_["nw"])
    loss=global_["loss"]/max(1,global_["nl"])
    cost=global_["cost"]/max(1,global_["nc"])
    proxy=global_["proxy"]/max(1,global_["np"])
    base=global_["net"]/global_["n"]
    compat=[]
    n=0
    for key in (sk,(*sk,r["regime"])):
        t=tables.get(key)
        if t:
            win=mean(t,"win","nw",win)
            loss=mean(t,"loss","nl",loss)
            cost=mean(t,"cost","nc",cost)
            proxy=mean(t,"proxy","np",proxy)
            base=mean(t,"net","n",base)
        n=t["n"] if t else 0
        compat.append(dict(n=n,mean_net_r=base))
    return dict(expected_win_r=win,expected_loss_r=loss,expected_cost_r=cost,
        false_break_proxy_probability=proxy if r["strategy"] in ("compression_breakout","momentum","volatility_expansion") else None,
        specialist_compatibility=compat[0],regime_compatibility=compat[1],regime_mature=n)


def fit(frame,asof):
    data=frame.loc[(frame.exit_ms<asof)&(frame.signal_ms<=frame.exit_ms)].sort_values("signal_ms",kind="stable")
    boundary=int(data.signal_ms.iloc[int(len(data)*.76)])
    train=data[data.exit_ms<boundary]
    cal=data[data.signal_ms>=boundary]
    encoder=DictVectorizer(sparse=False)
    tx=encoder.fit_transform([vector(r) for r in train.to_dict("records")])
    cx=encoder.transform([vector(r) for r in cal.to_dict("records")])
    targets=train.r.gt(0)
    models={}
    for name,base in (("logistic",LogisticRegression(C=.3,max_iter=300)),
                      ("tree",DecisionTreeClassifier(max_depth=4,min_samples_leaf=40,random_state=120))):
        base.fit(tx,targets)
        raw=base.predict_proba(cx)[:,1].clip(1e-6,1-1e-6)
        platt=LogisticRegression(C=1.).fit(np.log(raw/(1-raw)).reshape(-1,1),cal.r.gt(0))
        models[name]=(base,platt)
    return dict(schema=SCHEMA,encoder=encoder,models=models,economics=economics(data),last_exit=int(data.exit_ms.max()),
                fit_n=len(train),cal_n=len(cal),fit_last_exit=int(train.exit_ms.max()),cal_first_signal=boundary,
                purged=len(data)-len(train)-len(cal),origin_counts={str(k):int(v) for k,v in data.origin.value_counts().items()})


def batch(artifact,rows):
    xs=artifact["encoder"].transform([vector(r) for r in rows])
    probabilities={}
    for name,(base,platt) in artifact["models"].items():
        raw=base.predict_proba(xs)[:,1].clip(1e-6,1-1e-6)
        probabilities[name]=platt.predict_proba(np.log(raw/(1-raw)).reshape(-1,1))[:,1]
    out=[]
    for i,r in enumerate(rows):
        econ=estimate(artifact["economics"],r)
        forecasts={}
        for name in NAMES:
            p=float(probabilities[name][i])
            exp=p*econ["expected_win_r"]+(1-p)*econ["expected_loss_r"]
            forecasts[name]=dict(probability_favorable=p,expected_net_r=exp,
                uncertainty=-(p*math.log2(max(p,1e-15))+(1-p)*math.log2(max(1-p,1e-15))),
                recommendation="ACCEPT" if exp>0 else "REJECT")
        out.append(dict(**econ,forecasts=forecasts))
    return out


def add_labels(f):
    f=f.copy()
    f["cost_r"]=(f.gross-f.net)/f.unit_risk
    # Outcome proxy only: net loss after a 0.25R favorable excursion, not a broken price level.
    eligible=f.strategy.isin(["momentum","compression_breakout","volatility_expansion"])
    f["false_break_proxy"]=((f.r<=0)&(f.mfe_r>=.25)).astype(float).where(eligible&f.mfe_r.notna())
    return f


def history():
    f=pd.read_pickle(ARCHIVE/"opportunity_paths.pkl")
    f=add_labels(scoped(f[f.cost.eq(1.)]))
    f["origin"]="historical"
    if f.duplicated(KEY).any() or (f.signal_ms>f.fill_ms).any() or (f.fill_ms>f.exit_ms).any():
        raise ValueError("Invalid historical label identity or maturity")
    return f


def stamp(artifact,out):
    out.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=out,delete=False) as tmp:
        joblib.dump(artifact,tmp,compress=3)
        tmp.flush()
        file=Path(tmp.name)
    version=sha256(file.read_bytes()).hexdigest()
    file.replace(out/(version+".joblib"))
    return version


@lru_cache(maxsize=3)
def load(version,path):
    if len(version)!=64 or not all(ch in "0123456789abcdef" for ch in version):
        raise ValueError("Invalid version")
    file=path/(version+".joblib")
    if sha256(file.read_bytes()).hexdigest()!=version:
        raise ValueError("Corrupt artifact")
    return joblib.load(file)


def predict(row,decision_ms,*,out=OUT):
    if not in_scope(row) or not int(row["signal_ms"])<=decision_ms:
        raise ValueError("Out of scope or future bar")
    required = ("side", "quality", "h1_direction", "h4_direction")
    missing = [key for key in required if pd.isna(row.get(key))]
    if missing:
        return dict(recommendation="WAIT", reason="insufficient_causal_context",
                    missing_features=missing, decision_ms=int(decision_ms), authority="shadow_only")
    registry=json.loads((out/"registry.json").read_text(encoding="utf8"))
    version=registry["candidate"]
    artifact=load(version,out)
    if artifact["last_exit"]>=decision_ms or artifact["last_exit"]>=int(row["signal_ms"]):
        raise ValueError("Predates training maturity cutoff")
    rich=batch(artifact,[row])[0]
    ctrl=context(artifact["champion"],row)
    return dict(**rich,model_version=version,model_id="specialist12",decision_ms=int(decision_ms),
        probability_favorable=rich["forecasts"]["logistic"]["probability_favorable"],
        expected_net_r=ctrl["expected_net_r"], uncertainty=rich["forecasts"]["logistic"]["uncertainty"],
        probability_model="logistic",expectancy_model="contextual_v11",quality=float(row["quality"]),
        recommendation=ctrl["recommendation"],contextual_v11=ctrl,authority="shadow_only")
def metrics(frame,model):
    accepted=np.ones(len(frame),dtype=bool) if model=="technical" else frame[model+"_accept"].to_numpy(dtype=bool)
    net=frame.r.to_numpy(dtype=float)
    elected=net[accepted]
    loss=-elected[elected<0].sum()
    result=dict(n=len(net),accepted=int(accepted.sum()),total_r=float(elected.sum()),
                net_r_per_opportunity=float(elected.sum()/len(net)),
                mean_net_r=float(elected.mean()) if len(elected) else None,
                profit_factor=float(elected[elected>0].sum()/loss) if loss else None,
                delta_r_vs_technical=float(elected.sum()-net.sum()))
    if model in NAMES:
        prob=frame[model+"_p"].to_numpy()
        result["brier"]=float(np.mean((prob-(net>0))**2))
    return result


def build(out=OUT):
    rows=history().sort_values("signal_ms",kind="stable")
    trades=pd.read_pickle(ARCHIVE/"trades.pkl")
    ref=trades[trades.cost.eq(1.)]
    # All 1.1 standalone closures for corresponding arms (regardless of candidate symbol).
    armset=set(zip(rows.strategy,rows.minutes))
    ref=ref[[key in armset for key in zip(ref.strategy,ref.minutes)]]
    reference=context_series(rows,ref)
    rows["contextual_accept"]=[p["recommendation"]=="ACCEPT" for p in reference]
    rows["contextual_expected_r"]=[p["expected_net_r"] for p in reference]
    checks=[]
    for fold in (1,2,3):
        te=rows[rows.fold.eq(fold)].copy()
        start=int(te.signal_ms.min())
        artifact=fit(rows[rows.fold.lt(fold)],start)
        predicted=batch(artifact,te.to_dict("records"))
        for name in NAMES:
            pieces=[p["forecasts"][name] for p in predicted]
            te[name+"_p"]=[x["probability_favorable"] for x in pieces]
            te[name+"_expected_r"]=[x["expected_net_r"] for x in pieces]
            te[name+"_accept"]=[x["recommendation"]=="ACCEPT" for x in pieces]
        checks.append((te,dict(fold=fold,n_fit=artifact["fit_n"],n_cal=artifact["cal_n"],
            fit_last_exit_ms=artifact["fit_last_exit"],cal_first_ms=artifact["cal_first_signal"],
            fitted_last_exit_ms=artifact["last_exit"],first_test_ms=start,purged=artifact["purged"],
            metrics={n:metrics(te,n) for n in ("technical","contextual",*NAMES)})))
    alltest=pd.concat([f for f,_ in checks])
    out.mkdir(parents=True,exist_ok=True)
    alltest[KEY+["fold","exit_ms","r","contextual_accept","contextual_expected_r"]+
        [n+s for n in NAMES for s in ("_p","_expected_r","_accept")]].to_pickle(out/"predictions.pkl")
    artifact=fit(rows,int(rows.exit_ms.max()+1))
    state={}
    for r in ref.sort_values("exit_ms",kind="stable").to_dict("records"):
        update_context(state,r)
    artifact["champion"]=state
    artifact["last_exit"]=max(artifact["last_exit"],int(ref.exit_ms.max()))
    key=stamp(artifact,out)
    registry=dict(champion="contextual_v11",challengers=list(NAMES),historical_seed=key,
        candidate=key,authority="shadow_only",version_history=[dict(version=key,training_origins=artifact["origin_counts"],
        n_fit=artifact["fit_n"],n_cal=artifact["cal_n"],timestamp=datetime.now(timezone.utc).isoformat())])
    registry_path=out/"registry.json"
    if registry_path.exists():
        old=json.loads(registry_path.read_text(encoding="utf8"))
        if old["historical_seed"]!=key:
            raise ValueError("Versioned registry already initialized; use a separate evaluation directory")
    else:
        dump(registry_path,registry)
    report=dict(version=key,rows=len(rows),sources="1.1 eligible specialist plus all Momentum M15 1x pre-portfolio tick paths",
        reference="1.1 selector: standalone matured labels across all symbols, hierarchical shrinkage arm/regime/symbol with 20 pseudo-observations, min 30 per arm, strict exit before signal; same-fold prior mature labels allowed. Production seed freezes these mature historical labels.",
        folds=[s for _,s in checks],aggregate={n:metrics(alltest,n) for n in ("technical","contextual",*NAMES)},
        momentum_m15={n:metrics(alltest[alltest.strategy.eq("momentum")&alltest.minutes.eq(15)],n)
                      for n in ("technical","contextual",*NAMES)},
        oos_independent=False,economics="R on hypothetical opportunities; overlapping paths. Capital-shared results are reported separately.",
        proxy="Loss after >=0.25 R favorable excursion for impulse/breakout families. Frequency proxy, no verified breakout-failure labels.",
        calibration="Fixed 76/24 timeline fit/calibration; Platt on later mature cohort; expanding folds, no hyperparameter search.",
        fields="Only causal regime, strategy, instrument, direction, bar clock, quality and H1/H4; expected costs are historical conditional estimates in R, external live cost model is separate.",
        economic_uncertainty="Entropy measures classification ambiguity. Regime/specialist support counts reflect sparse contexts.",
        input_sha256={k:sha256((ARCHIVE/k).read_bytes()).hexdigest() for k in ("opportunity_paths.pkl","trades.pkl")})
    dump(out/"evaluation.json",report)
    return report


def review_db(db_path,asof_ms,*,out=OUT,assessment_only=False):
    """Once daily: append a shadow-only version when enough new valid hypothetical labels mature."""
    with closing(sqlite3.connect(Path(db_path).resolve().as_uri()+"?mode=ro",uri=True)) as c:
        rows=c.execute("""SELECT o.id,o.origin,o.symbol,o.strategy,o.minutes,o.signal_ms,o.sealed_ms,
                    o.features,p.entry_ms,p.exit_ms,p.outcome,o.prediction
                    FROM opportunities o JOIN paths p USING(id)
                    WHERE o.origin='hypothetical' AND p.state='MATURE' AND p.exit_ms<? AND p.outcome IS NOT NULL""",(asof_ms,)).fetchall()
    return review(rows,asof_ms,out=out,assessment_only=assessment_only)


def review(db_rows,asof_ms,*,out=OUT,assessment_only=False):
    registry=json.loads((out/"registry.json").read_text(encoding="utf8"))
    seed=load(registry["historical_seed"],out)
    paired=defaultdict(list)
    records=[]
    for key,origin,symbol,arm,minutes,signal,sealed,features,entry,exit_ms,outcome,prediction in db_rows:
        if origin!="hypothetical" or None in (signal,sealed,entry,exit_ms) or not (seed["last_exit"]<signal<=sealed<=entry<=exit_ms<asof_ms):
            continue
        try:
            f=json.loads(features)
            o=json.loads(outcome)
            f.update(symbol=symbol,strategy=arm,minutes=minutes,signal_ms=signal)
            if not in_scope(f):
                continue
            vector(f)
            risk=float(o["risk"])
            if not math.isfinite(risk) or risk<=0 or not math.isclose(float(o["net"])/risk,float(o["r"]),abs_tol=1e-7):
                continue
            rec=dict(f,id=key,exit_ms=exit_ms,r=float(o["r"]),gross=float(o["gross"]),net=float(o["net"]),
                     unit_risk=risk,mfe_r=float(o["mfe_r"]),origin=origin)
            if not all(math.isfinite(rec[k]) for k in ("r","net","gross","mfe_r")):
                continue
            records.append(rec)
            p=json.loads(prediction) if prediction else {}
            if signal<=p.get("decision_ms",0)<=sealed and p.get("model_version") in {i["version"] for i in registry["version_history"]}:
                values={n+"_accept":p["forecasts"][n]["recommendation"]=="ACCEPT" for n in NAMES}
                values.update({n+"_p":p["forecasts"][n]["probability_favorable"] for n in NAMES})
                paired[p["model_version"]].append(dict(values,r=rec["r"],contextual_accept=p["recommendation"]=="ACCEPT"))
        except (ValueError,KeyError,TypeError):
            continue
    last=registry["version_history"][-1].get("hypothetical_ids",[])
    new=len({r["id"] for r in records}-set(last))
    summary=dict(asof_ms=asof_ms,mature_hypothetical=len(records),new_since_fit=new,
                 prospective_by_version={},status="awaiting_60_mature_and_30_new",demo_rows_used=0)
    for key,observations in paired.items():
        sample=pd.DataFrame(observations)
        summary["prospective_by_version"][key]={n:metrics(sample,n) for n in ("technical","contextual",*NAMES)}
    summary["mature_examined"]=len(db_rows)
    summary["ineligible_ids"]=sorted({r[0] for r in db_rows}-{r["id"] for r in records})
    if assessment_only:return summary
    if len(records)>=60 and new>=30:
        recent=add_labels(pd.DataFrame(records))
        frame=pd.concat([history(),recent],ignore_index=True)
        candidate=fit(frame,asof_ms)
        candidate["champion"]=seed["champion"]
        newkey=stamp(candidate,out)
        registry["candidate"]=newkey
        registry["version_history"].append(dict(version=newkey,training_origins=candidate["origin_counts"],
            n_fit=candidate["fit_n"],n_cal=candidate["cal_n"],hypothetical_ids=sorted(recent.id),
            timestamp=datetime.now(timezone.utc).isoformat()))
        dump(out/"registry.json",registry)
        summary.update(status="new_shadow_challenger",version=newkey)
    dump(out/"daily_review.json",summary)
    return summary


if __name__=="__main__":
    report=build()
    print(json.dumps(report["aggregate"],indent=2))
