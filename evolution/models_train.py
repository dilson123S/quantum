"""Build the retrospective reference, fixed logistic challenger and its audit."""
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from .models import FEATURES, REGIMES, OUT, ROOT, digest, predict, vector

LAB = ROOT.parent / "data" / "experiments"
Q7 = LAB / "quantum_q7"
Q71 = LAB / "quantum_q71"
CLOSES = Q71 / "outputs" / "robustness_closes.csv"


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as out:
        json.dump(obj, out, ensure_ascii=False, indent=2, allow_nan=False)
        tmp = Path(out.name)
    tmp.replace(path)


def record_version(model, trained_at, *, out=OUT, evaluation=None):
    key=model["hash"]
    write(out/"versions"/(key+".json"),model)
    meta=out/"versions"/(key+".metadata.json")
    if not meta.exists():
        write(meta,dict(id=model["id"],version_hash=key,trained_at=trained_at,dataset=model["dataset"],
                        dataset_hash=model["dataset_hash"],decision_features=model["features"],
                        limitations=model["limitations"],evaluation=evaluation,
                        promotions="governance.sqlite3 / history",authority="shadow_only"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def historical():
    sys.path.insert(0, str(Q7))
    try:
        import replay
        with CLOSES.open() as src:
            rows = [r for r in csv.DictReader(src) if r["scenario"] == "30s_x1"]
        samples = []
        for symbol in sorted({r["symbol"] for r in rows}):
            book = replay.feature_book(symbol)
            for row in (r for r in rows if r["symbol"] == symbol):
                signal = int(row["signal_ms"])
                f = book.loc[signal].to_dict()
                if not f["gate"] or not f["warm"] or f["regime"] == "expansión":
                    raise ValueError("Historical join disagrees with accepted B1-NE")
                if int(f["side"]) != int(row["side"]):
                    raise ValueError("Signal direction mismatch")
                risk, net = float(row["risk"]), float(row["net"])
                cost = sum(float(row[k]) for k in ("spread", "slip", "fee")) - float(row["swap"])
                if abs(net + cost - float(row["gross"])) > 1e-6:
                    raise ValueError("Unreconciled historical cost")
                samples.append(dict(id=f"{symbol}/{signal}", symbol=symbol, decision_ms=int(row["fill_ms"]),
                    exit_ms=int(row["exit_ms"]), features=f, net=net, r=net/risk, cost_r=cost/risk,
                    source="historical", exit_regime=book.regime.asof(int(row["exit_ms"])), fold=int(row["fold"])))
    finally:
        sys.path.remove(str(Q7))
    return sorted(samples, key=lambda r: (r["decision_ms"], r["id"]))


def fit(rows, asof_ms, dataset, *, fallback_cost_r=None):
    rows = sorted((r for r in rows if r["decision_ms"] <= r["exit_ms"] < asof_ms),
                  key=lambda r: (r["decision_ms"], r["id"]))
    if len(rows) < 30:
        raise ValueError("Need at least 30 mature observations")
    boundary = rows[len(rows)*2//3]["decision_ms"]
    train = [r for r in rows if r["exit_ms"] < boundary]
    cal = [r for r in rows if r["decision_ms"] >= boundary]
    def xy(group):
        return ([vector(r["features"], r["decision_ms"]) for r in group], [r["r"] > 0 for r in group])
    x, y = xy(train)
    cx, cy = xy(cal)
    if min(len(set(y)), len(set(cy))) != 2:
        raise ValueError("Need both classes in fit and calibration windows")
    scaler = StandardScaler().fit(x)
    base = LogisticRegression(C=0.3, max_iter=500).fit(scaler.transform(x), y)
    scores = base.decision_function(scaler.transform(cx)).reshape(-1, 1)
    platt = LogisticRegression(C=1).fit(scores, cy)
    econ = train + cal
    measured_costs=[r["cost_r"] for r in econ if r["cost_r"] is not None]
    if not measured_costs and fallback_cost_r is None:
        raise ValueError("Missing cost reference")
    transitions={}
    for r in econ:
        if r.get("exit_regime") in REGIMES:
            table=transitions.setdefault(r["features"]["regime"],{k:0 for k in sorted(REGIMES)})
            table[r["exit_regime"]]+=1
    model = dict(id="evolution-logistic-v1", version=1, features=FEATURES,
        dataset=dataset, dataset_hash=digest([[r["id"],r["decision_ms"],r["exit_ms"],
        vector(r["features"],r["decision_ms"]),r["r"],r["cost_r"],r.get("exit_regime")] for r in econ]),
        exit_regime_counts=transitions,last_label_ms=max(r["exit_ms"] for r in econ), mean=scaler.mean_.tolist(),
        scale=scaler.scale_.tolist(), weights=base.coef_[0].tolist(), intercept=float(base.intercept_[0]),
        cal_slope=float(platt.coef_[0,0]), cal_intercept=float(platt.intercept_[0]),
        win_mean_r=float(np.mean([r["r"] for r in econ if r["r"] > 0])),
        nonwin_mean_r=float(np.mean([r["r"] for r in econ if r["r"] <= 0])),
        cost_r=float(np.mean(measured_costs)) if measured_costs else fallback_cost_r,
        cost_observations=len(measured_costs),cost_basis="observed in fit corpus" if measured_costs else "Q71 historical cost proxy",
        n_fit=len(train), n_cal=len(cal),
        train_end_label_ms=max(r["exit_ms"] for r in train), first_cal_ms=boundary,
        purged=len(rows)-len(econ), training_prior=float(np.mean(y)),
        limitations=["conditional on B1-NE accepted signals","cost mean in units of initial risk",
                     "entropy measures binary predictive ambiguity, not parameter uncertainty",
                     "retrospective model selection and small cohorts"])
    return dict(model, hash=digest(model))


def evaluate(rows, model):
    scored = []
    for r in rows:
        p = predict(r["features"], r["decision_ms"], model)
        scored.append(dict(id=r["id"], decision_ms=r["decision_ms"], exit_ms=r["exit_ms"],
            model_hash=model["hash"], p=p["probability_favorable"], expected_r=p["expected_net_r"],
            r=r["r"], net=r["net"], cost_r=r["cost_r"], prior=model["training_prior"]))
    return scored


def metrics(rows):
    chosen = [r for r in rows if r["expected_r"] > 0]
    bins = []
    for i in range(5):
        part = [r for r in rows if i/5 <= r["p"] < (i+1)/5 or (i == 4 and r["p"] == 1)]
        if part:
            bins.append(dict(lo=i/5, hi=(i+1)/5, n=len(part), predicted=float(np.mean([r["p"] for r in part])),
                             observed=float(np.mean([r["r"]>0 for r in part]))))
    def net(group):
        return sum(r["net"] for r in group)
    return dict(n=len(rows), accepted=len(chosen), champion_net_usd=net(rows), challenger_net_usd=net(chosen),
        incremental_net_usd=net(chosen)-net(rows),
        incremental_r_per_opportunity=(sum(r["r"] for r in chosen)-sum(r["r"] for r in rows))/len(rows),
        brier=float(np.mean([(r["p"]-(r["r"]>0))**2 for r in rows])),
        prior_brier=float(np.mean([(r["prior"]-(r["r"]>0))**2 for r in rows])), calibration_bins=bins)


def forest_comparison(rows):
    """Fixed shallow forest as a secondary benchmark on the identical purged folds."""
    from sklearn.ensemble import RandomForestClassifier
    scores=[]
    for fold in (1,2,3):
        test=[r for r in rows if r["fold"]==fold]
        start=min(r["decision_ms"] for r in test)
        pool=[r for r in rows if r["fold"]<fold and r["exit_ms"]<start]
        ref=fit(pool,start,"Q71 historical 30s_x1")
        fit_rows=[r for r in pool if r["exit_ms"]<ref["first_cal_ms"]]
        calibration=[r for r in pool if r["decision_ms"]>=ref["first_cal_ms"]]
        def x(group):
            return [vector(r["features"],r["decision_ms"]) for r in group]
        forest=RandomForestClassifier(n_estimators=64,max_depth=2,min_samples_leaf=5,
                                      random_state=71,n_jobs=1)
        forest.fit(x(fit_rows),[r["r"]>0 for r in fit_rows])
        def raw(group):
            return forest.predict_proba(x(group))[:,1].reshape(-1,1)
        cal=LogisticRegression(C=1).fit(raw(calibration),[r["r"]>0 for r in calibration])
        for r,p in zip(test,cal.predict_proba(raw(test))[:,1],strict=True):
            expected=float(p*ref["win_mean_r"]+(1-p)*ref["nonwin_mean_r"])
            scores.append(dict(r,p=float(p),expected_r=expected,prior=ref["training_prior"]))
    return metrics(scores)


def inventory():
    base=ROOT.parent
    records=[]
    for d in (base/"data",base/"ml"):
        for ext in ("*.joblib","*.pt","*.gguf","*.safetensors"):
            for path in sorted(d.rglob(ext)):
                if "checkpoint-" in str(path) or path.name in {"scheduler.pt","optimizer.pt"}:
                    continue
                relative=path.relative_to(base).as_posix()
                contaminated="quantum-slm/" in relative or "nanojev" in path.name
                records.append(dict(path=relative,size_bytes=path.stat().st_size,
                    status="excluded_label_derived_features" if contaminated else "withheld_unverified_for_B1_NE",
                    authority="none"))
    return records


def build():
    rows = historical()
    scores, folds = [], []
    for fold in (1, 2, 3):
        test = [r for r in rows if r["fold"] == fold]
        start = min(r["decision_ms"] for r in test)
        model = fit([r for r in rows if r["fold"] < fold], start, "Q71 historical 30s_x1")
        fold_scores = evaluate(test, model)
        scores += fold_scores
        folds.append(dict(fold=fold, first_test_ms=start, last_fit_label_ms=model["last_label_ms"],
                          n_fit=model["n_fit"], n_cal=model["n_cal"], purged=model["purged"],
                          metrics=metrics(fold_scores)))
    model = fit(rows, max(r["exit_ms"] for r in rows)+1, "Q71 historical 30s_x1")
    write(OUT/"challenger.json",model)
    report = dict(trained_at=datetime.now(timezone.utc).isoformat(), model_hash=model["hash"],
        dataset_sha256=sha(CLOSES), q7_engine_sha256=sha(Q7/"engine.py"), observations=len(rows),
        champion=dict(id="B1-NE", config_hash=sha(Q7/"Q7_PROTOCOL.md"),manifest_hash=sha(Q71/"Q71_B1_NE_SHADOW_MANIFEST.json")),
        folds=folds, aggregate=metrics(scores), independent_oos=False, promotion="blocked",
        economics="Matched subset of already accepted trades, fixed original sizes; no account-path replay.",
        evaluation="Expanding historical quarters, fixed 2:1 chronological fit/calibration with maturity purge; reject predicted net R <= 0. No threshold tuning.",
        local_audit=dict(source="data/experiments/quantum_q2/Q2_AI_LEAKAGE_AUDIT.md",
            sha256=sha(LAB/"quantum_q2"/"Q2_AI_LEAKAGE_AUDIT.md"),
            excluded=["NanoJev production label-derived scores","quantum-slm result-derived inputs"],
            withheld=["legacy joblib and torch weights lack independent point-in-time provenance",
                      "post-period six-bar observer", "Kronos/Kev corpus provenance unverified"],
            reused=["Q7 closed H1 and H4 feature calculation","Q71 tick costs and matured labels"]),
        local_artifacts=inventory(), shallow_forest_benchmark=forest_comparison(rows),
        alternatives="Constant prior, regularized logistic and fixed shallow forest; no hyperparameter search.")
    record_version(model,report["trained_at"],evaluation=report["aggregate"])
    write(OUT/"walk_forward_predictions.json",scores)
    write(OUT/"evaluation.json",report)
    print(json.dumps(report["aggregate"],ensure_ascii=False))


if __name__ == "__main__":
    build()
