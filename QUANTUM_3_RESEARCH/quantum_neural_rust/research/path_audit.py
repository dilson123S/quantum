"""Oráculo NumPy independiente para las entradas nuevas. Sin usar llamadas nativas."""

import numpy as np, pandas as pd
from research import data_inventory as d


def run():
    rows = pd.read_parquet(
        d.R / "tickets.parquet",
        filters=[
            ("system", "in", ["Neural", "Hybrid"]),
            ("code", "==", 1),
            ("strategy", "==", "Z_NEURAL"),
        ],
    )
    rows = rows.drop_duplicates("observation_id").sort_values(["symbol", "request"])
    scores = pd.read_parquet(
        d.R / "model_predictions.parquet", filters=[("model", "==", "Neural")]
    ).set_index("observation_id")
    records = []
    for x in rows.itertuples():
        d.room()
        t, b, a = d.ticks(x.symbol, int(x.request // 86400000))
        g = scores.loc[int(x.observation_id)]
        assert x.side == (1 if g.buy >= g.sell else -1) and max(g.buy, g.sell) >= 0.1
        j = t.searchsorted(x.request + 1000)
        assert t[j] <= x.request + 6000
        v = a if x.side == -1 else b
        px = int((b if x.side == -1 else a)[j])
        dist = max(1, int(np.floor(x.atr + 0.5)))
        sl = px - x.side * dist
        tp = px + x.side * ((3 * dist + 1) // 2)
        assert x.side * (v[j] - sl) >= d.contracts[x.symbol]["level"]
        last = t.searchsorted(x.request + 3600000)
        mv = (v[j : last + 1] - px) * x.side
        hit = np.nonzero((mv <= -dist) | (mv >= (3 * dist + 1) // 2))[0]
        end = j + hit[0] if len(hit) else last
        assert end < len(t) and np.all(np.diff(t[j : end + 1]) <= 60000)
        out = (
            1
            if mv[end - j] <= -dist
            else 2
            if mv[end - j] >= (3 * dist + 1) // 2
            else 3
        )
        exit_price = tp if out == 2 else v[end]
        net = (x.side * (exit_price - px) - x.fee) / dist
        assert (px, sl, tp, t[j], exit_price, t[end], out) == (
            x.entry,
            x.sl,
            x.tp,
            x.entry_ms,
            x.exit,
            x.exit_ms,
            x.why,
        )
        assert abs(net - x.net_r) < 1e-9
        assert abs(max(0, mv[: end - j + 1].max()) / dist - x.mfe) < 1e-8
        assert abs(max(0, -mv[: end - j + 1].min()) / dist - x.mae) < 1e-8
        records.append(
            dict(
                observation_id=int(x.observation_id),
                status="ok",
                symbol=x.symbol,
                ticks=end - j + 1,
                why=out,
                net_r=net,
            )
        )
    z = pd.DataFrame(records)
    z.to_csv(d.R / "paths_verified.csv", index=False)
    print(
        "NumPy oracle",
        len(z),
        "distinct trajectories",
        z.ticks.sum(),
        "ticks inspected including overlaps",
    )
