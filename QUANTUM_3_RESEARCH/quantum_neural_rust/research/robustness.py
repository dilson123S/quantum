"""Estrés condicional sobre el conjunto de propuestas sellado y reevaluación neural."""

import numpy as np, pandas as pd
from research.parity import DAY, COL, MARKS, core, mark, frozen
from research import data_inventory as d
from research.competition import pull, make, apply, START
from research.frequency_analysis import metrics

SCENARIOS = ("base", "spread", "charges", "latency", "slip", "missing")


def run():
    c, y, p = pull()
    alt = pd.read_parquet(d.R / "stress_predictions.parquet")
    days = [i for i in d.days if i * DAY >= START]
    book = pd.read_parquet(
        d.R / "tickets.parquet",
        filters=[("system", "in", ["Core", "Neural", "Hybrid", "Logit", "LightGBM"])],
    )
    allreq = {}
    executions = {}
    for k in ["Core", "Neural", "Hybrid", "Logit", "LightGBM"]:
        ref = book[(book.system == k) & (book.code == 1) & (book.why > 0)]
        executions[k] = ref
        for mode in SCENARIOS:
            if k == "Core":
                u = c
            elif k in ("Neural", "Hybrid"):
                u = make(
                    alt[
                        alt.shock == (mode if mode in ["spread", "charges"] else "base")
                    ],
                    y,
                )
                if k == "Hybrid":
                    u = pd.concat([c, u], ignore_index=True)
            else:
                u = make(p[p.model == k], y)
            allreq[k, mode] = u
    # Agrupar por jornada para no conservar cintas de ticks completas.
    jobs = []
    for (k, mode), u in allreq.items():
        for fix, x in [(True, executions[k]), (False, u)]:
            if len(x):
                jobs.append(x.assign(arm=k, shock=mode, fixed=fix))
    a = pd.concat(jobs, ignore_index=True)
    records = []
    for day, g in a.groupby(a.request // DAY):
        d.room()
        tapes = {s: d.ticks(s, int(day)) for s in d.SY}
        # Reúne los escenarios por símbolo y comprueba cada cinta una sola vez.
        for s, x in g.groupby("symbol"):
            v = frozen(x)
            z = x.strategy.eq("Z_NEURAL").values
            fixed = x.fixed.to_numpy()
            mode = x.shock.to_numpy()
            v[mode == "charges", 5] *= 1.5
            v[mode == "latency", 6] = 3000
            v[:, 7] = mode == "spread"
            v[:, 8] = mode == "slip"
            v[:, 9] = mode == "missing"
            v[z, 11] = d.contracts[s]["level"]
            v[fixed, 12] = x.loc[fixed, "distance"]
            v[fixed, 13] = x.loc[fixed, "entry_ms"]
            v[z & ~fixed, 2:4] = 0
            v[z & ~fixed, 10] = np.floor(x.loc[z & ~fixed, "atr"] + 0.5).clip(1)
            o = x.copy()
            o[COL] = np.asarray(core.resolve_barriers(*tapes[s], v))
            o["fee"] = v[:, 5]
            t = o.entry_ms.fillna(0).to_numpy()
            px = np.hstack([mark(tapes[j], t) for j in d.SY]).astype(float)
            extra = (
                np.ceil((px[:, 1::2] - px[:, ::2]) * 0.5) * (mode == "spread")[:, None]
            )
            px[:, ::2] -= np.floor(extra * 0.5)
            px[:, 1::2] += np.ceil(extra * 0.5)
            o[MARKS] = px
            records.append(o)
    data = pd.concat(records, ignore_index=True)
    result = []
    detail = []
    for (k, mode), u in allreq.items():
        for fix in (True, False):
            raw = data[
                (data.arm == k) & (data.shock == mode) & (data.fixed == fix)
            ].copy()
            ref = executions[k]
            if fix:
                tx = raw[raw.why > 0].copy()
                tx["net"] = (
                    (tx.side * (tx.exit - tx.entry) - tx.fee)
                    * tx.contract
                    * 0.01
                    * tx.lots
                )
                unknown = sum(raw.why == -2)
            else:
                a = apply(raw)
                tx = a[(a.code == 1) & (a.why > 0)].copy()
                unknown = sum((a.code == 1) & (a.why == -2))
            if mode == "base":
                assert set(tx.id) == set(ref.id)
                np.testing.assert_allclose(tx.net.sum(), ref.net.sum(), atol=1e-6)
            pairs = tx.set_index("id").join(
                ref.set_index("id")[
                    [
                        "net",
                        "entry",
                        "entry_ms",
                        "tp",
                        "sl",
                        "risk",
                        "lots",
                        "spread_ticks",
                        "distance",
                    ]
                ],
                how="inner",
                rsuffix="_ref",
            )
            result.append(
                dict(
                    **metrics(k, tx, days),
                    mode=mode,
                    method="fixed" if fix else "replay",
                    requests=len(raw),
                    missing=unknown,
                    unfilled=sum(raw.why.isin([-3, -1, 0])),
                    paired=len(pairs),
                    paired_delta=(pairs.net - pairs.net_ref).sum(),
                    paired_reference=pairs.net_ref.sum(),
                    reference_net=ref.net.sum(),
                    delta=tx.net.sum() - ref.net.sum(),
                    added=len(tx) - len(pairs),
                    lost=len(ref) - len(pairs),
                )
            )
            detail.append(
                pairs[
                    [
                        "arm",
                        "shock",
                        "fixed",
                        "side",
                        "symbol",
                        "request",
                        "why",
                        "fee",
                        "exit",
                        "exit_ms",
                    ]
                    + [
                        v + j
                        for v in (
                            "net",
                            "entry",
                            "entry_ms",
                            "tp",
                            "sl",
                            "risk",
                            "lots",
                            "spread_ticks",
                            "distance",
                        )
                        for j in ("", "_ref")
                    ]
                ].reset_index()
            )
    pd.DataFrame(result).to_csv(d.R / "stress_results.csv", index=False)
    pd.concat(detail, ignore_index=True).to_parquet(
        d.R / "stress_pairs.parquet", index=False
    )
    print("stress", len(result), flush=True)
