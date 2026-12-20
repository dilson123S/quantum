"""Reproducible EUR-only walk-forward and protected shared-capital replay, no broker calls."""
import json

import numpy as np
import pandas as pd
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from evolution21.data import CORE, IDS, OUT as HISTORY
from evolution22.portfolio import CAPITAL, OUT as PREVIOUS, protected_consider
from specialist_lab.validation import Allocation, BOUNDS, OUT as LAB, archive, block_draw, measurements
from .eur import ARMS, MODEL, OUT, SESSIONS, inputs, version


def train(rows):
    x = [inputs(r, r["spread_stop"]) for r in rows.to_dict("records")]
    vec = DictVectorizer(sparse=False)
    sc = StandardScaler()
    z = sc.fit_transform(vec.fit_transform(x))
    ridge = Ridge(alpha=80).fit(z, rows.r.clip(-3, 3))
    coef = ridge.coef_ / sc.scale_
    return dict(last_exit_ms=int(rows.exit_ms.max()), train_n=len(rows),
                intercept=float(ridge.intercept_ - sc.mean_ @ coef),
                coefficients=dict(zip(vec.get_feature_names_out(), coef)), support=rows.groupby("arm").size().to_dict(),
                expected_cost=rows.assign(c=(rows.gross-rows.net)/rows.unit_risk).groupby("arm").c.median().to_dict())


def forecasts(paths):
    eur = paths[(paths.cost == 1) & paths.arm.isin(ARMS) & paths.session.isin(SESSIONS)]
    parts = []
    for fold in (1, 2, 3):
        before = eur[eur.exit_ms < BOUNDS[fold]]
        model = train(before)
        test = eur[eur.fold == fold].copy()
        assert model["last_exit_ms"] < test.signal_ms.min()
        test["ridge"] = [model["intercept"] + sum(v * model["coefficients"].get(k, 0.) for k, v in inputs(r, r["spread_stop"]).items())
                         for r in test.to_dict("records")]
        test["ridge_support"] = test.arm.map(model["support"])
        test["ridge_cost"] = test.arm.map(model["expected_cost"])
        test["train_n"] = len(before)
        test["last_exit_ms"] = model["last_exit_ms"]
        test["model_version"] = version(model)
        parts.append(test[IDS + ["fold", "ridge", "ridge_support", "ridge_cost", "train_n", "last_exit_ms", "model_version"]])
    model = train(eur)
    packet = dict(model=model, version=version(model), training="historical_reused_only", authority="advisory")
    temp = MODEL.with_suffix(".tmp")
    temp.write_text(json.dumps(packet, indent=2, allow_nan=False), encoding="utf8")
    temp.replace(MODEL)
    return pd.concat(parts).merge(pd.read_pickle(HISTORY/"forecasts.pkl")[IDS + ["return_boost", "support", "expected_cost_r"]],
                                 on=IDS, validate="one_to_one")


def replay(data, cost, policy, priors):
    d = data.copy()
    if policy == "ridge":
        d[["return_boost", "support", "expected_cost_r"]] = d[["ridge", "ridge_support", "ridge_cost"]].to_numpy()
    d["core"] = d.arm.isin(CORE)
    d["priority"] = [priors[str(f)]["evidence"].get(a, {}).get("stress_mean_r") or 0. if c else v
                     for f, a, c, v in zip(d.fold, d.arm, d.core, d.return_boost)]
    book = Allocation(BOUNDS[1], BOUNDS[-1], cost, initial=CAPITAL,
                      arm_limits={a: .001 for a in d.arm.unique() if a != CORE[0]})
    log = []
    for row in d.sort_values(["fill_ms", "core", "priority", "quality", "arm", "symbol"],
                             ascending=[True, False, False, False, True, True]).itertuples():
        book.advance(row.fill_ms)
        reason = protected_consider(book, row)
        log.append(dict(zip(IDS, (row.arm, row.symbol, row.signal_ms)), fold=row.fold, cost=cost, policy=policy, reason=reason))
    book.advance(BOUNDS[-1]-1)
    assert not book.open and np.isclose(book.balance, book.equity)
    ledger = pd.DataFrame(book.closed).merge(d[IDS + ["core", "session", "fold"]], on=IDS, validate="one_to_one")
    return ledger, log, dict(dd_pct=100*book.drawdown, peak_risk_pct=100*book.peak_risk, peak_family_pct=100*book.peak_group)


def main():
    OUT.mkdir(exist_ok=True)
    paths = pd.read_pickle(HISTORY/"candidates.pkl")
    with threadpool_limits(1):
        pred = forecasts(paths)
    pred.to_csv(OUT/"eur_forecasts.csv",index=False)
    data = paths[paths.arm.isin((*ARMS, *CORE)) & paths.fold.gt(0)].merge(pred, on=IDS + ["fold"], how="left", validate="many_to_one")
    data = data[data.arm.isin(CORE) | data.ridge.notna()]
    base = pd.read_pickle(PREVIOUS/"portfolio_fills.pkl")
    priors = json.loads((LAB/"specialist_selection.json").read_text())
    metrics, folds, audit, attributions, log, ledgers, opportunities = [], [], [], [], [], [], []
    def measure(df, dates=BOUNDS):
        return measurements(df, dates[1], dates[-1], tuple(archive.SPECS))
    for cost in (1., 1.5, 2.):
        control = base[(base.cost == cost) & (base.policy == "core")]
        _, ref = measure(control)
        for policy in ("ridge", "return_boost"):
            d = data[data.cost == cost]
            fills, events, limits = replay(d, cost, policy, priors)
            fills["policy"] = policy
            ledgers.append(fills)
            log.extend(events)
            stats, vec = measure(fills)
            extra = fills[~fills.core]
            paired = control.set_index(IDS).net.to_frame("base").join(fills[fills.core].set_index(IDS).net.rename("paired"), how="outer")
            paired["change"] = np.select([paired.base.isna(), paired.paired.isna()], ["new_core","displaced_core"], default="retained_core")
            paired["delta"] = paired.paired.fillna(0)-paired.base.fillna(0)
            audit.append(paired.reset_index().assign(cost=cost, policy=policy))
            delta = fills.net.sum()-control.net.sum()
            assert np.isclose(delta, extra.net.sum()+paired.delta.sum())
            ex_cash = measure(extra)[1][-1]
            metrics.append(dict(cost=cost, policy=policy, **stats, **limits, delta_core_usd=delta, extra_n=len(extra),
                                extra_net_usd=extra.net.sum(), displaced_n=int(paired.paired.isna().sum()),
                                core_delta_usd=paired.delta.sum(), daily_core_extra_corr=np.corrcoef(ref[-1],ex_cash)[0,1] if np.std(ex_cash)>0 else None,
                                **block_draw(*vec,ref[-1])))
            for fold in (1,2,3):
                g = fills[fills.fold == fold]
                ctrl = control[control.fold == fold]
                folds.append(dict(cost=cost,policy=policy,fold=fold,extra_n=(~g.core).sum(),net_usd=g.net.sum(),
                                  delta_usd=g.net.sum()-ctrl.net.sum()))
            ev = pd.DataFrame(events)
            ex = d.loc[~d.arm.isin(CORE), IDS + ["session"]].merge(ev[IDS+["reason"]],on=IDS,validate="one_to_one")
            for (arm,ses),g in ex.groupby(["arm","session"]):
                actual = extra[(extra.arm == arm) & (extra.session == ses)]
                attributions.append(dict(cost=cost,policy=policy,arm=arm,session=ses,signals=len(g),fills=len(actual),
                                         net_usd=actual.net.sum(),mean_net_usd=actual.net.mean(),gross_usd=actual.gross.sum()))
            for reason,g in ex.groupby("reason"):
                opportunities.append(dict(cost=cost,policy=policy,reason=reason,n=len(g)))
            print(cost, policy, len(extra), round(delta,2),flush=True)
    for name,rows in (("metrics",metrics),("folds",folds),("arm_session",attributions),("rejections",opportunities),("decisions",log)):
        pd.DataFrame(rows).to_csv(OUT/f"eur_{name}.csv",index=False)
    pd.concat(audit).to_csv(OUT/"eur_displacements.csv",index=False)
    pd.concat(ledgers).to_pickle(OUT/"eur_fills.pkl")


if __name__ == "__main__":
    main()
