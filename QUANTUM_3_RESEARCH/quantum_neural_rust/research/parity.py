import numpy as np, pandas as pd, time, math
from research import data_inventory as d
from reference import original
import quantum_rust_core as core

COL = "why entry_ms entry sl tp bid ask exit_ms exit exit_bid exit_ask gross_ticks spread_ticks cap_ticks net_r mfe mae time_to_exit distance ret15 ret30 ret60 ret90".split()
BARS = "open_time close_time open high low close tick_count median_spread maximum_spread complete".split()
M = 60000
DAY = M * 1440


def matrix(z):
    return np.ascontiguousarray(z, dtype="f8")


def qbar(q, tf, s):
    f = pd.DataFrame(core.build_bars(*q, tf * M), columns=BARS)
    for k in ("open_time", "close_time", "tick_count", "maximum_spread"):
        f[k] = f[k].astype("i8")
    f["complete"] = f.complete.astype(bool)
    f["timeframe"] = tf
    f["instrument"] = s
    return f


def frozen(rows):
    return matrix(
        [
            [
                x.request,
                x.side,
                x.sl,
                x.tp,
                x.expiry,
                x.fee,
                1000,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
            ]
            for x in rows.itertuples()
        ]
    )


def priced(x):
    y = x.copy()
    y["net_ticks"] = y.side * (y.exit - y.entry) - y.fee
    for i, key in enumerate(("contract", "min", "step", "max", "leverage")):
        y[key] = y.symbol.map({s: h[key] for s, h in d.contracts.items()})
    y["sym"] = y.symbol.map(d.SY.index)
    return y


def mark(q, t):
    i = np.searchsorted(q[0], t, side="right") - 1
    return np.stack([np.where(i >= 0, v[i], np.nan) for v in q[1:]], axis=1)


MARKS = ["p" + str(i) for i in range(8)]


def add_marks(x):
    x = x.copy()
    for day, idx in x.groupby(x.entry_ms // DAY).groups.items():
        t = x.loc[idx, "entry_ms"].values
        x.loc[idx, MARKS] = np.hstack([mark(d.ticks(s, int(day)), t) for s in d.SY])
    return x


def simulate(x):
    x = (
        x.sort_values(["request", "strategy", "id"], kind="stable")
        .copy()
        .reset_index(drop=True)
    )
    if not len(x):
        return x.assign(
            net=0.0, risk=0.0, lots=0.0, code=0.0, base=0.0, total_risk=0.0, us_risk=0.0
        )
    if "sym" not in x:
        x = priced(x)
    if "p0" not in x:
        x = add_marks(x)
    jobs = matrix(
        x[
            "request entry_ms exit_ms sym entry sl fee net_ticks contract min step max leverage".split()
        ]
    )
    res = core.simulate_portfolio(jobs, matrix(x[MARKS]))
    x[
        "code cash_before equity_before lots risk margin net total_risk us_risk base".split()
    ] = np.array(res)
    return x


def run():
    from data.bar_builder import bars
    from features.regime import panel
    from strategies.base_strategy import stream
    from simulation.execution_engine import admit
    from simulation.position_engine import run_rows
    from data.tick_reader import tape
    from features.volatility import tr, wilder
    from common import date

    stats = []

    def match(k, n, err, tol=1e-8):
        stats.append([k, n, err, tol, bool(err <= tol)])
        pd.DataFrame(
            stats, columns=["test", "n", "max_error", "tolerance", "passed"]
        ).to_csv(d.R / "parity_results.csv", index=False)
        if not err <= tol:
            raise ValueError((k, n, err))

    rows, paths, simulate_py = original()
    tx0, rej = simulate_py(rows, paths)
    f = pd.DataFrame(rows)
    cache = pd.read_csv(
        d.C / "cache/trades.csv", float_precision="round_trip"
    ).set_index("opportunity_id")
    for s in d.SY:
        d.room()
        b0 = {tf: [] for tf in (5, 15, 60)}
        b1 = {tf: [] for tf in b0}
        for day in d.days[:12]:
            q = d.ticks(s, day)
            for tf in b0:
                b0[tf].append(bars(s, q, tf))
                b1[tf].append(qbar(q, tf, s))
        for tf in b0:
            l = pd.concat(b0[tf])
            r = pd.concat(b1[tf])
            match(
                s + " bars " + str(tf),
                len(l),
                np.abs(matrix(l[BARS]) - matrix(r[BARS])).max(),
            )
        u, v = [panel({tf: pd.concat(z) for tf, z in b.items()}) for b in (b0, b1)]
        match(
            s + " Wilder",
            len(u),
            np.nanmax(
                np.abs(
                    np.array(core.atr(matrix(v[["open", "high", "low", "close"]])))
                    - u.atr.to_numpy()
                )
            ),
        )
        a, b = [
            [
                str((y["opportunity_id"], y["state"], y.get("side"), y.get("stop_ref")))
                for y in stream(z.itertuples(index=False), "IMPULSE", "base")
            ]
            for z in (u, v)
        ]
        match(s + " signal replay", len(a), int(a != b))
    print("bars ok", flush=True)
    req = pd.read_csv(d.C / "cache/signals.csv", float_precision="round_trip").to_dict(
        "records"
    )
    tx, _, _, _ = run_rows(req, d.ticks)
    base = [u for u in tx if u["scenario"] == "base"]
    match(
        "QI tickets original requests",
        len(req),
        len(set(v["opportunity_id"] for v in base) ^ set(cache.index)),
    )
    rebuilt = []
    for (s, day), g in f.groupby(["symbol", f.entry_ms // DAY]):
        q = d.ticks(s, int(day))
        z = pd.DataFrame(
            core.resolve_barriers(*q, frozen(g)), columns=COL, index=g.index
        )
        rebuilt.append(z)
    z = pd.concat(rebuilt).sort_index()
    for k in COL[1:15]:
        match("all " + k, len(z), abs(z[k] - f[k]).max())
    match(
        "exit type",
        len(z),
        (z.why.map({1: "SL", 2: "TP", 3: "TIME"}) != f.reason).sum(),
    )
    for name in ["mfe", "mae"]:
        o = []
        for i, x in f.iterrows():
            if x.id in cache.index:
                ref = cache.loc[x.id, name + "_r"]
            else:
                y = paths[x.id][1] + x.fee
                y[-1] += x.cap_ticks
                ref = max(0, y.max() if name == "mfe" else -y.min()) / abs(
                    x.entry - x.sl
                )
            o.append(ref)
        match(name, len(z), abs(z[name] - o).max())
    f[z.columns] = z
    x = simulate(add_marks(priced(f)))
    x.to_parquet(d.R / "core_requests.parquet", index=False)
    p = x[x.code == 1].reset_index(drop=True)
    book = pd.read_csv(
        d.C / "results/portfolio_trades.csv", float_precision="round_trip"
    )
    match(
        "admissions",
        len(x),
        int(list(p.id) != list(book.id)) + len(set(rej.id) ^ set(x[x.code != 1].id)),
    )
    for k in [
        "cash_before",
        "equity_before",
        "lots",
        "margin",
        "risk",
        "net",
        "total_risk",
        "us_risk",
    ]:
        match(k, len(p), max(abs(p[k] - book[k]).max(), abs(p[k] - tx0[k]).max()))
    ref = pd.read_csv(
        d.C / "results/portfolio_comparison.csv", float_precision="round_trip"
    ).iloc[-1]
    for k, v in dict(
        net=p.net.sum(),
        pf=p[p.net > 0].net.sum() / -p[p.net < 0].net.sum(),
        freq=len(p) / len(d.days),
    ).items():
        match("Core " + k, len(p), abs(v - ref[k]))
    print("PASS", len(p), p.net.sum(), len(stats), flush=True)
