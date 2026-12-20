import io, time, sys, os
import numpy as np, pandas as pd
from research import data_inventory as d


def run():
    d.inventory()
    from common import Q5
    from data.bar_builder import bars
    from features.regime import values
    from strategies.q_impulse import detect
    from simulation.position_engine import run_rows
    from strategies.base_strategy import stream
    from data.tick_reader import tape

    out = []

    def measure(task, fn, n):
        a = time.perf_counter()
        res = fn()
        out.append([task, n, time.perf_counter() - a])
        return res

    s = d.SY[1]
    days = d.days[:8]
    raw = measure(
        "read", lambda: [(Q5 / "market" / s / f"{i}.npz").read_bytes() for i in days], 8
    )

    def dec(r):
        with np.load(io.BytesIO(r)) as z:
            return z["t"], z["b"], z["s"]

    arrays = measure("decompress", lambda: list(map(dec, raw)), 8)
    n = sum(len(z[0]) for z in arrays)
    q = measure(
        "decode",
        lambda: [
            (
                z[0].cumsum(dtype="i8") + i * 86400000,
                z[1].cumsum(dtype="i8"),
                z[1].cumsum(dtype="i8") + z[2],
            )
            for i, z in zip(days, arrays)
        ],
        n,
    )
    b = measure("bars", lambda: pd.concat([bars(s, x, 5) for x in q]), n)
    measure("features", lambda: values(b), len(b))
    from features.regime import panel as combine

    panel = combine({tf: pd.concat([bars(s, x, tf) for x in q]) for tf in (5, 15, 60)})
    panel = panel.loc[panel.close_time < d.end * 86400000]
    ev = measure(
        "signals",
        lambda: list(stream(panel.itertuples(index=False), "IMPULSE", "base")),
        len(panel),
    )
    req = pd.read_csv(d.C / "cache/signals.csv", float_precision="round_trip").to_dict(
        "records"
    )
    measure("barriers_execution", lambda: run_rows(req[:20]), min(20, len(req)))
    from reference import original

    z = original()
    measure(
        "labels",
        lambda: [
            ((u["exit"] - u["entry"]) * u["side"] - u["fee"])
            / abs(u["entry"] - u["sl"])
            for u in z[0]
        ],
        len(z[0]),
    )
    measure("portfolio", lambda: z[2](z[0], z[1]), len(z[0]))
    measure("write", lambda: b.to_parquet(d.W / "experiments/profile.parquet"), len(b))
    df = pd.DataFrame(out, columns=["task", "n", "seconds"])
    df.to_csv(d.R / "profiling_results.csv", index=False)
    print(df)
