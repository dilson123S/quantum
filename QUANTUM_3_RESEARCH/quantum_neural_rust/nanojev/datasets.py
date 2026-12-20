import numpy as np, pandas as pd
from research import data_inventory as d
from research.experiences import TF, WIDTH, F, core
from nanojev.temporal_validation import normal


def load():
    v = (
        pd.read_parquet(d.R / "market_sequences.parquet")
        .sort_values(["request", "sym"])
        .reset_index(drop=True)
    )
    cols = "observation_id action why net_r gross_r mfe mae ret15 ret30 ret60 ret90 execution_cost".split()
    y = pd.read_parquet(
        d.R / "economic_experiences.parquet", columns=cols, filters=[("action", ">", 0)]
    )
    y = y.set_index(["observation_id", "action"]).sort_index()
    assert len(y) == 2 * len(v) and y.index.is_unique
    y = y.loc[v.observation_id.values].to_numpy().reshape(len(v), 2, -1)
    # explicit reindex, preserving both actions even on unexecutable paths
    good = (y[:, :, 0] > 0).all(1) & np.isfinite(y).all(axis=(1, 2))
    x = v.filter(regex="^ctx_").to_numpy("f4")
    assert np.isfinite(x).all()
    return v, np.ascontiguousarray(x), y.astype("f4"), good


def banks(v, train):
    buf = []
    take = []
    stats = {}
    for k, w in zip(TF, WIDTH):
        ix = np.empty(len(v), dtype="i8")
        parts = []
        off = 0
        cut = v.request.iloc[train].max()
        fits = []
        for j, s in enumerate(d.SY):
            z = pd.read_parquet(
                d.R / f"features_{j}_{k}.parquet", columns=F + ["close_time"]
            )
            f = z[F].to_numpy("f4")
            fits.append(f[z.close_time <= cut])
            mask = v.sym.values == j
            ix[mask] = v.loc[mask, "i" + str(k)].values + off
            assert (z.close_time.values[ix[mask] - off] <= v.request.values[mask]).all()
            off += len(f)
            parts.append(f)
        f = np.concatenate(fits)
        mu, sd = normal(f[np.isfinite(f).all(1)])
        stats[k] = (mu, sd)
        buf.append(np.nan_to_num((np.vstack(parts) - mu) / sd).clip(-12, 12))
        take.append(ix)
    return buf, np.stack(take, 1), stats
