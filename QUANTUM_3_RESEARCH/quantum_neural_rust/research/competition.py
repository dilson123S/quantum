"""Comparación común. Sólo el simulador conoce el resultado de las órdenes."""

import numpy as np, pandas as pd
from research import data_inventory as d
from research.parity import DAY, M, MARKS, priced, simulate
from nanojev.temporal_validation import stamp
from research.frequency_analysis import day_series, metrics, ci, holm
from reference import original

START = stamp("2026-05-01")
CUT = stamp("2026-07-01")


def pull():
    a = pd.read_parquet(d.R / "core_requests.parquet")
    c = a[a.request >= START].copy()
    y = pd.read_parquet(
        d.R / "economic_experiences.parquet",
        filters=[("action", ">", 0), ("request", ">=", START)],
    )
    pred = pd.read_parquet(
        d.R / "model_predictions.parquet",
        columns="model fold observation_id side".split(),
    )
    if (d.R / "memory_predictions.parquet").exists():
        pred = pd.concat(
            [
                pred,
                pd.read_parquet(
                    d.R / "memory_predictions.parquet", columns=list(pred.columns)
                ),
            ],
            ignore_index=True,
        )
    assert pred.groupby("model").size().eq(y.observation_id.nunique()).all()
    assert not pred.duplicated(["model", "observation_id"]).any()
    src = pred.loc[pred.model == "Neural"].copy()
    rng = np.random.default_rng(4711)
    src["side"] = np.where(src.side != 0, rng.choice([-1, 1], len(src)), 0)
    src["model"] = "Matched"
    return c, y, pd.concat([pred, src], ignore_index=True)


def make(g, y):
    u = g[g.side != 0].merge(
        y, on=["observation_id", "side"], validate="1:1", how="left"
    )
    assert u.why.notna().all()
    return u.assign(id="N|" + u.observation_id.astype(str), strategy="Z_NEURAL")


def apply(u):
    # El primer instante sin precio y la distancia contractual se resuelven al intentar abrir.
    # Ante un hueco posterior se reserva hasta el vencimiento. El resultado queda censurado.
    x = u[(u.why > 0) | (u.why == -2)].copy()
    missing = x.why == -2
    x.loc[missing, "exit_ms"] = x.loc[missing, "expiry"]
    x.loc[missing, "exit"] = (
        x.loc[missing, "entry"] + x.loc[missing, "side"] * x.loc[missing, "fee"]
    )
    v = simulate(priced(x))
    h = v.why == -2
    v.loc[h, ["exit", "exit_ms", "net", "net_ticks"]] = np.nan
    return v


def run():
    c, y, p = pull()
    days = [i for i in d.days if i * DAY >= START]
    bad = set(y.loc[y.why == -2, "request"] // DAY)
    clean = [i for i in days if i not in bad]
    rows, paths, py = original()
    reference, lost = py([r for r in rows if r["request"] >= START], paths)
    b = apply(c)
    bm = b[b.code == 1].reset_index(drop=True)
    assert list(bm.id) == list(reference.id) and set(lost.id) == set(b[b.code != 1].id)
    for k in ["net", "lots", "margin", "risk", "cash_before", "equity_before"]:
        np.testing.assert_allclose(bm[k], reference[k], rtol=0, atol=1e-8)
    reference.to_csv(d.R / "original_common.csv", index=False)
    reference["base"] = np.minimum(reference.equity_before, reference.cash_before)
    original_days = metrics("Core", reference, days)
    neural = make(p[p.model == "Neural"], y)
    pairs = set(zip(c.symbol, c.request // (5 * M)))
    dup = (
        neural.apply(lambda x: (x.symbol, x.request // (5 * M)) in pairs, axis=1).sum()
        if len(neural)
        else 0
    )
    tickets = []
    summ = []
    freq = []
    activity = []
    pnl = {}
    stats = []
    assets = []

    def evaluate(k, u):
        for sample, t in [("total", days), ("complete", clean)]:
            v = u if sample == "total" else u[(u.request // DAY).isin(t)]
            a = apply(v)
            ad = a[a.code == 1].copy()
            tx = ad[ad.why > 0].copy()
            n = len(ad) - len(tx)
            assert not n or sample == "total"
            if sample == "total":
                tickets.append(a.assign(system=k))
                freq.append(
                    dict(
                        system=k,
                        observations=len(y) // 2
                        if k not in ("Core", "Rust")
                        else np.nan,
                        proposed=len(u),
                        attempts_per_day=len(u) / len(t),
                        admitted=len(ad),
                        valued=len(tx),
                        censored=n,
                        no_quote=sum(u.why == 0),
                        contract=sum(u.why == -1),
                        pending=sum(a.code == -1),
                        occupied=sum(a.code == -2),
                        slots=sum(a.code == -3),
                        budget=sum(a.code == -4),
                        margin_rej=sum(a.code == -5),
                        accepted_per_day=len(ad) / len(t),
                        duplicates=dup if k == "Hybrid" else 0,
                        displaced_core=len(set(bm.id) - set(ad.id))
                        if k == "Hybrid"
                        else 0,
                        added=sum(ad.strategy == "Z_NEURAL") if k == "Hybrid" else 0,
                    )
                )
                for s in d.SY:
                    z = tx[tx.symbol == s]
                    assets.append(
                        dict(
                            **metrics(k, z, t),
                            symbol=s,
                            fees=(
                                z.fee * z.lots * z.contract.astype(float) * 0.01
                            ).sum(),
                            spread=(
                                z.spread_ticks
                                * z.lots
                                * z.contract.astype(float)
                                * 0.01
                            ).sum(),
                        )
                    )
                for day, val in zip(t, day_series(tx, t)):
                    activity.append((k, day, val, int(sum(tx.request // DAY == day))))
            for j, w in [
                ("all", t),
                ("May-Jun", [i for i in t if i * DAY < CUT]),
                ("Jul-Aug", [i for i in t if i * DAY >= CUT]),
            ]:
                z = tx[(tx.request // DAY).isin(w)]
                met = metrics(k, z, w)
                if k == "Core" and j == "all" and sample == "total":
                    met = original_days
                summ.append(
                    dict(
                        **met,
                        period=j,
                        sample=sample,
                        unvalued=sum((ad.why == -2) & (ad.request // DAY).isin(w)),
                    )
                )
            if not n:
                pnl[sample, k] = day_series(tx, t)

    for k in ["Core", "Rust"]:
        evaluate(k, c)
    for k, g in p.groupby("model"):
        d.room()
        print("system", k, flush=True)
        evaluate(k, make(g, y))
    evaluate("Hybrid", pd.concat([c, neural], ignore_index=True))
    for sample, t in [("total", days), ("complete", clean)]:
        for (tag, k), z in pnl.items():
            if tag != sample or k in ("Flat", "Rust"):
                continue
            for ref in ["Flat", "Core"] if k != "Core" else ["Flat"]:
                diff = z - pnl[sample, ref]
                info = ci(diff, t) if np.any(diff != 0) else dict(mean_daily=0.0)
                stats.append(
                    dict(
                        system=k,
                        reference=ref,
                        sample=sample,
                        increment=diff.sum(),
                        **info,
                    )
                )
        for k in ("Logit", "LightGBM", "Matched", "Memory", "Neural+Memory"):
            if (sample, k) in pnl and (sample, "Neural") in pnl:
                diff = pnl[sample, "Neural"] - pnl[sample, k]
                stats.append(
                    dict(
                        system="Neural",
                        reference=k,
                        sample=sample,
                        increment=diff.sum(),
                        **(ci(diff, t) if np.any(diff != 0) else dict(mean_daily=0.0)),
                    )
                )
    st = pd.DataFrame(stats)
    ix = st.p.notna()
    st.loc[ix, "p_holm"] = holm(st.loc[ix, "p"])
    daily = pd.DataFrame(activity, columns=["system", "day", "net", "n"])
    daily["date"] = pd.to_datetime(daily.day * DAY, unit="ms").dt.date
    r = pd.DataFrame(summ)
    main = r[(r.period == "all") & (r["sample"] == "total")].copy()
    main["delta"] = main.net - original_days["net"]
    main["extra_day"] = main.freq - original_days["freq"]
    for name, f in [
        ("daily", daily),
        ("by_instrument", pd.DataFrame(assets)),
        ("frequency_results", pd.DataFrame(freq)),
        ("statistical_results", st),
        ("economic_results", r),
        ("portfolio_comparison", main),
    ]:
        f.to_csv(d.R / (name + ".csv"), index=False)
    pd.concat(tickets, ignore_index=True).to_parquet(
        d.R / "tickets.parquet", index=False, compression="zstd"
    )
    print(
        main[["system", "n", "net", "freq", "pf", "dd", "unvalued"]].to_string(
            index=False
        ),
        len(clean),
        flush=True,
    )
