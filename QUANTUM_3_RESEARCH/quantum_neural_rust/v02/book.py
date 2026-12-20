import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *
from research.competition import apply, make
from research.frequency_analysis import metrics, day_series, ci, holm
from nanojev.decision_engine import decide
from research.parity import simulate, priced


def requests(z, k, y, threshold=0.1):
    u = z[[oid]].copy()
    if k == "ShortMomentum":
        side = np.where(z.ctx_momentum < 0, -1, 0)
    elif k == "FixedSell":
        side = -1
    else:
        side = decide(z[[k + "_buy", k + "_sell"]].values, threshold=threshold)
    u["side"] = side
    return make(u, y)


def closed(b):
    return b[(b.code == 1) & (b.why > 0)].copy()


def evaluate(k, b, days):
    a = b[b.code == 1]
    t = closed(a)
    s = metrics(k, t, days)
    cost = lambda col: (
        (t[col] * t.contract.astype(float) * t.lots * 0.01).sum() if len(t) else 0.0
    )
    s.update(
        proposed=len(b),
        admitted=len(a),
        unresolved=len(a) - len(t),
        fees=cost("fee"),
        spread=cost("spread_ticks"),
        cap=cost("cap_ticks"),
        gross=cost("gross_ticks"),
        buys=sum(t.side == 1),
        sells=sum(t.side == -1),
        opportunity_daily=s["net"] / len(days),
    )
    if len(a):
        assert (
            max(a.risk / a.base) <= 0.002500001
            and max(a.total_risk / a.base) <= 0.005000001
            and max(a.us_risk / a.base) <= 0.002500001
        )
        assert abs(s["net"] - s["gross"] + s["spread"] + s["fees"] + s["cap"]) < 0.001
    else:
        s.update(peak_us=0, peak_risk=0)
    return s


def budget(f, z, k, y):
    # Only the calibration session set reaches this function.
    assert z.part.eq("cal").all()
    n = len(set(z.day_i))
    u = requests(z, k, y, np.nextafter(0.0, 1.0))
    scores = z.set_index(oid)[[k + "_buy", k + "_sell"]].max(axis=1)
    u["score"] = u[oid].map(scores)
    grid = np.array(sorted(set(u.score), reverse=True))
    cache = {}

    def one(t):
        if t not in cache:
            b = apply(u.loc[u.score >= t])
            cache[t] = (
                sum(b.code == 1) / n,
                closed(b).net.sum(),
                sum((b.code == 1) & (b.why < 0)),
            )
        return cache[t]

    rows = []
    for goal in (2, 3, 5):
        lo = 0
        hi = len(grid) - 1
        trials = [float(np.nextafter(0.0, 1.0)), 0.10]
        for j in range(32):
            if lo > hi:
                break
            mid = (lo + hi) // 2
            th = float(grid[mid])
            trials.append(th)
            if one(th)[0] < goal:
                lo = mid + 1
            else:
                hi = mid - 1
        t = min(trials, key=lambda t: (abs(one(t)[0] - goal), -t))
        rows.append(
            dict(
                fold=f,
                system=k,
                target=goal,
                threshold=t,
                cal_frequency=one(t)[0],
                cal_net=one(t)[1],
                cal_censored=one(t)[2],
                cal_sessions=n,
            )
        )
    return rows


def main():
    scores = pd.read_parquet(R / "scores.parquet")
    y = pd.read_parquet(
        A / "economic_experiences.parquet",
        filters=[("action", ">", 0), ("request", ">=", int(scores.request.min()))],
    )
    core = read("core_requests")
    c0 = core[core.request >= pd.Timestamp("2026-05-01", tz="UTC").value // 1000000]

    def concat(*t):
        return pd.concat(t, ignore_index=True)

    budgets = []
    pick = []
    cs = {}
    for f, z in scores[scores.part == "cal"].groupby("fold"):
        yc = y[y[oid].isin(z[oid])]
        cc = core[(core.request // DAY).isin(z.day_i)]
        base = closed(apply(cc)).net.sum()
        for k in ["V1", "Logit"]:
            budgets += budget(f, z, k, yc)
        benefits = {}
        for k in ["N1", "N2"]:
            b = apply(concat(cc, requests(z, k, yc)))
            benefits[k] = closed(b).net.sum() - base
            pick.append(
                dict(
                    fold=f,
                    model=k,
                    delta=benefits[k],
                    cal_core=base,
                    cal_unresolved=sum((b.code == 1) & (b.why < 0)),
                )
            )
        cs[int(f)] = max(benefits, key=lambda k: (benefits[k], k))
    csv(pd.DataFrame(budgets), "thresholds")
    csv(
        pd.DataFrame(pick).assign(selected=lambda z: z.model == z.fold.map(cs)),
        "selection",
    )
    print("selected by cal", cs, flush=True)
    z = scores[scores.part == "external"].copy()
    y = y[y[oid].isin(z[oid])]
    days = sorted(set(z.day_i))
    bad = set(y.loc[y.why == -2, "request"] // DAY)
    clean = [i for i in days if i not in bad]
    assert len(z) == 76483 and len(days) == 84 and len(clean) == 75
    inp = {"Core": c0, "Rust": c0}
    for k in ["V1", "Logit", "N1", "N2", "Raw", "Intercept", "Constant", "Swap"]:
        inp[k] = requests(z, k, y)
    inp["Hybrid"] = concat(c0, inp["V1"])
    inp["Hybrid-Cal"] = concat(
        c0, *[requests(g, cs[f], y) for f, g in z.groupby("fold")]
    )
    for goal in [2, 3, 5]:
        for k in ("V1", "Logit"):
            inp[k + "@" + str(goal)] = concat(
                *[
                    requests(z[z.fold == r["fold"]], k, y, r["threshold"])
                    for r in budgets
                    if r["target"] == goal and r["system"] == k
                ]
            )
    tech = z[z.sym == 1]
    for k in ["V1", "Logit", "ShortMomentum", "FixedSell"]:
        inp["Nasdaq_" + k] = requests(tech, k, y)
    logs = []
    books = []
    activity = []
    cal = []
    sens = []
    compar = []
    wk = week(days)
    weeks = sorted(set(wk))
    periods = {
        "all": days,
        "complete": clean,
        "May-Jun": days[
            : sum(
                np.array(days)
                < int(pd.Timestamp("2026-07-01").value // (1000000 * DAY))
            )
        ],
        "Jul-Aug": sorted(set(z.loc[z.fold == 1, "day_i"])),
    }
    assert len(periods["May-Jun"]) + len(periods["Jul-Aug"]) == 84
    paths = {}
    for k, u in inp.items():
        d.room()
        b = apply(u)
        if k == "Core":
            orig = pd.read_csv(A / "original_common.csv")
            q = closed(b)
            assert list(q.id) == list(orig.id)
            np.testing.assert_allclose(orig.net, q.net, atol=1e-7)
        r = evaluate(k, b, days)
        r["proposed"] = len(u)
        r["net_known"] = not r["unresolved"]
        logs.append(r)
        print(k, len(u), r["n"], round(r["net"], 3), r["unresolved"], flush=True)
        if k in ["Raw", "V1", "Intercept", "N2", "Constant", "Swap"]:
            for f, g in z.groupby("fold"):
                subset = u[u[oid].isin(g[oid])]
                bk = b[b[oid].isin(g[oid])]
                cal.append(
                    dict(
                        fold=f,
                        policy=k,
                        sell_signals=int(sum(subset.side == -1)),
                        buy_signals=int(sum(subset.side == 1)),
                        admitted=int(sum(bk.code == 1)),
                        censored=int(sum((bk.code == 1) & (bk.why < 0))),
                        net=closed(bk).net.sum(),
                        mean_buy=g[k + "_buy"].mean(),
                        mean_sell=g[k + "_sell"].mean(),
                        retrospective_swap=k == "Swap",
                    )
                )
        if k not in ["FixedSell"]:
            books.append(b.assign(system=k))
        sub = {**periods}
        if (
            k in ["Core", "Rust", "Logit", "V1", "N1", "N2", "Hybrid", "Hybrid-Cal"]
            or "@" in k
        ):
            sub.update({f"omit_{i}": np.array(days)[wk != i].tolist() for i in weeks})
        dd = []
        for name, ds in sub.items():
            if name == "all":
                bb = b
            else:
                bb = apply(u[(u.request // DAY).isin(ds)])
            res = evaluate(k, bb, ds)
            if name in periods:
                paths[name, k] = day_series(closed(bb), ds)
            dd.append(dict(sample=name, **res))
        if len(sub) > 4:
            top = weeks[np.argmax([sum(paths["all", k][wk == i]) for i in weeks])]
            dd.append(
                dict(
                    next(o for o in dd if o["sample"] == "omit_" + str(top)),
                    sample="without_best_week",
                    best_week=int(top),
                )
            )
        sens += dd
    for name, ds in periods.items():
        for k, ref in (
            [
                ("Hybrid", "Core"),
                ("V1", "Logit"),
                ("V1", "Core"),
                ("N1", "V1"),
                ("N2", "V1"),
                ("Hybrid-Cal", "Hybrid"),
            ]
            + [("V1@" + str(g), "Logit@" + str(g)) for g in [2, 3, 5]]
            + [(k, None) for k in inp if not k.startswith("Nasdaq")]
        ):
            delta = paths[name, k] - (paths[name, ref] if ref else 0.0)
            row = ci(delta, ds)
            compar.append(
                dict(
                    system=k,
                    reference=ref or "Flat",
                    sample=name,
                    delta_net=delta.sum(),
                    **row,
                )
            )
    stat = pd.DataFrame(compar)
    stat["holm_all"] = holm(stat.p)
    csv(stat, "weekly_inference")
    csv(pd.DataFrame(cal), "calibration_attribution")
    csv(pd.DataFrame(sens), "coverage_sensitivity")
    allp = pd.DataFrame(logs)
    allp["vs_core_usd"] = allp.net - allp.net.iloc[0]
    allp["vs_core_freq"] = allp.freq - allp.freq.iloc[0]
    csv(allp, "portfolio_comparison")
    csv(allp[allp.system.str.contains("@")], "matched_frequency_comparison")
    csv(
        allp[allp.system.isin(["N1", "N2", "V1", "Hybrid", "Hybrid-Cal"])],
        "neural_ablation_results",
    )
    b = concat(*books)
    b.to_parquet(R / "ledger.parquet", index=False, compression="zstd")
    assert abs(allp.loc[allp.system == "V1", "net"].iloc[0] - 322.801) < 1e-5
    assert abs(allp.loc[allp.system == "Hybrid", "net"].iloc[0] - 951.53) < 1e-5


if __name__ == "__main__":
    main()
