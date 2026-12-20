import numpy as np, pandas as pd
from research import data_inventory as d
from research.parity import DAY


def day_series(tx, days):
    return (
        tx.groupby(tx.request // DAY).net.sum().reindex(days, fill_value=0.0).to_numpy()
    )


def metrics(k, tx, days):
    n = len(tx)
    z = tx.groupby("exit_ms").net.sum().sort_index().to_numpy()
    eq = np.r_[0.0, z.cumsum()]
    dd = np.maximum.accumulate(eq) - eq
    daily = day_series(tx, days)
    loss = tx.loc[tx.net < 0, "net"].sum()
    win = tx.loc[tx.net > 0, "net"].sum()
    risk = (tx.net / tx.risk).mean() if n else np.nan
    return dict(
        system=k,
        n=n,
        days=len(days),
        freq=n / len(days),
        active=len(set(tx.request // DAY)),
        wins=sum(tx.net > 0),
        losses=sum(tx.net < 0),
        flat=sum(tx.net == 0),
        net=tx.net.sum(),
        pf=win / -loss if loss < 0 else np.nan,
        dd=dd.max(),
        mean_r=risk,
        mean_usd=tx.net.mean(),
        best_day=daily.max(),
        net_without_best=tx.net.sum() - daily.max(),
        peak_risk=(tx.total_risk / tx.base).max() if n else 0.0,
        peak_us=(tx.us_risk / tx.base).max() if n else 0.0,
        positive_days=int(sum(daily > 0)),
        return_pct=tx.net.sum() / 100,
    )


def ci(y, days):
    ts = pd.to_datetime(np.array(days) * 86400000, unit="ms")
    groups = pd.Series(ts.to_period("W")).factorize()[0]
    n = max(groups) + 1
    count = np.bincount(groups)
    blocks = np.bincount(groups, weights=y)
    rng = np.random.default_rng(4711)
    i = rng.integers(n, size=(10000, n))
    values = blocks[i].sum(1) / count[i].sum(1)
    lo, hi = np.quantile(values, [0.025, 0.975])
    p = (1 + np.sum(values - values.mean() >= np.mean(y))) / 10001
    return dict(
        weeks=n,
        mean_daily=np.mean(y),
        ci_low=lo,
        ci_high=hi,
        p=p,
        without_best_week=np.sum(y) - blocks.max(),
    )


def holm(x):
    p = np.array(x)
    idx = p.argsort()
    return np.minimum(1, np.maximum.accumulate(p[idx] * np.arange(len(p), 0, -1)))[
        np.argsort(idx)
    ]
