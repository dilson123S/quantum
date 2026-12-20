from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *
from analysis02 import sample
from book import closed, apply, evaluate, ci, day_series


def run():
    q = pd.read_parquet(R / "ledger.parquet", filters=[("code", "==", 1)])
    b = q[(q.system == "Core")].set_index("id")
    v = q[q.system == "V1"].set_index("id")
    h = q[q.system == "Hybrid"].set_index("id")
    parts = []
    for typ, a in [("core", b), ("neural", v)]:
        hh = h[(h.strategy == "Z_NEURAL") == (typ == "neural")]
        common = hh.index.intersection(a.index)
        old = a.index.difference(common)
        new = hh.index.difference(common)
        for action, idx in [("same", common), ("removed", old), ("added", new)]:
            baseline = a.loc[a.index.intersection(idx), "net"].sum()
            hybrid = hh.loc[hh.index.intersection(idx), "net"].sum()
            parts.append(
                dict(
                    branch=typ,
                    group=action,
                    n=len(idx),
                    standalone=baseline,
                    hybrid=hybrid,
                    change=hybrid - baseline,
                )
            )
    csv(pd.DataFrame(parts), "hybrid_bridge")
    t = pd.read_parquet(
        R / "transport_ledger.parquet", filters=[("multiplier", "==", 1.0)]
    )
    summaries = []
    for label, z in [
        ("V1-Q5", v),
        ("V1-other", t[(t.model == "v1") & (t.code == 1)]),
        ("Logit-other", t[(t.model == "logit") & (t.code == 1)]),
    ]:
        for k, g in list(z.groupby("symbol")) + [("All", z)]:
            u = g[g.why > 0]
            w = u.lots * 0.01 * u.contract.astype(float)
            row = dict(
                arm=label,
                symbol=k,
                observed=len(u),
                censored=len(g) - len(u),
                net=u.net.sum(),
                mean_r=u.net_r.mean(),
                gross_r=u.gross_r.mean(),
                cost_r=(u.gross_r - u.net_r).mean(),
                avg_spread_R=(u.spread_ticks / u.distance).mean(),
                gross_usd=(u.gross_ticks * w).sum(),
                fees=(u.fee * w).sum(),
                spread=(u.spread_ticks * w).sum(),
                cap=(u.cap_ticks * w).sum(),
                wins=(u.net > 0).sum(),
                losers=(u.net < 0).sum(),
            )
            if len(u):
                row["weeks"], row["lo_mean_r"], row["hi_mean_r"], row["p"] = sample(
                    u.request, u.net_r.to_numpy()
                )
            summaries.append(row)
    csv(pd.DataFrame(summaries), "sources")
    z = load = pd.read_csv(R / "entered.csv")
    r = []
    for n, a in [("All", z)] + list(z.groupby("symbol")):
        for subset, g in [
            ("all", a),
            ("exclusive", a[a.sell_raw < a.buy_raw]),
            ("raw_sell_best", a[a.sell_raw >= a.buy_raw]),
        ]:
            if not len(g):
                continue
            err = g.sell - g.net_r
            w, l, u, _ = sample(g.request, err.values)
            r.append(
                dict(
                    symbol=n,
                    subset=subset,
                    n=len(g),
                    weeks=w,
                    ev=g.sell.mean(),
                    real=g.net_r.mean(),
                    bias=err.mean(),
                    lo=l,
                    hi=u,
                    net=g.net.sum(),
                    mae=err.abs().mean(),
                    days=g.date.nunique(),
                )
            )
    csv(pd.DataFrame(r), "admitted_bias")
    scores = pd.read_parquet(R / "scores.parquet", filters=[("part", "==", "external")])
    old = pd.read_parquet(
        A / "economic_experiences.parquet",
        filters=[("request", ">=", int(scores.request.min())), ("action", ">", 0)],
    )
    detail = []
    for k in ("V1", "Raw", "Logit", "N1", "N2"):
        for f, g in scores.groupby("fold"):
            ev = g[[k + "_buy", k + "_sell"]].values
            direction = 1 - 2 * ev.argmax(1)
            pp = (
                g[[oid]]
                .assign(side=direction, score=ev.max(1))
                .merge(old, on=[oid, "side"], validate="1:1")
            )
            for mask, tag in [(pp.score >= 0.1, "positive"), (pp.score < 0.1, "below")]:
                a = pp[mask & (pp.why > 0)]
                detail.append(
                    dict(
                        model=k,
                        fold=f,
                        group=tag,
                        opportunities=int(mask.sum()),
                        known=len(a),
                        pred=a.score.mean(),
                        gross_r=a.gross_r.mean(),
                        spread_r=(a.spread_ticks / a.distance).mean(),
                        fee_r=(a.fee / a.distance).mean(),
                        tp_limit_r=(a.cap_ticks / a.distance).mean(),
                        net_r=a.net_r.mean(),
                    )
                )
    csv(pd.DataFrame(detail), "cost_funnel")
    # Additional coverage check on the alternate provider, session deletion never used for selection.
    extra = []
    days = sorted(
        (
            pd.to_datetime(pd.read_csv(R / "transport_coverage.csv").date)
            .astype("datetime64[ms]")
            .astype("i8")
            // DAY
        ).unique()
    )
    ex = set((t.loc[t.why == -2, "request"] // DAY).values)
    for k, u in t.groupby("model"):
        ds = [i for i in days if i not in ex]
        bk = apply(u[(u.request // DAY).isin(ds)])
        r = evaluate(k, bk, ds)
        assert not r["unresolved"]
        extra.append(dict(**r, **ci(day_series(closed(bk), ds), ds)))
    csv(pd.DataFrame(extra), "transport_common")
    print("bridges and coverage complete")


if __name__ == "__main__":
    run()
