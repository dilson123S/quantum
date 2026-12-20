"""Diagnóstico histórico de deterioro, sin servicio ni facultad de promoción."""

import numpy as np, pandas as pd
from nanojev.datasets import load
from nanojev.temporal_validation import folds
from research import data_inventory as d
from research.frequency_analysis import ci, holm
from research.parity import DAY


def run():
    v, x, y, ok = load()
    p = pd.read_parquet(
        d.R / "model_predictions.parquet",
        filters=[("model", "in", ["Neural", "Logit", "LightGBM"])],
    )
    metrics = []
    drift = []
    by = []
    errors = {}
    losstest = []
    bins = []
    tickets = pd.read_parquet(
        d.R / "tickets.parquet", filters=[("code", "==", 1), ("why", ">", 0)]
    )
    for f, (tr, va, ca, te) in folds(v.request.to_numpy(), d.CFG):
        train = tr[ok[tr]]
        ix = te[ok[te]]
        obs = v.observation_id.to_numpy()[ix]
        real = y[ix, :, 1]
        rows = p[p.fold == f]
        frame = v.filter(regex="^ctx_")
        for k in ["Neural", "Logit", "LightGBM", "Constant", "Barrier"]:
            a = (
                rows[rows.model == ("Neural" if k in ("Constant", "Barrier") else k)]
                .set_index("observation_id")
                .loc[obs]
            )
            val = (
                a[["buy", "sell"]].to_numpy()
                if k != "Barrier"
                else a[["buy_barrier", "sell_barrier"]].to_numpy()
            )
            if k == "Constant":
                val = np.tile(y[train, :, 1].mean(0), (len(ix), 1))
            err = val - real
            loss = np.square(err).mean(1)
            e = pd.Series(loss, index=v.day_i.values[ix]).groupby(level=0).mean()
            errors[f, k] = e
            metrics.append(
                dict(
                    model=k,
                    fold=f,
                    n=len(ix),
                    mse=loss.mean(),
                    mae=abs(err).mean(),
                    pred=val.mean(),
                    real=real.mean(),
                    bias=err.mean(),
                    directional_accuracy=np.mean(val.argmax(1) == real.argmax(1)),
                    disagreements=int(rows[rows.model == "Neural"].disagree.sum())
                    if k == "Neural"
                    else np.nan,
                )
            )
            for side in range(2):
                bins0 = np.digitize(val[:, side], [-0.2, -0.1, 0, 0.1, 0.2])
                for level in np.unique(bins0):
                    sel = bins0 == level
                    bins.append(
                        dict(
                            model=k,
                            fold=f,
                            side=side + 1,
                            bin=level,
                            n=sel.sum(),
                            forecast=val[sel, side].mean(),
                            outcome=real[sel, side].mean(),
                        )
                    )
            if k not in ["Logit", "Neural", "LightGBM"]:
                continue
            for s in d.SY:
                mask = v.symbol.values[ix] == s
                tx = tickets[
                    (tickets.system == k)
                    & (tickets.symbol == s)
                    & (tickets.request.isin(v.request.values[te]))
                ]
                by.append(
                    dict(
                        fold=f,
                        model=k,
                        symbol=s,
                        mse=loss[mask].mean(),
                        bias=err[mask].mean(),
                        pred=val[mask].mean(),
                        real=real[mask].mean(),
                        cost=y[ix[mask], :, -1].mean(),
                        n=len(tx),
                        net=tx.net.sum(),
                        mean_r=(tx.net / tx.risk).mean(),
                        frequency=len(tx) / len(e),
                    )
                )
        for s in d.SY:
            aa = frame.iloc[train[v.symbol.values[train] == s]]
            bb = frame.iloc[te[v.symbol.values[te] == s]]
            z = (bb.mean() - aa.mean()) / aa.std().replace(0, np.nan)
            drift.extend(
                dict(
                    fold=f,
                    symbol=s,
                    feature=k,
                    train=aa[k].mean(),
                    test=bb[k].mean(),
                    shift_sd=z[k],
                )
                for k in z.index
            )
        for k in ["Constant", "LightGBM", "Logit", "Barrier"]:
            delta = errors[f, k] - errors[f, "Neural"]
            losstest.append(dict(fold=f, control=k, **ci(delta.values, delta.index)))
    a = pd.DataFrame(losstest)
    a["p_holm"] = holm(a.p)
    for k, b in [
        ("predictive", metrics),
        ("predictive_tests", a),
        ("calibration_bins", bins),
        ("drift", drift),
        ("monitor", by),
    ]:
        pd.DataFrame(b).to_csv(d.R / (k + ".csv"), index=False)
    perf = pd.read_csv(d.R / "portfolio_comparison.csv").set_index("system")
    generalizes = all(
        i["mean_daily"] > 0 for i in losstest if i["control"] != "Barrier"
    )
    positive = perf.loc["Neural", "net"] > 0 and perf.loc["Hybrid", "delta"] > 0
    d.save(
        "governance.json",
        dict(
            champion="Core",
            challengers=["Logit", "LightGBM", "Neural", "Hybrid"],
            auto_promote=False,
            orders=False,
            live_fit=False,
            observed_predictive_improvement=generalizes,
            positive_economic_screen=bool(positive),
            evidence="Historical only",
        ),
    )
    if not positive:
        pd.DataFrame(
            [
                dict(
                    variant=k,
                    k_neighbors=32,
                    status="omitida por puerta económica",
                    executed=False,
                    delta=np.nan,
                )
                for k in ("Memory", "Neural+Memory")
            ]
        ).to_csv(d.R / "memory_results.csv", index=False)
    print("prediction", generalizes, "economics", positive)
