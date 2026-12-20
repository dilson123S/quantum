"""One bounded expanding-window fit; archived labels never enter live model inputs."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import tempfile
import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression, Ridge
from threadpoolctl import threadpool_limits
from strategy_lab.market import archive
from .models import OUT, MODEL, WAITS, encode, predict_entry, predict_exit
from .trajectories import IDS


def atomic_dump(path, obj, write):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=path.suffix) as f:
        tmp = Path(f.name)
    try:
        write(obj,tmp)
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def prepare():
    entries = pd.read_pickle(OUT/"entry_labels.pkl")
    alternatives = pd.read_pickle(OUT/"entry_alternatives.pkl")
    for action in WAITS:
        a = alternatives[alternatives.action==action].set_index(IDS+["cost"])
        a = a[["net_r","label_ms"]].rename(columns={"net_r":action,"label_ms":action+"_asof"})
        entries = entries.join(a, on=IDS+["cost"],validate="one_to_one")
        entries[action] -= entries.net_r
    exits = pd.read_pickle(OUT/"exit_labels.pkl")
    for a in ("HOLD","PROTECT","TRAIL","INVALIDATION","DETERIORATION"):
        exits[a] = exits["values"].map(lambda d:d.get(a,np.nan)) - exits.available_net_r
    def extra(row):
        # Difference between eventual hold and immediate close friction in original reserved R.
        h,c = row.paths["HOLD"], row.paths["CLOSE"]
        unit = (c["net"]/row.available_net_r) if row.available_net_r else None
        return ((h["spread"]+h["slip"]-h["swap"])-(c["spread"]+c["slip"]-c["swap"]))/unit if unit else np.nan
    exits["hold_extra_cost"] = [extra(r) for r in exits.itertuples()]
    return entries,exits


def estimator(x,y,w,binary):
    if binary and len(np.unique(y))==1:
        return float(np.average(y,weights=w))
    model = LogisticRegression(C=.20,max_iter=300) if binary else Ridge(alpha=25.)
    return model.fit(x,y,sample_weight=w)


def fit_kind(all_rows, cutoff, kind):
    d = all_rows[(all_rows.cost==1)&(all_rows.exit_ms<cutoff)].copy().sort_values("signal_ms")
    if d.empty:
        return {}
    targets = (("net_r","stop_hit","target_hit","false_break",*WAITS) if kind=="entry" else
              ("HOLD","PROTECT","TRAIL","INVALIDATION","DETERIORATION","continuation","retracement","hold_extra_cost"))
    vec = DictVectorizer(sparse=False)
    x = vec.fit_transform([encode(r,kind) for r in d.to_dict("records")])
    maturity = max(d.exit_ms)
    heads = {}
    for yname in targets:
        valid = d[yname].notna()
        maturity_series = d.exit_ms
        if yname in WAITS:
            valid &= d[yname+"_asof"] < cutoff
            maturity_series = d[["exit_ms",yname+"_asof"]].max(axis=1)
        if yname=="false_break":
            valid &= d.strategy.isin(("B1-NE","session_expansion"))
        if yname=="target_hit":
            valid &= d.stop_hit==0
        if yname=="retracement":
            valid &= d.continuation==0
        sub = d[valid]
        if len(sub)<12:
            continue
        xx, y = x[valid],sub[yname].to_numpy()
        weights = 1./sub.groupby(IDS)["signal_ms"].transform("size").to_numpy()
        binary = yname in {"stop_hit","target_hit","false_break","retracement","continuation"}
        maturity = max(maturity,int(maturity_series[valid].max()))
        unique_times = np.sort(sub.signal_ms.unique())
        cal_start = unique_times[int(.75*len(unique_times))]
        prior = (maturity_series[valid]<cal_start).to_numpy()
        cal = (sub.signal_ms>=cal_start).to_numpy()
        noise = None
        if prior.sum()>=6 and cal.any():
            early = estimator(xx[prior],y[prior],weights[prior],binary)
            if isinstance(early,float):
                p = np.full(cal.sum(),early)
            else:
                p = early.predict_proba(xx[cal])[:,1] if binary else early.predict(xx[cal])
            noise = float(np.sqrt(np.average((y[cal]-p)**2,weights=weights[cal])))
        final = estimator(xx,y,weights,binary)
        heads[yname] = dict(fit=final,binary=binary,noise=noise if noise is not None else float(np.std(y)),
                            signals=len(sub.drop_duplicates(IDS)), latest_label_ms=int(maturity_series[valid].max()),
                            calibration_n=int(cal.sum()),temporal_calibration_start_ms=int(cal_start))
    unique = d.drop_duplicates(IDS)
    groups = unique.groupby(["arm","symbol"]).size().to_dict()
    model = dict(vec=vec,heads=heads,cutoff=int(maturity),groups=groups,samples=len(unique),rows=len(d))
    if kind=="entry":
        model["means"] = unique.groupby(["arm","symbol"]).net_r.mean().to_dict()
        model["contexts"] = {k:(len(g),float(g.net_r.sum())) for k,g in unique.groupby(["arm","symbol","session","regime"])}
    return model


def train_bundle(entries, exits, cutoff, identity):
    bundle = {kind:fit_kind(df,cutoff,kind) for kind,df in (("entry",entries),("exit",exits))}
    bundle["version"] = "adaptive24-" + hashlib.sha256(f"{cutoff}|{identity}".encode()).hexdigest()[:16]
    return bundle


def fit_round():
    entries, exits = prepare()
    sources = [OUT/"entry_alternatives.pkl", OUT/"entry_labels.pkl", OUT/"exit_labels.pkl",
               Path(__file__), Path(__file__).with_name("models.py"), Path(__file__).with_name("trajectories.py")]
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    identity = json.dumps(hashes,sort_keys=True)
    ew,xw,folds = [],[],[]
    for fold,cut in enumerate(archive.BOUNDS[:-1]):
        bundle = train_bundle(entries,exits,cut,identity)
        folds.append(dict(fold=fold,test_start_ms=cut,entry_train=bundle["entry"].get("samples",0),
                         exit_train=bundle["exit"].get("samples",0),version=bundle["version"],
                         latest_entry_label=bundle["entry"].get("cutoff"),latest_exit_label=bundle["exit"].get("cutoff")))
        for row in entries[entries.fold==fold].to_dict("records"):
            base = {k:row[k] for k in [*IDS,"cost","fold"]}
            ew.append(dict(base,**predict_entry(row,bundle)))
        for row in exits[exits.fold==fold].to_dict("records"):
            base = {k:row[k] for k in [*IDS,"cost","fold","decision_ms","paths","threshold_r","progress_r"]}
            spec = archive.SPECS[row["symbol"]]
            # The allocator chooses actual volume; retain both action variants for an exact half-lot.
            row.update(volume=2*spec["volume_min"], volume_min=spec["volume_min"], volume_step=spec["volume_step"],
                       can_protect="PROTECT" in row["paths"])
            pred = predict_exit(row,bundle)
            if pred["action"]=="CLOSE_PARTIAL":
                row["volume"] = spec["volume_min"]
                pred["action_no_partial"] = predict_exit(row,bundle)["action"]
            else:
                pred["action_no_partial"] = pred["action"]
            xw.append(dict(base,**pred))
        print("walk-forward",fold,folds[-1]["entry_train"],folds[-1]["exit_train"],flush=True)
    e,x = pd.DataFrame(ew),pd.DataFrame(xw)
    atomic_dump(OUT/"entry_walk.csv",e,lambda o,p:o.to_csv(p,index=False))
    atomic_dump(OUT/"exit_walk.pkl",x,lambda o,p:o.to_pickle(p))
    deployment = train_bundle(entries,exits,archive.BOUNDS[-1],identity)
    atomic_dump(MODEL,deployment,joblib.dump)
    cases=[json.loads(s) for s in (OUT/"diagnoses.jsonl").read_text(encoding="utf8").splitlines()]
    labels=Counter(label for c in cases for label in c["hypotheses"])
    eval_e=e.query("eligible and cost==1").merge(entries[entries.cost==1],on=IDS,suffixes=("","_label"))
    eval_x=x.query("eligible and cost==1").merge(exits[exits.cost==1],on=IDS+["decision_ms"],suffixes=("","_label"))
    def rmse(d,p,t):
        return float(np.sqrt(np.mean((d[p]-d[t])**2)))
    prior_stop = {f:entries.loc[(entries.cost==1)&(entries.exit_ms<archive.BOUNDS[f]),"stop_hit"].mean()
                  for f in (1,2,3)}
    status=dict(version=deployment["version"],training_cutoff_ms=max(deployment[k]["cutoff"] for k in ("entry","exit")),
        entry_n=deployment["entry"]["samples"],exit_n=deployment["exit"]["samples"],
        exit_snapshots=deployment["exit"]["rows"],folds=folds,pattern_counts=dict(labels),
        historical_losing_paths=sum(c["net_r"]<0 for c in cases),historical_winning_paths=sum(c["net_r"]>0 for c in cases),
        validation=dict(entry_signals=len(eval_e),exit_checkpoints=len(eval_x),entry_rmse_r=rmse(eval_e,"expected_net_r","net_r"),
             stop_brier=rmse(eval_e,"stop_probability","stop_hit")**2,target_brier=rmse(eval_e,"target_probability","target_hit")**2,
             continuation_brier=rmse(eval_x,"continuation_probability","continuation")**2,
             retracement_brier=rmse(eval_x,"retracement_probability","retracement")**2,
             baseline_entry_prevalence_brier=float(np.mean((eval_e.stop_hit-eval_e.fold.map(prior_stop))**2)),
             truly_unused_oos=False, confidence="experimental"),
        provenance=dict(source="evolution21/results/candidates.pkl",ticks="quantum_q5/market via Q7",
                        identity=IDS,sha256=hashes,authority="shadow_only",
                        price_r="Price excursion / original stop distance",net_r="Net P&L / cash risk reserved per lot",
                        false_break="SL before +0.25 price R (proxy)",directional_event="First +/-0.25 price R after checkpoint",
                        history="Archived hypothetical signal trajectories; per-capital fills are in the portfolio report"),
        model_audit=["2.2 Entry/Context: reused causal design, symbol/session/regime shrinkage and closed-bar features.",
                     "2.3 Exit: reused executable tick alignment, original brackets, funding and contract rules.",
                     "2.1 tree/gradient boosting and contextual forecasts: prior evaluations retained; different additional-arm universe.",
                     "Legacy tabular, NanoJev, Quantum SLM: excluded; Q2 audit documents target-derived features.",
                     "Gold XGBoost/GRU: different arm, unverified as-of cutoffs. Survival model deferred; competing terminal prices and censored horizons documented.",
                     "Logistic probabilities and Ridge action values; sparse cells shrink to arm means. Internal uncertainty uses a purged chronological tail."],
        method="Expanding quarterly training; fold zero uses unchanged baseline; costs and capital simulations never multiply training units.")
    atomic_dump(OUT/"training_status.json",status,lambda o,p:p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf8"))
    print("trained",status["version"],status["validation"],flush=True)


if __name__=="__main__":
    with threadpool_limits(limits=1):
        fit_round()
    from .case_reports import run
    run()
