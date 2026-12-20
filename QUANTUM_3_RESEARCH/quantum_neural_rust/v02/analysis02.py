import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *
from nanojev.decision_engine import decide
from research.frequency_analysis import holm


def sample(t, values):
    # Cluster ratios, preserving all rows of each represented week.
    vals = np.atleast_2d(values)
    w = week(np.asarray(t, dtype="int64") // DAY)
    ix = np.unique(w, return_inverse=True)[1]
    n = ix.max() + 1
    if n < 2:
        return [n] + [np.nan] * 3 * len(vals)
    rng = np.random.default_rng(4711)
    idx = rng.integers(n, size=(10000, n))
    den = np.bincount(ix)[idx].sum(1)
    a = [n]
    for v in vals:
        z = np.bincount(ix, weights=v)[idx].sum(1) / den
        a += list(np.quantile(z, [0.025, 0.975])) + [
            (1 + sum(z - z.mean() >= v.mean())) / 10001
        ]
    return a


def epi(t):
    count = 0
    end = -1
    for u in np.sort(t):
        if u >= end:
            end = u + H
            count += 1
    return count


def bins(a):
    return np.searchsorted(
        [-0.1, 0, 0.05, 0.1, 0.15, 0.25],
        np.where(a == 0.25, 0.249999999999, a),
        side="right",
    )


def calibration(z):
    labels = [
        "< -0.10",
        "[-0.10,0)",
        "[0,0.05)",
        "[0.05,0.10)",
        "[0.10,0.15)",
        "[0.15,0.25]",
        "> 0.25",
    ]
    rows = []
    for k in ["V1", "N2"]:
        for sd in ("buy", "sell"):
            f = z[["request", "symbol", "fold", "admitted"]].copy()
            f["p"] = z[k + "_" + sd]
            f["y"] = z[sd + "_net_r"]
            f["bin"] = bins(f.p)
            for group, cols in [
                ("all", []),
                ("fold", ["fold"]),
                ("symbol", ["symbol"]),
                ("joint", ["symbol", "fold"]),
            ]:
                for tup, part in f.groupby(cols) if cols else [((), f)]:
                    sc = dict(zip(cols, tup))
                    for i in range(7):
                        q = part[part.bin == i]
                        m = q.dropna(subset=["y"])
                        row = dict(
                            model=k,
                            scope=group,
                            side=sd,
                            fold=sc.get("fold", "all"),
                            symbol=sc.get("symbol", "all"),
                            bin=i,
                            interval=labels[i],
                            observations=len(q),
                            observed=len(m),
                            nonoverlap=epi(m.request),
                        )
                        if len(m):
                            p = m.p.values
                            y = m.y.values
                            n, l, h, _, a, b, _ = sample(m.request, [y, p - y])
                            row.update(
                                weeks=n,
                                predicted=p.mean(),
                                realized=y.mean(),
                                bias=(p - y).mean(),
                                mae=abs(p - y).mean(),
                                lo_r=l,
                                hi_r=h,
                                lo_bias=a,
                                hi_bias=b,
                            )
                        rows.append(row)
    csv(pd.DataFrame(rows), "economic_calibration")


def comparison(z, book):
    ent = z[z.admitted].copy()
    ent = ent.merge(
        book[book.code == 1][
            [
                oid,
                "entry_ms",
                "exit_ms",
                "sl",
                "tp",
                "spread_ticks",
                "fee",
                "risk",
                "net",
                "lots",
                "entry",
                "exit",
                "mfe",
                "mae",
                "distance",
                "why",
                "gross_r",
                "net_r",
                "execution_cost",
                "cap_ticks",
            ]
        ],
        on=oid,
        validate="1:1",
    )
    ent["minutes"] = (ent.exit_ms - ent.entry_ms) / 60000
    assert len(ent) == 359 and sum(ent.sym == 1) == 155
    ent["r_book"] = ent.net / ent.risk
    csv(ent[ent.sym == 1], "nasdaq_diagnostic")
    csv(ent, "entered")
    keys = ["day_i", "session", "sym", "ctx_vol5_bin", "ctx_cost_bin"]
    groups = {
        h: (
            u.request.values,
            u[oid].values,
            u.sell_net_r.values,
            u.ctx_cost.values,
            u.ctx_vol5.values,
        )
        for h, u in z[z.side == 0].groupby(keys)
    }
    used = set()
    rows = []
    for r in ent.sort_values("request").itertuples():
        h = tuple(getattr(r, k) for k in keys)
        row = dict(
            observation_id=r.observation_id,
            request=r.request,
            symbol=r.symbol,
            session=r.session,
            cost=r.ctx_cost,
            vol=r.ctx_vol5,
            model_r=r.net_r,
        )
        if h in groups:
            ts, ids, ys, co, vo = groups[h]
            for j in np.argsort(abs(ts - r.request), kind="stable"):
                if abs(ts[j] - r.request) >= H and ids[j] not in used:
                    used.add(ids[j])
                    row.update(
                        control_id=str(ids[j]),
                        control_request=ts[j],
                        control_cost=co[j],
                        control_vol=vo[j],
                        control_r=ys[j],
                    )
                    break
        rows.append(row)
    timing = pd.DataFrame(rows)
    direct = ent[
        [
            oid,
            "request",
            "symbol",
            "session",
            "buy_net_r",
            "sell_net_r",
            "ctx_trend5",
            "ctx_momentum",
            "net",
            "sell",
            "buy",
            "sell_raw",
            "buy_raw",
            "net_r",
        ]
    ].rename(columns={"buy_net_r": "control_r", "net_r": "model_r"})
    assets = []
    for sym, g in z.groupby("symbol"):
        if sym == d.SY[1]:
            continue
        h = ent[ent.sym == 1][[oid, "request", "net_r", "sell", "session"]].rename(
            columns={"net_r": "model_r", "sell": "nasdaq_ev"}
        )
        p = g[["request", "symbol", "sell_net_r", "sell", "ctx_cost", oid]].rename(
            columns={"sell_net_r": "control_r", oid: "control_id"}
        )
        h = h.merge(p, on="request", how="left", validate="1:1")
        h["symbol"] = sym
        assets.append(h)
    summary = []
    for k, x in [
        ("timing", timing),
        ("direction", direct),
        ("instrument", pd.concat(assets)),
    ]:
        x["diff_r"] = x.model_r - x.control_r
        csv(x, k + "_controls")
        for asset, g in ([("all", x)] if k != "instrument" else []) + list(
            x.groupby("symbol")
        ):
            m = g.dropna(subset=["diff_r"])
            if not len(m):
                continue
            n, lo, hi, p = sample(m.request, m.diff_r.values)
            summary.append(
                dict(
                    control=k,
                    asset=asset,
                    population=len(g),
                    pairs=len(m),
                    weeks=n,
                    neural=m.model_r.mean(),
                    control_r=m.control_r.mean(),
                    delta=m.diff_r.mean(),
                    lo=lo,
                    hi=hi,
                    p=p,
                    primary=(k == "instrument" or asset == "all"),
                )
            )
    s = pd.DataFrame(summary)
    i = s.primary
    s.loc[i, "holm"] = holm(s.loc[i, "p"])
    csv(s, "paired_summary")
    q = ent[ent.sym == 1].copy()
    q["prev_momentum"] = np.where(q.ctx_momentum < 0, "down", "up_or_flat")
    q["prev_h1"] = np.where(q.ctx_trend60 < 0, "down", "up_or_flat")
    q["month"] = q.date.str[:7]
    # Ex post underlying diagnostic, only complete observable M5 return segments.
    tech = z[z.sym == 1].copy()
    tech.loc[tech.ctx_missing1 == 1, "ctx_ret1"] = np.nan
    drift = tech.groupby("date").ctx_ret1.sum(min_count=1)
    q["realized_day"] = np.where(q.date.map(drift) < 0, "down", "up_or_flat")
    q["short_outcome"] = q.net_r
    q["reverse"] = q.buy_net_r
    rows = []
    for k in [
        "prev_momentum",
        "prev_h1",
        "session",
        "month",
        "ctx_vol5_bin",
        "realized_day",
    ]:
        for a, b in q.groupby(k):
            rows.append(
                dict(
                    attribute=k,
                    group=a,
                    n=len(b),
                    net=b.net.sum(),
                    short_r=b.net_r.mean(),
                    buy_r=b.reverse.mean(),
                    forecast_r=b.sell.mean(),
                    wins=sum(b.net > 0),
                    days=b.date.nunique(),
                    information="ex_post" if k == "realized_day" else "available",
                )
            )
    csv(pd.DataFrame(rows), "nasdaq_context")


def run():
    z = (
        pd.read_parquet(R / "scores.parquet", filters=[("part", "==", "external")])
        .sort_values(["request", "sym"])
        .reset_index(drop=True)
    )
    p = read("neural").query('model=="Neural"').set_index(oid).loc[z[oid]].reset_index()
    assert np.array_equal(z[oid], p[oid])
    z[p.columns] = p
    z["date"] = dates(z.request)
    z["session"] = np.select(
        [z.ctx_usa == 1, z.ctx_asia == 1], ["US", "Asia"], default="Europe"
    )
    z["iso_week"] = week(z.day_i)
    b = pd.read_parquet(R / "ledger.parquet", filters=[("system", "==", "V1")])
    z["code"] = z[oid].map(b.set_index(oid).code)
    z["admitted"] = z.code.eq(1)
    assert z.side.ne(0).sum() == 1407 and z.admitted.sum() == 359
    z["reason"] = z.code.map(
        {
            1: "admitted",
            -1: "pending",
            -2: "occupied",
            -3: "slots",
            -4: "risk_or_min",
            -5: "margin",
        }
    ).fillna("no_quote")
    z.loc[z.side == 0, "reason"] = "below_0.10"
    z["est_fee_ticks"] = z.symbol.map(
        {k: v["fee_ticks"] for k, v in d.contracts.items()}
    )
    z["est_cost_R"] = z.ctx_cost
    for s in ["buy", "sell"]:
        z[s + "_raw_sd"] = z[[s + "_seed" + str(h) for h in d.CFG["seeds"]]].std(
            axis=1, ddof=0
        )
        z[s + "_mean_train_cost"] = z.fold.map(
            {
                f: json.loads((A / f"calibrator{f}.json").read_bytes())["cost"][
                    int(s == "sell")
                ]
                for f in range(2)
            }
        )
    cols = [
        oid,
        "symbol",
        "date",
        "request",
        "session",
        "fold",
        "side",
        "est_cost_R",
        "est_fee_ticks",
        "code",
        "admitted",
        "reason",
        "ctx_vol5",
        "ctx_momentum",
        "ctx_trend60",
        "ctx_missing1",
        "ctx_ret1",
    ]
    for s in ["buy", "sell"]:
        cols.extend(
            [
                s + w
                for w in (
                    "",
                    "_raw",
                    "_raw_sd",
                    "_disp",
                    "_tp",
                    "_sl",
                    "_time",
                    "_mean_train_cost",
                    "_seed4711",
                    "_seed4712",
                    "_seed4713",
                    "_net_r",
                )
            ]
        )
    rows = []
    for k in [
        "unscaled",
        "Raw",
        "V1",
        "Intercept",
        "N2",
        "Constant",
        "Swap",
        "N1",
        "Logit",
    ]:
        a = z[[k + "_buy", k + "_sell"]].values
        z[k + "_side"] = decide(a)
        cols.extend([k + "_buy", k + "_sell", k + "_side"])
        for f, g in z.groupby("fold"):
            u = g[k + "_side"]
            buy = g[k + "_buy"]
            sell = g[k + "_sell"]
            rows.append(
                dict(
                    fold=f,
                    model=k,
                    n=len(g),
                    sell_mean=sell.mean(),
                    buy_mean=buy.mean(),
                    sell_larger=(sell > buy).sum(),
                    buy_larger=(sell < buy).sum(),
                    sells=(u < 0).sum(),
                    buys=(u > 0).sum(),
                    buy_max=buy.max(),
                    sell_max=sell.max(),
                    sell_threshold_raw=(
                        0.10
                        - json.loads((A / f"calibrator{f}.json").read_bytes())["reg"][
                            1
                        ][1]
                    )
                    / json.loads((A / f"calibrator{f}.json").read_bytes())["reg"][1][0],
                )
            )
    assert (z.V1_side == z.side).all()
    csv(z[cols], "directional_bias")
    csv(pd.DataFrame(rows), "direction_funnel")
    fact = []
    for metric in ["mean_sell", "fraction_sell", "fraction_buy", "mean_buy", "net_usd"]:
        scores = {}
        for f, g in z.groupby("fold"):
            for k in ("V1", "Swap"):
                j = f if k == "V1" else 1 - f
                if metric == "net_usd":
                    a = pd.read_csv(R / "calibration_attribution.csv")
                    value = a.loc[(a.fold == f) & (a.policy == k), "net"].iloc[0]
                else:
                    value = {
                        "mean_sell": g[k + "_sell"].mean(),
                        "mean_buy": g[k + "_buy"].mean(),
                        "fraction_sell": (g[k + "_side"] < 0).mean(),
                        "fraction_buy": (g[k + "_side"] > 0).mean(),
                    }[metric]
                scores[f, j] = value
        a, b0, c, e = [scores[key] for key in [(0, 0), (0, 1), (1, 0), (1, 1)]]
        fact.append(
            dict(
                metric=metric,
                F0C0=a,
                F0C1_lookahead=b0,
                F1C0=c,
                F1C1=e,
                score_period_mix=0.5 * (c - a + e - b0),
                calibrator=0.5 * (b0 - a + e - c),
                change=e - a,
                diagnostic_only=True,
            )
        )
    csv(pd.DataFrame(fact), "factorial")
    comparison(z, b)
    calibration(z)
    print("audit complete")


if __name__ == "__main__":
    run()
