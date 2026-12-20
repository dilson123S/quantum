"""Descomposición contable, sin crear una política adicional."""

import pandas as pd, numpy as np
from research import data_inventory as d
from research.parity import DAY


def run():
    tx = pd.read_parquet(
        d.R / "tickets.parquet", filters=[("code", "==", 1), ("why", ">", 0)]
    )
    pred = pd.read_parquet(
        d.R / "model_predictions.parquet", filters=[("model", "==", "Neural")]
    )
    z = tx[tx.system == "Hybrid"].copy()
    neural = tx[tx.system == "Neural"].copy()
    core = tx[tx.system == "Core"].copy()

    def line(k, t, sign=1):
        return dict(
            component=k,
            n=len(t),
            wins=sum(t.net > 0),
            losses=sum(t.net < 0),
            increment=sign * t.net.sum(),
        )

    added = z[z.strategy == "Z_NEURAL"]
    common = z[z.id.isin(core.id)]
    changed = core[core.id.isin(z.id)]
    delta = common.net.sum() - changed.net.sum()
    dif = [
        line("new_neural", added),
        line("core_displaced", core[~core.id.isin(z.id)], -1),
        line("core_added", z[(z.strategy != "Z_NEURAL") & ~z.id.isin(core.id)]),
        dict(component="same_core_resized", n=len(common), increment=delta),
    ]
    assert abs(sum(i["increment"] for i in dif) - z.net.sum() + core.net.sum()) < 1e-7
    pd.DataFrame(dif).to_csv(d.R / "increment.csv", index=False)
    ss = neural.merge(
        pred[["observation_id", "buy", "sell"]], on="observation_id", validate="1:1"
    )
    ss["expected"] = ss[["buy", "sell"]].max(axis=1)
    ss["month"] = pd.to_datetime(ss.request, unit="ms").dt.month
    ss.groupby(["month", "symbol", "side"]).agg(
        n=("net", "size"),
        usd=("net", "sum"),
        predicted=("expected", "mean"),
        realized=("net_r", "mean"),
        price_cost_r=("execution_cost", "mean"),
    ).to_csv(d.R / "neural_entered.csv")
    agg = tx.groupby(
        ["system", pd.to_datetime(tx.request, unit="ms").dt.month, "side"]
    ).agg(n=("id", "size"), usd=("net", "sum"), r=("net_r", "mean"))
    agg.to_csv(d.R / "months.csv")
    daily = pd.read_csv(d.R / "daily.csv")
    daily["target"] = daily.n.between(2, 5)
    daily["high"] = daily.n > 5
    daily["idle"] = daily.n == 0
    daily.groupby("system").agg(
        target=("target", "sum"),
        high=("high", "sum"),
        idle=("idle", "sum"),
        max_day=("n", "max"),
    ).to_csv(d.R / "frequency_bands.csv")
    health = pd.read_csv(d.R / "training_metrics.csv")
    health.loc[health.groupby(["kind", "fold", "seed"]).inner.idxmin()].to_csv(
        d.R / "selected_epochs.csv", index=False
    )
    v = pd.read_parquet(d.R / "memory_predictions.parquet")
    ix = np.load(d.R / "memory_neighbors.npy")
    assert len(ix) == len(pred)
    assert set(pred.observation_id) == set(v.observation_id)
    combined = pd.read_csv(d.R / "portfolio_comparison.csv")
    print(pd.DataFrame(dif).to_string(index=False), flush=True)
    print(agg.loc[["Core", "Neural", "Hybrid"]].to_string(), flush=True)
    print(
        "selected",
        ss.expected.mean(),
        "realized",
        ss.net_r.mean(),
        "mean costs",
        ss.execution_cost.mean(),
        flush=True,
    )
