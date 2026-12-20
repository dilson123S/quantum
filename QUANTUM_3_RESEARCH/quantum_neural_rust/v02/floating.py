import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *


def path(z, quotes):
    times = []
    events = []
    states = []
    risk = []
    indices = []
    margin = []
    for a in z.sort_values(["sym", "entry_ms"]).itertuples():
        t, b, h = quotes[a.symbol]
        j = t.searchsorted(int(a.entry_ms))
        k = t.searchsorted(int(a.exit_ms), side="right")
        assert j < k and t[j] == a.entry_ms and t[k - 1] == a.exit_ms
        # Resolve the exact quote within duplicate milliseconds, using both bid and ask.
        entry = np.where(
            (b[j:k] == a.bid) & (h[j:k] == a.ask) & (t[j:k] == a.entry_ms)
        )[0]
        assert len(entry)
        j += entry[0]
        ix = np.where(
            (b[j:k] == a.exit_bid) & (h[j:k] == a.exit_ask) & (t[j:k] == a.exit_ms)
        )[0]
        assert len(ix)
        k = j + ix[0] + 1
        px = (b if a.side == 1 else h)[j:k]
        pnl = ((px - a.entry) * a.side - a.fee) * 0.01 * float(a.contract) * a.lots
        pnl[-1] = a.net
        times.append(t[j:k])
        events.append(np.diff(pnl, prepend=0.0))
        states.extend([a.entry_ms, a.exit_ms])
        risk.extend([a.risk, -a.risk])
        indices.extend([a.sym != 0] * 2)
        margin.extend([a.margin, -a.margin])
    if not times:
        return np.array([0.0]), [0.0] * 7
    idx = np.argsort(np.concatenate(times), kind="stable")
    trace = np.r_[0.0, np.concatenate(events)[idx].cumsum()]
    assert abs(trace[-1] - z.net.sum()) < 1e-5
    tt, u = np.unique(states, return_inverse=True)

    def cum(a):
        return np.bincount(u, weights=a).cumsum()

    count = cum(np.tile([1, -1], len(z)))
    assert count.max() <= 2 and count.min() >= 0
    minutes = np.diff(tt) / 60000
    assert all(
        (p.entry_ms.values[1:] >= p.exit_ms.values[:-1]).all()
        for _, p in z.sort_values("entry_ms").groupby("symbol")
    )
    dayside = cum(np.array(indices) * np.array(risk))
    return trace, [
        int(count.max()),
        sum(minutes[count[:-1] > 0]),
        sum(minutes[count[:-1] > 1]),
        cum(risk).max(),
        dayside.max(),
        cum(margin).max(),
        float(np.max(z.risk / z.base)),
    ]


def calc(v):
    return float((np.maximum.accumulate(v) - v).max())


def run():
    ledger = pd.read_parquet(R / "ledger.parquet", filters=[("code", "==", 1)])
    sc = pd.read_parquet(
        R / "scores.parquet",
        filters=[("part", "==", "external")],
        columns=["day_i", "ctx_vol5", "ctx_vol5_bin", "symbol", "request"],
    )
    # Descriptive regime at first observation of session. No end-of-day data used.
    regimes = (
        sc[sc.symbol == "US Tech 100"]
        .sort_values("request")
        .groupby("day_i")
        .ctx_vol5_bin.first()
    )
    policies = pd.read_csv(R / "portfolio_comparison.csv").system.tolist()
    days = sorted(set(sc.day_i))
    by = {
        (int(q), k): x
        for (q, k), x in ledger.groupby([ledger.request // DAY, "system"])
    }
    empty = ledger.iloc[:0]
    daily = []
    carry = {k: [0.0, 0.0, 0.0] for k in policies}
    for day in days:
        d.room()
        quotes = {sym: d.ticks(sym, int(day)) for sym in d.SY}
        for k in policies:
            a = by.get((int(day), k), empty)
            z = a[a.why > 0]
            trace, ex = path(z, quotes)
            pnl = np.r_[0.0, z.groupby("exit_ms").net.sum().cumsum().to_numpy()]
            start, peak, high = carry[k]
            value = trace + start
            dd = np.maximum(np.maximum.accumulate(value), peak) - value
            close = pnl + start
            cldd = np.maximum(np.maximum.accumulate(close), high) - close
            carry[k] = [value[-1], max(peak, value.max()), max(high, close.max())]
            daily.append(
                dict(
                    system=k,
                    date=str(pd.Timestamp(day * DAY, unit="ms").date()),
                    day=int(day),
                    week=int(week(day)),
                    month=pd.Timestamp(day * DAY, unit="ms").month,
                    regime=regimes.get(day),
                    n=len(z),
                    admitted=len(a),
                    unresolved=len(a) - len(z),
                    wins=sum(z.net > 0),
                    net=z.net.sum(),
                    dd_local=calc(pnl),
                    floating_local=calc(trace),
                    realized_to_high=cldd.max(),
                    floating_to_high=dd.max(),
                    trough=value.min() + 10000,
                    intratick_marks=len(trace) - 1,
                    peak_open=ex[0],
                    minutes=ex[1],
                    overlap_minutes=ex[2],
                    simul_risk=ex[3],
                    indices=ex[4],
                    margin=ex[5],
                    max_risk_fraction=ex[6],
                    peak_reserved=a.total_risk.max() if len(a) else 0,
                )
            )
        if day % 10 == 0:
            print(day, flush=True)
    q = pd.DataFrame(daily)
    csv(q, "daily_frequency")
    csv(
        q[
            [
                "system",
                "date",
                "unresolved",
                "floating_local",
                "dd_local",
                "floating_to_high",
                "realized_to_high",
                "intratick_marks",
                "overlap_minutes",
                "simul_risk",
                "indices",
                "peak_reserved",
            ]
        ],
        "floating_drawdown",
    )
    summaries = []
    for col in [None, "month", "regime"]:
        for label, g in q.groupby(["system"] + ([col] if col else []), dropna=False):
            summaries.append(
                dict(
                    system=label[0],
                    by=col or "all",
                    level=label[-1],
                    days=len(g),
                    trades=g.n.sum(),
                    mean=g.n.mean(),
                    median=g.n.median(),
                    mean_admissions=g.admitted.mean(),
                    no_orders=sum(g.admitted == 0),
                    above5=sum(g.admitted > 5),
                    net=g.net.sum(),
                    unresolved=g.unresolved.sum(),
                )
            )
    csv(pd.DataFrame(summaries), "frequency_distribution")
    e = (
        q.groupby("system")
        .agg(
            floating_dd=("floating_to_high", "max"),
            realized_rebuilt=("realized_to_high", "max"),
            peak_open=("peak_open", "max"),
            maximum_margin=("margin", "max"),
            peak_us_usd=("indices", "max"),
            peak_simul_usd=("simul_risk", "max"),
            overlap_minutes=("overlap_minutes", "sum"),
            minutes=("minutes", "sum"),
        )
        .reset_index()
    )
    p = pd.read_csv(R / "portfolio_comparison.csv")
    p = p[[j for j in p if j == "system" or j not in e]].merge(e, on="system")
    np.testing.assert_allclose(p.dd, p.realized_rebuilt, atol=1e-6)
    assert (p.floating_dd + 1e-6 >= p.dd).all()
    csv(p, "portfolio_comparison")
    csv(p[p.system.str.contains("@")], "matched_frequency_comparison")
    csv(
        p[p.system.isin(["N1", "N2", "V1", "Hybrid", "Hybrid-Cal"])],
        "neural_ablation_results",
    )
    print("marks", q.intratick_marks.sum())


if __name__ == "__main__":
    run()
