import numpy as np, pandas as pd, time
from research.parity import core, qbar, M, DAY, matrix, mark, MARKS, COL
from research import data_inventory as d
from data.session_calendar import schedule
from data.tick_reader import tape

TF = [5, 15, 60]
WIDTH = [64, 32, 24]
F = [
    "lr",
    "body",
    "range",
    "upper",
    "lower",
    "atr_rel",
    "spread_rel",
    "intensity",
    "position",
]


def bank(frame):
    z = frame.loc[frame.complete].copy().reset_index(drop=True)
    o, h, l, c = [z[k] for k in ["open", "high", "low", "close"]]
    atr = pd.Series(core.atr(matrix(z[["open", "high", "low", "close"]])))
    hi = h.rolling(14).max()
    lo = l.rolling(14).min()
    z["atr"] = atr
    z[F] = pd.DataFrame(
        dict(
            lr=np.log(c / c.shift()),
            body=(c - o) / atr,
            range=(h - l) / atr,
            upper=(h - np.maximum(o, c)) / atr,
            lower=(np.minimum(o, c) - l) / atr,
            atr_rel=atr / c,
            spread_rel=z.median_spread / atr,
            intensity=np.log1p(z.tick_count),
            position=(c - lo) / (hi - lo).replace(0, np.nan),
        )
    )
    z["er"] = c.diff(12) / c.diff().abs().rolling(12).sum()
    z["trend"] = c.diff(12) / atr
    z["vol"] = atr / atr.shift().rolling(60).median()
    return z.replace([np.inf, -np.inf], np.nan)


def features():
    allm = []
    univ = {}
    for j, s in enumerate(d.SY):
        stores = {k: [] for k in TF}
        for day in range(d.begin, d.end):
            if day % 10 == 0:
                d.room()
            q = d.ticks(s, day)
            if not len(q[0]):
                continue
            for k in TF:
                stores[k].append(qbar(q, k, s))
        frames = {}
        for k in TF:
            f = bank(pd.concat(stores[k], ignore_index=True))
            frames[k] = f
            f.to_parquet(d.R / f"features_{j}_{k}.parquet", index=False)
        x = frames[5]
        univ[j] = x.set_index("close_time").lr.where(
            x.close_time.diff().eq(5 * M).values
        )
        t = x.close_time.to_numpy()
        day = t // DAY
        allowed = np.isin(day, d.days) & (t % DAY >= 5 * M)
        ny = {k: schedule(k) for k in d.days}
        close = np.array([ny.get(int(k), (0, 0, 0))[2] for k in day])
        opening = np.array([ny.get(int(k), (0, 0, 0))[1] for k in day])
        good = allowed & (t + 90 * M + 5000 < close)
        z = pd.DataFrame(
            dict(
                symbol=s,
                sym=j,
                request=t,
                day_i=day,
                atr=x.atr,
                observation_id=t * 10 + j,
            )
        )
        for k, w in zip(TF, WIDTH):
            f = frames[k]
            ts = f.close_time.to_numpy()
            ix = np.asarray(core.asof(ts, t))
            z["i" + str(k)] = ix
            valid = np.isfinite(f[F]).all(axis=1).rolling(w).sum().eq(w).to_numpy()
            good &= (ix >= w - 1) & valid[ix] & (t - ts[ix] < k * M)
            z[f"ctx_trend{k}"] = f.trend.values[ix]
            z[f"ctx_er{k}"] = f.er.values[ix]
            z[f"ctx_vol{k}"] = f.vol.values[ix]
            for a in F:
                z[f"ctx_{a}{k}"] = f[a].values[ix]
        for h in range(4):
            z["ctx_asset" + str(h)] = int(h == j)
        z["ctx_sin"] = np.sin(2 * np.pi * t / DAY)
        z["ctx_cos"] = np.cos(2 * np.pi * t / DAY)
        z["ctx_ny"] = (t - opening) / DAY
        z["ctx_usa"] = (t >= opening).astype(int)
        z["ctx_asia"] = (t % DAY < 7 * 60 * M).astype(int)
        z["ctx_cost"] = (x.median_spread + d.contracts[s]["fee_ticks"]) / x.atr
        z["ctx_momentum"] = x.close.diff(3) / x.atr
        allm.append(z[good].dropna())
        print(s, len(allm[-1]), flush=True)
    z = pd.concat(allm, ignore_index=True).sort_values("request").reset_index(drop=True)
    for j in univ:
        v = z.request.map(univ[j])
        z["ctx_missing" + str(j)] = v.isna().astype(int)
        z["ctx_ret" + str(j)] = v.fillna(0.0)
    z.to_parquet(d.R / "market_sequences.parquet", index=False)
    return z


def one(q, z, s, mode="base", fixed=False):
    c = d.contracts[s]
    dec = z.request.to_numpy()
    side = z.side.to_numpy()
    w = np.floor(z.atr.values + 0.5).clip(1)
    n = len(z)
    fee = c["fee_ticks"] * (1.5 if mode == "charges" else 1)
    v = np.zeros((n, 15))
    v[:, 0] = dec
    v[:, 1] = side
    v[:, 4] = dec + 60 * M
    v[:, 5] = fee
    v[:, 6] = 3000 if mode == "latency" else 1000
    v[:, 7] = mode == "spread"
    v[:, 8] = mode == "slip"
    v[:, 9] = mode == "missing"
    v[:, 10] = w
    v[:, 11] = c["level"]
    if fixed:
        v[:, 2] = z.sl
        v[:, 3] = z.tp
        v[:, 10] = 0
        v[:, 12] = z.distance
        v[:, 13] = z.entry_ms
    func = core.generate_experiences if mode == "base" else core.resolve_barriers
    u = pd.DataFrame(func(*q, v), columns=COL)
    u["fee"] = fee
    u["gross_r"] = u.gross_ticks / u.distance
    u["execution_cost"] = u.gross_r - u.net_r
    u["data_quality"] = u.why.map(
        {
            -3: "prior_touch",
            -2: "gap",
            -1: "contract",
            0: "quote",
            1: "SL",
            2: "TP",
            3: "TIME",
        }
    )
    u["expiry"] = dec + 60 * M
    return pd.concat(
        [
            z[["observation_id", "symbol", "request", "side", "atr"]].reset_index(
                drop=True
            ),
            u,
        ],
        axis=1,
    )


def labels(z):
    import pyarrow as pa, pyarrow.parquet as pq

    writer = None
    for day, x in z.groupby("day_i", sort=True):
        d.room()
        quotes = {s: d.ticks(s, int(day)) for s in d.SY}
        batch = []
        for s, g in x.groupby("symbol"):
            v = g.loc[g.index.repeat(2)].reset_index(drop=True)
            v["side"] = np.tile([1, -1], len(g))
            y = one(quotes[s], v, s)
            batch.append(y)
        y = pd.concat(batch, ignore_index=True)
        y[MARKS] = np.hstack(
            [mark(quotes[s], y.entry_ms.fillna(0).values) for s in d.SY]
        )
        y["action"] = np.where(y.side == 1, 1, 2)
        a = y[y.side == 1].copy()
        a[COL + MARKS] = np.nan
        a[["fee", "side", "action", "gross_r", "net_r", "execution_cost"]] = 0.0
        a["data_quality"] = "abstain"
        y = pd.concat([y, a], ignore_index=True)
        y["action"] = y.action.astype("int8")
        y["side"] = y.side.astype("int8")
        tbl = pa.Table.from_pandas(y, preserve_index=False)
        if writer is None:
            writer = pq.ParquetWriter(
                d.R / "economic_experiences.parquet", tbl.schema, compression="zstd"
            )
        writer.write_table(tbl)
        if day % 14 == 0:
            print("labels", int(day), len(y), flush=True)
    writer.close()


def run():
    assert (
        len(pd.read_csv(d.R / "parity_results.csv")) >= 50
        and pd.read_csv(d.R / "parity_results.csv").passed.all()
    )
    assert (d.R / "bench_summary.csv").exists()
    z = features()
    labels(z)
